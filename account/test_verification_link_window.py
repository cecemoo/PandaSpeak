"""Tests for the 30-minute verification-link window (Cece, Jan 2, 2027).

The activation link must be clicked within 30 minutes of being
sent; password-reset links keep their separate, longer timeout.
"""
from django.test import TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from account.email_verification_views import (
    email_verification_token_generator as gen,
)
from account.models import CustomUser


def _user():
    return CustomUser.objects.create_user(
        email='window@example.com', password='WindowPass1!',
        first_name='Win', last_name='Dow', is_active=False)


def _token_minutes_ago(user, minutes):
    ts = gen._num_seconds(gen._now()) - minutes * 60
    return gen._make_token_with_timestamp(user, ts, gen.secret)


class VerificationLinkWindowTests(TestCase):
    def test_fresh_token_is_accepted(self):
        user = _user()
        self.assertTrue(gen.check_token(user, gen.make_token(user)))

    def test_token_29_minutes_old_is_accepted(self):
        user = _user()
        self.assertTrue(gen.check_token(user, _token_minutes_ago(user, 29)))

    def test_token_31_minutes_old_is_rejected(self):
        user = _user()
        self.assertFalse(gen.check_token(user, _token_minutes_ago(user, 31)))

    def test_old_link_does_not_activate_the_account(self):
        user = _user()
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        url = reverse('verify_email', kwargs={
            'uidb64': uid, 'token': _token_minutes_ago(user, 31)})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
