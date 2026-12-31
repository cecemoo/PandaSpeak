import re
from decimal import Decimal

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from subscription.models import Subscription

from .models import CustomUser


def _verify_emails():
    return [m for m in mail.outbox if m.subject == 'Verify Your PandaSpeak Email']


class ResendVerificationTests(TestCase):
    def _register(self, email):
        resp = self.client.post(reverse('register'), {
            'email': email,
            'first_name': 'Resend',
            'last_name': 'Tester',
            'password1': 'Str0ng!Passw0rd',
            'password2': 'Str0ng!Passw0rd',
            'date_of_birth': '2001-02-03',
        })
        self.assertEqual(resp.status_code, 302)  # on to the code page
        # Email-code step (Cece, 2026-12-26): the account is created
        # only when the emailed code is entered.
        code_mail = [m for m in mail.outbox
                     if m.subject == 'Your PandaSpeak registration code'][-1]
        code = re.search(r'\b(\d{6})\b', code_mail.body).group(1)
        resp = self.client.post(reverse('register_code'), {'code': code})
        self.assertEqual(resp.status_code, 200)

    def test_form_page_loads(self):
        resp = self.client.get(reverse('resend_verification'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="email"')

    def test_resend_sends_fresh_link_that_verifies(self):
        self._register('resend1@example.com')
        self.assertEqual(len(_verify_emails()), 1)

        resp = self.client.post(reverse('resend_verification'),
                                {'email': 'resend1@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'waiting for verification')
        emails = _verify_emails()
        self.assertEqual(len(emails), 2)
        self.assertEqual(emails[-1].to, ['resend1@example.com'])

        path = re.search(r'/verify-email/\S+', emails[-1].body).group(0)
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 302)
        user = CustomUser.objects.get(email='resend1@example.com')
        self.assertTrue(user.is_active)

    def test_resend_for_active_user_sends_nothing(self):
        self._register('resend2@example.com')
        user = CustomUser.objects.get(email='resend2@example.com')
        user.is_active = True
        user.save(update_fields=['is_active'])
        mail.outbox.clear()

        resp = self.client.post(reverse('resend_verification'),
                                {'email': 'resend2@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'waiting for verification')
        self.assertEqual(len(_verify_emails()), 0)

    def test_resend_for_unknown_email_sends_nothing(self):
        resp = self.client.post(reverse('resend_verification'),
                                {'email': 'nobody-here@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'waiting for verification')
        self.assertEqual(len(_verify_emails()), 0)

    def test_resend_is_rate_limited_per_email(self):
        self._register('resend3@example.com')
        self.assertEqual(len(_verify_emails()), 1)
        for _ in range(3):
            self.client.post(reverse('resend_verification'),
                             {'email': 'resend3@example.com'})
        self.assertEqual(len(_verify_emails()), 4)
        # Fourth resend within the hour sends nothing.
        self.client.post(reverse('resend_verification'),
                         {'email': 'resend3@example.com'})
        self.assertEqual(len(_verify_emails()), 4)


class BlockedAccountVerificationTests(TestCase):
    """A blocked account must never be reactivated through the
    verification flow — above all a dispute block, which is permanent
    (Cece, 2026-12-05: "Dispute their subscription will always be
    blocked"). Before this guard, asking for a fresh verification link
    would reactivate any deactivated account."""

    def _dispute_blocked_user(self, email):
        user = CustomUser.objects.create_user(
            email=email, password='Str0ng!Passw0rd',
            first_name='Blocked', last_name='Tester')
        user.last_login = timezone.now()
        user.is_active = False
        user.save()
        Subscription.objects.create(
            user=user, subscription_plan='standard',
            subscription_cost=Decimal('15.00'), is_active=False,
            is_disputed=True, dispute_status='under_review',
            dispute_provider='stripe', dispute_external_id='dp_blocked',
            disputed_at=timezone.now())
        return user

    def test_resend_sends_nothing_to_dispute_blocked_account(self):
        self._dispute_blocked_user('verify-blocked1@example.com')
        resp = self.client.post(reverse('resend_verification'),
                                {'email': 'verify-blocked1@example.com'})
        # Same generic response as always (no account probing)...
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'waiting for verification')
        # ...but no link is sent.
        self.assertEqual(len(_verify_emails()), 0)

    def test_verification_link_does_not_reactivate_dispute_blocked_account(self):
        user = self._dispute_blocked_user('verify-blocked2@example.com')
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        resp = self.client.get(reverse(
            'verify_email', kwargs={'uidb64': uid, 'token': token}))
        self.assertEqual(resp.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
