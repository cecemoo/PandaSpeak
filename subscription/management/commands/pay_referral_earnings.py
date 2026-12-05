"""Pay out cash referral earnings once a month.

For every user whose pending referral balance is at least $10 and whose
connected Stripe account has payouts enabled, transfer the pending balance
to their connected account and mark the covered earnings paid. Smaller
balances and users without a ready Stripe account carry over to next month.
Blocked users (is_active=False) are never paid: no transfer is created for
them and their pending earnings stay frozen — recorded, not voided — until
a manual reactivation makes them payable again at a later run.
Safe to re-run: paid earnings are never selected again, and each payout uses
a deterministic Stripe idempotency key.
"""
import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from subscription import cash_referrals
from subscription.cash_referral_models import ReferralEarning, ReferralPayout
from subscription.referral_payout_views import refresh_stripe_payout_status

logger = logging.getLogger(__name__)
User = get_user_model()


class Command(BaseCommand):
    help = "Pay monthly cash referral earnings (>= $10) via Stripe Connect transfers."

    def handle(self, *args, **options):
        api_key = (
            getattr(settings, "STRIPE_SUBSCRIPTION_SECRET_KEY", "")
            or settings.STRIPE_SECRET_KEY
        )
        candidate_ids = cash_referrals.pending_balances_at_least()
        paid_count = 0
        skipped_count = 0
        for user_id in candidate_ids:
            user = User.objects.filter(pk=user_id).first()
            if user is None:
                continue
            try:
                paid = self._pay_user(user, api_key)
            except Exception:
                logger.exception("Referral payout failed for user %s", user_id)
                self.stderr.write(f"Referral payout failed for user {user_id}; will retry next month.")
                paid = False
            if paid:
                paid_count += 1
            else:
                skipped_count += 1
        self.stdout.write(
            f"Referral payout scan complete. Paid {paid_count} user(s); "
            f"skipped {skipped_count} (below threshold after locking, no Stripe "
            "account, payouts not enabled, or account blocked)."
        )

    def _pay_user(self, user, api_key):
        if not user.is_active:
            # Blocked account: never transfer. The pending earnings stay
            # frozen (untouched) for a possible manual reactivation.
            # Checked before any Stripe call is made for this user.
            return False
        if not user.stripe_account_id:
            return False
        account = refresh_stripe_payout_status(user)
        if account is None or not user.stripe_payouts_enabled:
            return False

        with transaction.atomic():
            earnings = list(
                ReferralEarning.objects.select_for_update()
                .filter(referrer=user, status=ReferralEarning.STATUS_PENDING)
                .order_by("created_at")
            )
            total = sum((e.amount for e in earnings), Decimal("0.00"))
            if total < cash_referrals.MINIMUM_PAYOUT or not earnings:
                return False
            payout = ReferralPayout.objects.create(user=user, amount=total)
            try:
                transfer = stripe.Transfer.create(
                    amount=int(total * 100),
                    currency="usd",
                    destination=user.stripe_account_id,
                    metadata={
                        "purpose": "pandaspeak_referral_payout",
                        "user_id": str(user.pk),
                        "payout_id": str(payout.pk),
                        "earnings_count": str(len(earnings)),
                    },
                    idempotency_key=f"referral-payout-{payout.pk}",
                    api_key=api_key,
                )
            except stripe.error.StripeError as exc:
                payout.status = ReferralPayout.STATUS_FAILED
                payout.failure_reason = str(exc)[:300]
                payout.save(update_fields=["status", "failure_reason"])
                logger.warning("Referral payout %s transfer failed: %s", payout.pk, exc)
                return False
            now = timezone.now()
            payout.status = ReferralPayout.STATUS_PAID
            payout.stripe_transfer_id = transfer.id
            payout.paid_at = now
            payout.save(update_fields=["status", "stripe_transfer_id", "paid_at"])
            for earning in earnings:
                earning.status = ReferralEarning.STATUS_PAID
                earning.payout = payout
                earning.paid_at = now
            ReferralEarning.objects.bulk_update(earnings, ["status", "payout", "paid_at"])
        self.stdout.write(f"Paid ${total} in referral earnings to {user.email} (transfer {transfer.id}).")
        return True
