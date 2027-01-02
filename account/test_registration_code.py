"""Registration screening + email-code step (Cece, 2026-12-26).

Bogus registrations kept arriving from throwaway inboxes. Two new
rules: (1) disposable email domains and domains that cannot receive
mail are rejected at the form; (2) submitting the form no longer
creates the account — it emails a 6-digit code, and the account is
created only when the code is entered. The account still starts
inactive and activates through the emailed verification link.
"""
import re
from datetime import date, timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import CustomUser, PendingRegistration

FORM_DATA = {
    'email': 'codeuser@example.com',
    'first_name': 'Code',
    'last_name': 'User',
    'password1': 'Str0ng!Passw0rd',
    'password2': 'Str0ng!Passw0rd',
    'date_of_birth': '2000-05-04',
}


def _latest_code():
    code_mail = [m for m in mail.outbox
                 if m.subject == 'Your PandaSpeak registration code'][-1]
    return re.search(r'\b(\d{6})\b', code_mail.body).group(1)


class DisposableDomainTests(TestCase):
    def test_disposable_domain_rejected_at_the_form(self):
        response = self.client.post(reverse('register'), dict(
            FORM_DATA, email='bot@1hostoff.biz'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'not accepted')
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertFalse(CustomUser.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_disposable_subdomain_rejected_too(self):
        response = self.client.post(reverse('register'), dict(
            FORM_DATA, email='bot@anything.mailinator.com'))
        self.assertContains(response, 'not accepted')
        self.assertFalse(PendingRegistration.objects.exists())

    def test_domain_without_mail_route_rejected(self):
        with patch('account.email_checks.domain_can_receive_mail',
                   return_value=False):
            response = self.client.post(reverse('register'), dict(
                FORM_DATA, email='someone@no-such-domain.invalid'))
        self.assertContains(response, 'cannot receive mail')
        self.assertFalse(PendingRegistration.objects.exists())


class EmailCodeStepTests(TestCase):
    def _submit_form(self, **overrides):
        return self.client.post(reverse('register'), dict(FORM_DATA, **overrides))

    def test_form_submit_creates_no_account_yet(self):
        response = self._submit_form()
        self.assertRedirects(response, reverse('register_code'))
        self.assertFalse(CustomUser.objects.filter(
            email='codeuser@example.com').exists())
        pending = PendingRegistration.objects.get(email='codeuser@example.com')
        self.assertNotEqual(pending.code_hash, '')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject,
                         'Your PandaSpeak registration code')

    def test_code_page_needs_a_pending_registration(self):
        response = self.client.get(reverse('register_code'))
        self.assertRedirects(response, reverse('register'))

    def test_wrong_code_creates_nothing(self):
        self._submit_form()
        code = _latest_code()
        wrong = '000000' if code != '000000' else '111111'
        response = self.client.post(reverse('register_code'), {'code': wrong})
        self.assertContains(response, 'does not match')
        self.assertFalse(CustomUser.objects.exists())
        self.assertEqual(
            PendingRegistration.objects.get(
                email='codeuser@example.com').attempts, 1)

    def test_correct_code_creates_inactive_account_and_sends_link(self):
        self._submit_form()
        response = self.client.post(
            reverse('register_code'), {'code': _latest_code()})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'account/verification_sent.html')
        user = CustomUser.objects.get(email='codeuser@example.com')
        self.assertFalse(user.is_active)
        self.assertFalse(PendingRegistration.objects.exists())
        subjects = [m.subject for m in mail.outbox]
        self.assertIn('Verify Your PandaSpeak Email', subjects)

    def test_code_then_link_click_activates_the_account(self):
        self._submit_form()
        self.client.post(reverse('register_code'), {'code': _latest_code()})
        link_mail = [m for m in mail.outbox
                     if m.subject == 'Verify Your PandaSpeak Email'][-1]
        path = re.search(r'/verify-email/\S+', link_mail.body).group(0)
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CustomUser.objects.get(
            email='codeuser@example.com').is_active)

    def test_expired_code_creates_nothing(self):
        self._submit_form()
        code = _latest_code()
        pending = PendingRegistration.objects.get(email='codeuser@example.com')
        pending.code_sent_at = timezone.now() - timedelta(minutes=11)
        pending.save(update_fields=['code_sent_at'])
        response = self.client.post(reverse('register_code'), {'code': code})
        self.assertContains(response, 'expired')
        self.assertFalse(CustomUser.objects.exists())

    def test_five_wrong_codes_discard_the_registration(self):
        self._submit_form()
        code = _latest_code()
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(4):
            self.client.post(reverse('register_code'), {'code': wrong})
        response = self.client.post(reverse('register_code'), {'code': wrong})
        self.assertRedirects(response, reverse('register'))
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertFalse(CustomUser.objects.exists())

    def test_resend_sends_a_new_code_that_works(self):
        self._submit_form()
        first_code = _latest_code()
        self.client.post(reverse('register_code_resend'))
        self.assertEqual(len([m for m in mail.outbox
                              if m.subject == 'Your PandaSpeak registration code']), 2)
        second_code = _latest_code()
        if second_code != first_code:
            response = self.client.post(
                reverse('register_code'), {'code': first_code})
            self.assertContains(response, 'does not match')
        response = self.client.post(
            reverse('register_code'), {'code': second_code})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(CustomUser.objects.filter(
            email='codeuser@example.com').exists())

    def test_teacher_also_goes_through_the_code_step(self):
        self._submit_form(email='codeteacher@example.com', is_teacher='on',
                          teacher_intro='我是一位中文老師，教中文十年了。' * 40)
        self.assertFalse(CustomUser.objects.exists())
        self.client.post(reverse('register_code'), {'code': _latest_code()})
        user = CustomUser.objects.get(email='codeteacher@example.com')
        self.assertTrue(user.is_teacher)
        self.assertFalse(user.is_active)


class BirthdayOnRegisterTests(TestCase):
    """Birthday on the register form (Cece, 2026-12-31): students give
    their birthday; the age derived from it is a Study Buddy pairing
    indicator. Required for students, optional for teachers."""

    def _submit_form(self, **overrides):
        return self.client.post(reverse('register'), dict(FORM_DATA, **overrides))

    def test_birthday_reaches_the_created_account(self):
        self._submit_form()
        pending = PendingRegistration.objects.get(email='codeuser@example.com')
        self.assertEqual(pending.date_of_birth, date(2000, 5, 4))
        self.client.post(reverse('register_code'), {'code': _latest_code()})
        user = CustomUser.objects.get(email='codeuser@example.com')
        self.assertEqual(user.date_of_birth, date(2000, 5, 4))
        self.assertIsNotNone(user.current_age)

    def test_student_without_birthday_is_rejected(self):
        data = dict(FORM_DATA)
        del data['date_of_birth']
        response = self.client.post(reverse('register'), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please enter your birthday')
        self.assertFalse(PendingRegistration.objects.exists())

    def test_teacher_without_birthday_is_allowed(self):
        data = dict(FORM_DATA)
        del data['date_of_birth']
        data['is_teacher'] = 'true'
        data['teacher_intro'] = '我是一位中文老師，教中文十年了。' * 40
        response = self.client.post(reverse('register'), data)
        self.assertRedirects(response, reverse('register_code'))

    def test_future_birthday_is_rejected(self):
        response = self._submit_form(date_of_birth='2999-01-01')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'cannot be in the future')
        self.assertFalse(PendingRegistration.objects.exists())
