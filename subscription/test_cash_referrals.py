"""Tests for the cash referral program (Refer & Earn).

Covers attribution (including the end-to-end link -> register -> pay chain),
earning crediting/voiding from Stripe and PayPal payment events, balances,
Stripe Connect onboarding for all users, the monthly payout command, and
the dashboard card on both dashboards. All Stripe/PayPal calls are mocked.
"""
import io
import json
import re
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import cash_referrals
from .cash_referral_models import ReferralEarning, ReferralPayout
from .models import PlusReward, Referral, Subscription
from .referrals import (
    REFERRAL_COOKIE_NAME,
    attach_referral_from_code,
    grant_referral_rewards,
    referral_code_for,
)

User = get_user_model()

def _finish_registration(client):
    """Complete the email-code step (Cece, 2026-12-26): submitting the
    register form only emails a 6-digit code; the account is created
    when the code is entered on the code page."""
    code_mail = [m for m in mail.outbox
                 if m.subject == 'Your PandaSpeak registration code'][-1]
    code = re.search(r'\b(\d{6})\b', code_mail.body).group(1)
    return client.post(reverse('register_code'), {'code': code})
PASSWORD = "PandaSpeak!2026x"


def make_user(email, **kwargs):
    return User.objects.create_user(email=email, password=PASSWORD, **kwargs)


def make_referral(referrer, referred, code="code"):
    return Referral.objects.create(referrer=referrer, referred_user=referred, code=code)


def make_earning(referrer, referred, referral, reference, **kwargs):
    defaults = {"source": "base", "provider": "stripe", "amount": Decimal("1.00")}
    defaults.update(kwargs)
    return ReferralEarning.objects.create(
        referrer=referrer, referred_user=referred, referral=referral,
        payment_reference=reference, **defaults,
    )


class AttributionTests(TestCase):
    def setUp(self):
        self.student_referrer = make_user("ref-student@example.com", first_name="Stu")
        self.teacher_referrer = make_user("ref-teacher@example.com", is_teacher=True)
        self.staff_referrer = make_user("ref-staff@example.com", is_staff=True)
        self.new_student = make_user("new-student@example.com")

    def test_student_referrer_attaches(self):
        referral = attach_referral_from_code(self.new_student, referral_code_for(self.student_referrer))
        self.assertIsNotNone(referral)
        self.assertEqual(referral.referrer, self.student_referrer)

    def test_teacher_referrer_attaches(self):
        referral = attach_referral_from_code(self.new_student, referral_code_for(self.teacher_referrer))
        self.assertIsNotNone(referral)
        self.assertEqual(referral.referrer, self.teacher_referrer)

    def test_staff_referrer_rejected(self):
        self.assertIsNone(attach_referral_from_code(self.new_student, referral_code_for(self.staff_referrer)))
        self.assertFalse(Referral.objects.exists())

    def test_self_referral_rejected(self):
        self.assertIsNone(attach_referral_from_code(self.new_student, referral_code_for(self.new_student)))

    def test_binding_is_permanent_never_overwritten(self):
        attach_referral_from_code(self.new_student, referral_code_for(self.student_referrer))
        again = attach_referral_from_code(self.new_student, referral_code_for(self.teacher_referrer))
        self.assertIsNone(again)
        self.assertEqual(Referral.objects.get(referred_user=self.new_student).referrer, self.student_referrer)

    def test_free_plus_reward_still_granted_for_student_referrer(self):
        make_referral(self.student_referrer, self.new_student)
        self.assertTrue(grant_referral_rewards(self.new_student))
        self.assertEqual(PlusReward.objects.count(), 2)

    def test_free_plus_reward_not_granted_for_teacher_referrer(self):
        make_referral(self.teacher_referrer, self.new_student)
        self.assertFalse(grant_referral_rewards(self.new_student))
        self.assertEqual(PlusReward.objects.count(), 0)


class CreditGuardTests(TestCase):
    def setUp(self):
        self.referrer = make_user("guard-ref@example.com")
        self.payer = make_user("guard-payer@example.com")
        self.referral = make_referral(self.referrer, self.payer)

    def _credit(self, **overrides):
        kwargs = {
            "payer": self.payer, "source": "base", "provider": "stripe",
            "payment_reference": "stripe_invoice:in_guard",
        }
        kwargs.update(overrides)
        return cash_referrals.credit_earning(**kwargs)

    def test_credit_creates_one_dollar_earning(self):
        earning = self._credit()
        self.assertIsNotNone(earning)
        self.assertEqual(earning.amount, Decimal("1.00"))
        self.assertEqual(earning.status, ReferralEarning.STATUS_PENDING)

    def test_duplicate_payment_reference_is_idempotent(self):
        first = self._credit()
        second = self._credit()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ReferralEarning.objects.count(), 1)

    def test_no_referral_no_earning(self):
        stranger = make_user("guard-stranger@example.com")
        self.assertIsNone(self._credit(payer=stranger, payment_reference="stripe_invoice:in_none"))
        self.assertEqual(ReferralEarning.objects.count(), 0)

    def test_self_referral_earns_nothing(self):
        selfish = make_user("guard-self@example.com")
        make_referral(selfish, selfish, code="self")
        self.assertIsNone(self._credit(payer=selfish, payment_reference="stripe_invoice:in_self"))
        self.assertEqual(ReferralEarning.objects.count(), 0)

    def test_staff_referrer_earns_nothing(self):
        staff = make_user("guard-staff@example.com", is_staff=True)
        other = make_user("guard-other@example.com")
        make_referral(staff, other, code="staff")
        self.assertIsNone(self._credit(payer=other, payment_reference="stripe_invoice:in_staff"))
        self.assertEqual(ReferralEarning.objects.count(), 0)


class VoidTests(TestCase):
    def setUp(self):
        self.referrer = make_user("void-ref@example.com")
        self.payer = make_user("void-payer@example.com")
        self.referral = make_referral(self.referrer, self.payer)

    def test_void_by_reference(self):
        earning = make_earning(self.referrer, self.payer, self.referral, "paypal_sale:S1")
        count = cash_referrals.void_earning_by_reference("paypal_sale:S1", "refunded")
        self.assertEqual(count, 1)
        earning.refresh_from_db()
        self.assertEqual(earning.status, ReferralEarning.STATUS_VOID)
        self.assertIsNotNone(earning.voided_at)

    def test_void_by_charge_identifiers(self):
        earning = make_earning(
            self.referrer, self.payer, self.referral, "stripe_invoice:in_1",
            provider_charge_id="ch_1", provider_payment_intent_id="pi_1",
        )
        count = cash_referrals.void_earnings_for_charge(
            provider="stripe", payment_intent_id="pi_1", reason="disputed",
        )
        self.assertEqual(count, 1)
        earning.refresh_from_db()
        self.assertEqual(earning.status, ReferralEarning.STATUS_VOID)

    def test_void_is_idempotent(self):
        make_earning(self.referrer, self.payer, self.referral, "paypal_sale:S2")
        cash_referrals.void_earning_by_reference("paypal_sale:S2", "refunded")
        self.assertEqual(cash_referrals.void_earning_by_reference("paypal_sale:S2", "refunded"), 0)


def _remote_subscription(user, purpose, sub_id):
    remote = Mock()
    remote.id = sub_id
    remote.status = "active"
    remote.cancel_at_period_end = False
    remote.current_period_end = int((timezone.now() + timedelta(days=365)).timestamp())
    remote.metadata = {"purpose": purpose, "user_id": str(user.pk)}
    return remote


@override_settings(STRIPE_SUBSCRIPTION_WEBHOOK_SECRET="whsec_test")
class StripeWebhookEarningTests(TestCase):
    def setUp(self):
        self.referrer = make_user("hook-ref@example.com")
        self.payer = make_user("hook-payer@example.com")
        make_referral(self.referrer, self.payer)

    def _post_event(self, event, remotes=None):
        remotes = remotes or {}

        def retrieve(sid, api_key=None):
            return remotes[sid]

        with patch(
            "subscription.stripe_subscription_views.stripe.Webhook.construct_event",
            return_value=event,
        ), patch(
            "subscription.stripe_subscription_views.stripe.Subscription.retrieve",
            side_effect=retrieve,
        ):
            return self.client.post(
                reverse("stripe_subscription_webhook"),
                data=b"{}", content_type="application/json",
            )

    def _invoice_event(self, invoice_id, sub_id, amount_paid=1500):
        invoice = {
            "id": invoice_id, "subscription": sub_id, "amount_paid": amount_paid,
            "charge": f"ch_{invoice_id}", "payment_intent": f"pi_{invoice_id}",
            "billing_reason": "subscription_cycle", "metadata": {},
        }
        return {"type": "invoice.paid", "data": {"object": invoice}}

    def test_base_invoice_paid_credits_referrer(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        response = self._post_event(self._invoice_event("in_1", "sub_base"), {"sub_base": remote})
        self.assertEqual(response.status_code, 200)
        earning = ReferralEarning.objects.get()
        self.assertEqual(earning.referrer, self.referrer)
        self.assertEqual(earning.source, "base")
        self.assertEqual(earning.payment_reference, "stripe_invoice:in_1")
        self.assertEqual(earning.provider_charge_id, "ch_in_1")

    def test_plus_invoice_paid_credits_referrer(self):
        Subscription.objects.create(
            user=self.payer, subscription_plan="standard", subscription_cost=15,
            stripe_subscription_id="sub_base", is_active=True,
        )
        remote = _remote_subscription(self.payer, "pandaspeak_plus_addon", "sub_plus")
        response = self._post_event(
            self._invoice_event("in_2", "sub_plus", amount_paid=499), {"sub_plus": remote},
        )
        self.assertEqual(response.status_code, 200)
        earning = ReferralEarning.objects.get()
        self.assertEqual(earning.source, "plus")
        self.assertEqual(earning.referrer, self.referrer)

    def test_renewal_invoice_credits_again(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        self._post_event(self._invoice_event("in_1", "sub_base"), {"sub_base": remote})
        self._post_event(self._invoice_event("in_2", "sub_base"), {"sub_base": remote})
        self.assertEqual(ReferralEarning.objects.count(), 2)

    def test_duplicate_invoice_delivery_credits_once(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        event = self._invoice_event("in_1", "sub_base")
        self._post_event(event, {"sub_base": remote})
        self._post_event(event, {"sub_base": remote})
        self.assertEqual(ReferralEarning.objects.count(), 1)

    def test_zero_amount_invoice_earns_nothing(self):
        remote = _remote_subscription(self.payer, "pandaspeak_plus_addon", "sub_plus")
        Subscription.objects.create(
            user=self.payer, subscription_plan="standard", subscription_cost=15,
            stripe_subscription_id="sub_base", is_active=True,
        )
        self._post_event(self._invoice_event("in_free", "sub_plus", amount_paid=0), {"sub_plus": remote})
        self.assertEqual(ReferralEarning.objects.count(), 0)

    def test_charge_refunded_voids_earning(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        self._post_event(self._invoice_event("in_1", "sub_base"), {"sub_base": remote})
        event = {
            "type": "charge.refunded",
            "data": {"object": {
                "id": "ch_in_1", "refunded": True, "invoice": "in_1",
                "payment_intent": "pi_in_1", "amount": 1500, "amount_refunded": 1500,
            }},
        }
        response = self._post_event(event)
        self.assertEqual(response.status_code, 200)
        earning = ReferralEarning.objects.get()
        self.assertEqual(earning.status, ReferralEarning.STATUS_VOID)
        self.assertIn("refund", earning.void_reason.lower())

    def test_partial_refund_does_not_void(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        self._post_event(self._invoice_event("in_1", "sub_base"), {"sub_base": remote})
        event = {
            "type": "charge.refunded",
            "data": {"object": {
                "id": "ch_in_1", "refunded": False, "invoice": "in_1",
                "payment_intent": "pi_in_1", "amount": 1500, "amount_refunded": 500,
            }},
        }
        self._post_event(event)
        self.assertEqual(ReferralEarning.objects.get().status, ReferralEarning.STATUS_PENDING)

    def test_dispute_created_voids_earning(self):
        remote = _remote_subscription(self.payer, "pandaspeak_annual_subscription", "sub_base")
        self._post_event(self._invoice_event("in_1", "sub_base"), {"sub_base": remote})
        event = {
            "type": "charge.dispute.created",
            "data": {"object": {"id": "dp_1", "charge": "ch_in_1", "payment_intent": "pi_in_1"}},
        }
        with patch("subscription.stripe_subscription_views._record_subscription_dispute"):
            response = self._post_event(event)
        self.assertEqual(response.status_code, 200)
        earning = ReferralEarning.objects.get()
        self.assertEqual(earning.status, ReferralEarning.STATUS_VOID)
        self.assertIn("disput", earning.void_reason.lower())


class PayPalWebhookEarningTests(TestCase):
    def setUp(self):
        self.referrer = make_user("pp-ref@example.com")
        self.payer = make_user("pp-payer@example.com")
        make_referral(self.referrer, self.payer)

    def _post_event(self, event):
        details = {
            "id": "I-SUB1", "custom_id": str(self.payer.pk), "status": "ACTIVE",
            "billing_info": {"next_billing_time": "2027-12-05T00:00:00Z"},
        }
        with patch(
            "subscription.paypal_subscription_views._paypal_access_token", return_value="tok",
        ), patch(
            "subscription.paypal_subscription_views._verify_paypal_webhook", return_value=True,
        ), patch(
            "subscription.paypal_subscription_views._paypal_subscription_details",
            return_value=details,
        ):
            return self.client.post(
                reverse("paypal_subscription_webhook"),
                data=json.dumps(event), content_type="application/json",
            )

    def test_sale_completed_credits_referrer(self):
        response = self._post_event({
            "event_type": "PAYMENT.SALE.COMPLETED",
            "resource": {"id": "SALE1", "billing_agreement_id": "I-SUB1"},
        })
        self.assertEqual(response.status_code, 200)
        earning = ReferralEarning.objects.get()
        self.assertEqual(earning.referrer, self.referrer)
        self.assertEqual(earning.provider, "paypal")
        self.assertEqual(earning.source, "base")
        self.assertEqual(earning.payment_reference, "paypal_sale:SALE1")

    def test_duplicate_sale_credits_once(self):
        event = {
            "event_type": "PAYMENT.SALE.COMPLETED",
            "resource": {"id": "SALE1", "billing_agreement_id": "I-SUB1"},
        }
        self._post_event(event)
        self._post_event(event)
        self.assertEqual(ReferralEarning.objects.count(), 1)

    def test_sale_refunded_voids_earning(self):
        self._post_event({
            "event_type": "PAYMENT.SALE.COMPLETED",
            "resource": {"id": "SALE1", "billing_agreement_id": "I-SUB1"},
        })
        response = self._post_event({
            "event_type": "PAYMENT.SALE.REFUNDED",
            "resource": {"id": "REFUND1", "sale_id": "SALE1"},
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ReferralEarning.objects.get().status, ReferralEarning.STATUS_VOID)


class EarningsSummaryTests(TestCase):
    def setUp(self):
        self.referrer = make_user("sum-ref@example.com")
        self.payer = make_user("sum-payer@example.com")
        self.referral = make_referral(self.referrer, self.payer)
        Subscription.objects.create(
            user=self.payer, subscription_plan="standard", subscription_cost=15, is_active=True,
        )

    def test_summary_math(self):
        make_earning(self.referrer, self.payer, self.referral, "stripe_invoice:in_a")
        make_earning(self.referrer, self.payer, self.referral, "stripe_invoice:in_b", source="plus")
        paid = make_earning(self.referrer, self.payer, self.referral, "stripe_invoice:in_c")
        paid.status = ReferralEarning.STATUS_PAID
        paid.save(update_fields=["status"])
        voided = make_earning(self.referrer, self.payer, self.referral, "stripe_invoice:in_d")
        voided.status = ReferralEarning.STATUS_VOID
        voided.save(update_fields=["status"])
        old = make_earning(self.referrer, self.payer, self.referral, "stripe_invoice:in_old")
        ReferralEarning.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=40),
        )

        summary = cash_referrals.earnings_summary(self.referrer)
        self.assertEqual(summary["pending_balance"], Decimal("3.00"))
        self.assertEqual(summary["total_earned"], Decimal("4.00"))
        self.assertEqual(summary["earnings_this_month"], Decimal("3.00"))
        self.assertEqual(summary["referred_subscribers"], 1)
        self.assertEqual(len(summary["recent_earnings"]), 5)
        labels = {e.source_label for e in summary["recent_earnings"]}
        self.assertIn("Base subscription", labels)
        self.assertIn("Plus", labels)


class ReferralConnectViewTests(TestCase):
    def setUp(self):
        self.student = make_user("conn-student@example.com")
        self.teacher = make_user("conn-teacher@example.com", is_teacher=True)

    @patch("subscription.referral_payout_views.stripe.AccountLink.create")
    @patch("subscription.referral_payout_views.stripe.Account.create")
    def test_student_can_connect_stripe(self, account_create, link_create):
        account_create.return_value = Mock(id="acct_student")
        link_create.return_value = Mock(url="https://stripe.example/onboard")
        self.client.force_login(self.student)
        response = self.client.post(
            reverse("referral_stripe_onboard"), {"accept_referral_connect_terms": "yes"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "https://stripe.example/onboard")
        self.student.refresh_from_db()
        self.assertEqual(self.student.stripe_account_id, "acct_student")
        self.assertEqual(self.student.stripe_connect_terms_version, "2026-12-05")

    @patch("subscription.referral_payout_views.stripe.Account.create")
    def test_onboard_requires_terms_for_new_account(self, account_create):
        self.client.force_login(self.student)
        response = self.client.post(reverse("referral_stripe_onboard"), {})
        self.assertRedirects(response, reverse("student_dashboard"), fetch_redirect_response=False)
        account_create.assert_not_called()

    @patch("subscription.referral_payout_views.stripe.Account.retrieve")
    def test_return_view_records_payouts_enabled(self, retrieve):
        self.student.stripe_account_id = "acct_student"
        self.student.save(update_fields=["stripe_account_id"])
        retrieve.return_value = Mock(details_submitted=True, payouts_enabled=True)
        self.client.force_login(self.student)
        response = self.client.get(reverse("referral_stripe_return"))
        self.assertRedirects(response, reverse("student_dashboard"), fetch_redirect_response=False)
        self.student.refresh_from_db()
        self.assertTrue(self.student.stripe_payouts_enabled)

    @patch("subscription.referral_payout_views.stripe.AccountLink.create")
    def test_teacher_with_existing_account_gets_fresh_link(self, link_create):
        self.teacher.stripe_account_id = "acct_teacher"
        self.teacher.save(update_fields=["stripe_account_id"])
        link_create.return_value = Mock(url="https://stripe.example/onboard2")
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("referral_stripe_onboard"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "https://stripe.example/onboard2")


class PayoutCommandTests(TestCase):
    def setUp(self):
        self.payer = make_user("pay-payer@example.com")

    def _user_with_earnings(self, email, count, **user_kwargs):
        user = make_user(email, **user_kwargs)
        referred = make_user(f"refd-{email}")
        referral = make_referral(user, referred)
        for i in range(count):
            make_earning(user, referred, referral, f"stripe_invoice:in_{email}_{i}")
        return user

    def _run_command(self, payouts_enabled=True):
        account = Mock(payouts_enabled=payouts_enabled, details_submitted=True)
        with patch(
            "subscription.referral_payout_views.stripe.Account.retrieve", return_value=account,
        ), patch(
            "subscription.management.commands.pay_referral_earnings.stripe.Transfer.create",
        ) as transfer_create:
            transfer_create.return_value = Mock(id="tr_test")
            out = io.StringIO()
            call_command("pay_referral_earnings", stdout=out)
            return transfer_create, out.getvalue()

    def test_pays_user_at_threshold_and_marks_earnings(self):
        user = self._user_with_earnings("rich@example.com", 12, stripe_account_id="acct_rich")
        transfer_create, output = self._run_command()
        self.assertEqual(transfer_create.call_count, 1)
        kwargs = transfer_create.call_args.kwargs
        self.assertEqual(kwargs["amount"], 1200)
        self.assertEqual(kwargs["destination"], "acct_rich")
        payout = ReferralPayout.objects.get(user=user)
        self.assertEqual(payout.status, ReferralPayout.STATUS_PAID)
        self.assertEqual(payout.amount, Decimal("12.00"))
        self.assertEqual(payout.stripe_transfer_id, "tr_test")
        self.assertEqual(
            ReferralEarning.objects.filter(referrer=user, status=ReferralEarning.STATUS_PAID).count(),
            12,
        )
        self.assertIn("Paid 1 user(s)", output)

    def test_rerun_never_pays_twice(self):
        self._user_with_earnings("twice@example.com", 11, stripe_account_id="acct_twice")
        self._run_command()
        transfer_create, _ = self._run_command()
        transfer_create.assert_not_called()
        self.assertEqual(ReferralPayout.objects.count(), 1)

    def test_below_threshold_carries_over(self):
        self._user_with_earnings("poor@example.com", 9, stripe_account_id="acct_poor")
        transfer_create, _ = self._run_command()
        transfer_create.assert_not_called()
        self.assertEqual(
            ReferralEarning.objects.filter(status=ReferralEarning.STATUS_PENDING).count(), 9,
        )

    def test_no_stripe_account_carries_over(self):
        self._user_with_earnings("noacct@example.com", 15)
        transfer_create, _ = self._run_command()
        transfer_create.assert_not_called()
        self.assertEqual(ReferralPayout.objects.count(), 0)

    def test_payouts_not_enabled_at_stripe_carries_over(self):
        user = self._user_with_earnings("notready@example.com", 15, stripe_account_id="acct_nr")
        transfer_create, _ = self._run_command(payouts_enabled=False)
        transfer_create.assert_not_called()
        user.refresh_from_db()
        self.assertFalse(user.stripe_payouts_enabled)
        self.assertEqual(
            ReferralEarning.objects.filter(referrer=user, status=ReferralEarning.STATUS_PENDING).count(),
            15,
        )


class DashboardCardTests(TestCase):
    def setUp(self):
        self.student = make_user("dash-student@example.com", first_name="Dash")
        Subscription.objects.create(
            user=self.student, subscription_plan="standard", subscription_cost=15, is_active=True,
        )
        self.teacher = make_user("dash-teacher@example.com", is_teacher=True, last_name="Teach")

    def test_student_dashboard_shows_refer_earn_card(self):
        self.client.force_login(self.student)
        response = self.client.get("/student/student_dashboard/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Refer &amp; Earn", content)
        self.assertIn(f"ref={referral_code_for(self.student)}", content)
        self.assertIn("minimum payout $10", content)
        self.assertIn("Connect Stripe", content)

    def test_teacher_dashboard_shows_refer_earn_card(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("teacher_dashboard"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Refer &amp; Earn", content)
        self.assertIn(f"ref={referral_code_for(self.teacher)}", content)
        self.assertIn("Pending balance", content)


@override_settings(STRIPE_SUBSCRIPTION_WEBHOOK_SECRET="whsec_test")
class ReferralChainEndToEndTests(TestCase):
    """Full chain: click A's link -> browse -> register -> pay base + Plus.

    Earnings must land on A and nobody else; a parallel chain through B's
    link credits only B; a registration with no link earns nobody anything.
    """

    def setUp(self):
        self.referrer_a = make_user("chain-a@example.com", first_name="Ann")
        self.referrer_b = make_user("chain-b@example.com", first_name="Bob")

    def _register(self, client, email, ref_code=None, browse_first=False):
        register_url = reverse("register")
        if ref_code:
            client.get(f"{register_url}?ref={ref_code}")
            if browse_first:
                client.get(reverse("home"))
                client.get(register_url)
        client.post(register_url, {
            "email": email, "first_name": "New", "last_name": "Student",
            "password1": PASSWORD, "password2": PASSWORD,
            "date_of_birth": "2001-02-03",
        })
        return _finish_registration(client)

    def _pay(self, user, invoice_id, purpose, sub_id, amount_paid):
        invoice = {
            "id": invoice_id, "subscription": sub_id, "amount_paid": amount_paid,
            "charge": f"ch_{invoice_id}", "payment_intent": f"pi_{invoice_id}",
            "billing_reason": "subscription_create", "metadata": {},
        }
        event = {"type": "invoice.paid", "data": {"object": invoice}}
        remote = _remote_subscription(user, purpose, sub_id)
        with patch(
            "subscription.stripe_subscription_views.stripe.Webhook.construct_event",
            return_value=event,
        ), patch(
            "subscription.stripe_subscription_views.stripe.Subscription.retrieve",
            return_value=remote,
        ):
            response = self.client.post(
                reverse("stripe_subscription_webhook"),
                data=b"{}", content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)

    def test_chain_a_base_and_plus_credit_only_a(self):
        client = Client()
        self._register(client, "chain-student-a@example.com",
                       ref_code=referral_code_for(self.referrer_a), browse_first=True)
        student = User.objects.get(email="chain-student-a@example.com")
        referral = Referral.objects.get(referred_user=student)
        self.assertEqual(referral.referrer, self.referrer_a)

        self._pay(student, "in_a_base", "pandaspeak_annual_subscription", "sub_a_base", 1500)
        self._pay(student, "in_a_plus", "pandaspeak_plus_addon", "sub_a_plus", 499)

        earnings = ReferralEarning.objects.filter(referrer=self.referrer_a)
        self.assertEqual(earnings.count(), 2)
        self.assertEqual({e.source for e in earnings}, {"base", "plus"})
        self.assertEqual(
            sum(e.amount for e in earnings), Decimal("2.00"),
        )
        self.assertEqual(ReferralEarning.objects.filter(referrer=self.referrer_b).count(), 0)

    def test_chain_b_credits_only_b(self):
        client = Client()
        self._register(client, "chain-student-b@example.com",
                       ref_code=referral_code_for(self.referrer_b))
        student = User.objects.get(email="chain-student-b@example.com")
        self.assertEqual(Referral.objects.get(referred_user=student).referrer, self.referrer_b)

        self._pay(student, "in_b_base", "pandaspeak_annual_subscription", "sub_b_base", 1500)
        self.assertEqual(ReferralEarning.objects.filter(referrer=self.referrer_b).count(), 1)
        self.assertEqual(ReferralEarning.objects.filter(referrer=self.referrer_a).count(), 0)

    def test_no_link_registration_earns_nobody(self):
        client = Client()
        self._register(client, "chain-student-none@example.com")
        student = User.objects.get(email="chain-student-none@example.com")
        self.assertFalse(Referral.objects.filter(referred_user=student).exists())
        self._pay(student, "in_n_base", "pandaspeak_annual_subscription", "sub_n_base", 1500)
        self.assertEqual(ReferralEarning.objects.count(), 0)

    def test_cookie_fallback_attributes_after_session_is_gone(self):
        first_visit = Client()
        first_visit.get(f"{reverse('register')}?ref={referral_code_for(self.referrer_a)}")
        cookie_value = first_visit.cookies[REFERRAL_COOKIE_NAME].value
        self.assertTrue(cookie_value)

        later = Client()
        later.cookies[REFERRAL_COOKIE_NAME] = cookie_value
        self._register(later, "chain-student-cookie@example.com")
        student = User.objects.get(email="chain-student-cookie@example.com")
        self.assertEqual(Referral.objects.get(referred_user=student).referrer, self.referrer_a)

    def test_last_touch_wins_between_two_links(self):
        client = Client()
        register_url = reverse("register")
        client.get(f"{register_url}?ref={referral_code_for(self.referrer_a)}")
        client.get(f"{register_url}?ref={referral_code_for(self.referrer_b)}")
        client.post(register_url, {
            "email": "chain-student-two@example.com", "first_name": "New",
            "last_name": "Student", "password1": PASSWORD, "password2": PASSWORD,
            "date_of_birth": "2001-02-03",
        })
        _finish_registration(client)
        student = User.objects.get(email="chain-student-two@example.com")
        self.assertEqual(Referral.objects.get(referred_user=student).referrer, self.referrer_b)


class BlockedReferrerMoneyTests(TestCase):
    """Cece's rule (2026-12-05): "When block is activated, all of their
    earned rewards or cash transfer will be automatically blocked too."

    A blocked referrer (is_active=False — including the automatic
    dispute block) accrues no new earnings, is never paid out, and is
    granted no free Plus month. Earnings they already have stay pending:
    frozen, never voided or deleted — and become payable again at the
    next monthly run after a manual reactivation.
    """

    def _block(self, user):
        user.is_active = False
        user.save(update_fields=["is_active"])
        return user

    def _user_with_earnings(self, email, count, **user_kwargs):
        user = make_user(email, **user_kwargs)
        referred = make_user(f"refd-{email}")
        referral = make_referral(user, referred)
        for i in range(count):
            make_earning(user, referred, referral, f"stripe_invoice:in_{email}_{i}")
        return user

    def _run_payout_command(self):
        account = Mock(payouts_enabled=True, details_submitted=True)
        with patch(
            "subscription.referral_payout_views.stripe.Account.retrieve", return_value=account,
        ), patch(
            "subscription.management.commands.pay_referral_earnings.stripe.Transfer.create",
        ) as transfer_create:
            transfer_create.return_value = Mock(id="tr_test")
            out = io.StringIO()
            call_command("pay_referral_earnings", stdout=out)
            return transfer_create, out.getvalue()

    def _pending_count(self, user):
        return ReferralEarning.objects.filter(
            referrer=user, status=ReferralEarning.STATUS_PENDING,
        ).count()

    # -- No new earnings while blocked -------------------------------------

    def test_blocked_referrer_credit_returns_none(self):
        referrer = make_user("blk-direct-ref@example.com")
        payer = make_user("blk-direct-payer@example.com")
        make_referral(referrer, payer)
        self._block(referrer)
        result = cash_referrals.credit_earning(
            payer=payer, source="base", provider="stripe",
            payment_reference="stripe_invoice:in_blocked",
        )
        self.assertIsNone(result)
        self.assertEqual(ReferralEarning.objects.count(), 0)

    @override_settings(STRIPE_SUBSCRIPTION_WEBHOOK_SECRET="whsec_test")
    def test_blocked_referrer_earns_nothing_via_stripe_invoice_paid(self):
        referrer = make_user("blk-hook-ref@example.com")
        payer = make_user("blk-hook-payer@example.com")
        make_referral(referrer, payer)
        self._block(referrer)
        remote = _remote_subscription(payer, "pandaspeak_annual_subscription", "sub_blk")
        invoice = {
            "id": "in_blk", "subscription": "sub_blk", "amount_paid": 1500,
            "charge": "ch_in_blk", "payment_intent": "pi_in_blk",
            "billing_reason": "subscription_cycle", "metadata": {},
        }
        event = {"type": "invoice.paid", "data": {"object": invoice}}
        with patch(
            "subscription.stripe_subscription_views.stripe.Webhook.construct_event",
            return_value=event,
        ), patch(
            "subscription.stripe_subscription_views.stripe.Subscription.retrieve",
            return_value=remote,
        ):
            response = self.client.post(
                reverse("stripe_subscription_webhook"),
                data=b"{}", content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ReferralEarning.objects.count(), 0)

    def test_blocked_referrer_earns_nothing_via_paypal_sale_completed(self):
        referrer = make_user("blk-pp-ref@example.com")
        payer = make_user("blk-pp-payer@example.com")
        make_referral(referrer, payer)
        self._block(referrer)
        details = {
            "id": "I-SUBBLK", "custom_id": str(payer.pk), "status": "ACTIVE",
            "billing_info": {"next_billing_time": "2027-12-05T00:00:00Z"},
        }
        event = {
            "event_type": "PAYMENT.SALE.COMPLETED",
            "resource": {"id": "SALEBLK", "billing_agreement_id": "I-SUBBLK"},
        }
        with patch(
            "subscription.paypal_subscription_views._paypal_access_token", return_value="tok",
        ), patch(
            "subscription.paypal_subscription_views._verify_paypal_webhook", return_value=True,
        ), patch(
            "subscription.paypal_subscription_views._paypal_subscription_details",
            return_value=details,
        ):
            response = self.client.post(
                reverse("paypal_subscription_webhook"),
                data=json.dumps(event), content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ReferralEarning.objects.count(), 0)

    # -- No payouts while blocked ------------------------------------------

    def test_payout_skips_blocked_user_and_pays_unblocked_control(self):
        blocked = self._user_with_earnings(
            "blk-pay@example.com", 12, stripe_account_id="acct_blocked")
        self._block(blocked)
        control = self._user_with_earnings(
            "ctl-pay@example.com", 12, stripe_account_id="acct_control")
        transfer_create, _ = self._run_payout_command()
        self.assertEqual(transfer_create.call_count, 1)
        self.assertEqual(transfer_create.call_args.kwargs["destination"], "acct_control")
        self.assertFalse(ReferralPayout.objects.filter(user=blocked).exists())
        self.assertEqual(self._pending_count(blocked), 12)
        self.assertEqual(
            ReferralEarning.objects.filter(
                referrer=control, status=ReferralEarning.STATUS_PAID).count(),
            12,
        )

    def test_earnings_frozen_while_blocked_then_paid_after_reactivation(self):
        user = self._user_with_earnings(
            "frozen@example.com", 12, stripe_account_id="acct_frozen")
        self._block(user)
        transfer_create, _ = self._run_payout_command()
        transfer_create.assert_not_called()
        self.assertFalse(ReferralPayout.objects.filter(user=user).exists())
        # Frozen, not voided or deleted: the full balance is still recorded.
        self.assertEqual(self._pending_count(user), 12)
        self.assertEqual(
            cash_referrals.earnings_summary(user)["pending_balance"],
            Decimal("12.00"),
        )
        # Manual reactivation (the admin "active" toggle) unfreezes it:
        # the next monthly run pays the same balance under the normal rules.
        user.is_active = True
        user.save(update_fields=["is_active"])
        transfer_create, _ = self._run_payout_command()
        self.assertEqual(transfer_create.call_count, 1)
        payout = ReferralPayout.objects.get(user=user)
        self.assertEqual(payout.status, ReferralPayout.STATUS_PAID)
        self.assertEqual(payout.amount, Decimal("12.00"))
        self.assertEqual(
            ReferralEarning.objects.filter(
                referrer=user, status=ReferralEarning.STATUS_PAID).count(),
            12,
        )

    def test_dispute_blocked_referrer_gets_no_payout(self):
        from .stripe_subscription_views import _record_subscription_dispute

        referrer = self._user_with_earnings(
            "disputer@example.com", 12, stripe_account_id="acct_disputer")
        Subscription.objects.create(
            user=referrer, subscription_plan="standard", subscription_cost=15,
            stripe_subscription_id="sub_disputer", is_active=True,
        )
        dispute = {"id": "dp_money_1", "status": "under_review", "charge": "ch_money_1"}
        charge = {"id": "ch_money_1", "invoice": "in_money_1",
                  "payment_intent": "pi_money_1"}
        invoice = {"id": "in_money_1", "subscription": "sub_disputer"}
        remote = {"id": "sub_disputer", "status": "active"}
        with patch("subscription.stripe_subscription_views.stripe.Charge.retrieve",
                   return_value=charge), \
             patch("subscription.stripe_subscription_views.stripe.Invoice.retrieve",
                   return_value=invoice), \
             patch("subscription.stripe_subscription_views.stripe.Subscription.retrieve",
                   return_value=remote):
            _record_subscription_dispute(dispute)
        referrer.refresh_from_db()
        self.assertFalse(referrer.is_active)  # the automatic dispute block
        transfer_create, _ = self._run_payout_command()
        transfer_create.assert_not_called()
        self.assertFalse(ReferralPayout.objects.filter(user=referrer).exists())
        self.assertEqual(self._pending_count(referrer), 12)

    # -- Free Plus month ----------------------------------------------------

    def test_free_plus_month_not_granted_to_blocked_referrer(self):
        referrer = make_user("blk-plus-ref@example.com")
        student = make_user("blk-plus-student@example.com")
        make_referral(referrer, student)
        self._block(referrer)
        self.assertTrue(grant_referral_rewards(student))
        # The blocked referrer gets no free Plus month...
        self.assertFalse(PlusReward.objects.filter(user=referrer).exists())
        # ...while the referred student's own free month is unaffected.
        self.assertTrue(PlusReward.objects.filter(user=student).exists())
