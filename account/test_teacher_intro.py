"""Tests for the teacher self-introduction + manager approval flow
(Cece, Jan 2, 2027).

Teachers introduce themselves in Traditional Chinese (300-1,000
characters) at registration. The intro goes to the manager at the
support inbox; verifying the email only starts the review — the
account activates when the manager approves it in the admin, and
only then can the teacher sign in and connect Stripe.
"""
import re
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from account.email_verification_views import (
    email_verification_token_generator as gen,
)
from account.models import PendingRegistration
from account.teacher_intro import validate_teacher_intro

User = get_user_model()

INTRO = '我是一位中文老師，教中文十年了。' * 40  # 640 chars, mostly CJK

FORM = {
    'email': 'teacher@example.com',
    'first_name': 'Mei',
    'last_name': 'Chen',
    'password1': 'Str0ng!Passw0rd',
    'password2': 'Str0ng!Passw0rd',
    'is_teacher': 'on',
    'teacher_intro': INTRO,
}


def _latest_code():
    code_mail = [m for m in mail.outbox
                 if m.subject == 'Your PandaSpeak registration code'][-1]
    return re.search(r'\b(\d{6})\b', code_mail.body).group(1)


class TeacherIntroValidationTests(TestCase):
    def test_valid_intro_passes(self):
        self.assertIsNone(validate_teacher_intro(INTRO))

    def test_too_short_fails(self):
        self.assertIn('at least 300', validate_teacher_intro('我是老師。' * 10))

    def test_too_long_fails(self):
        self.assertIn('at most 1,000', validate_teacher_intro('我是老師。' * 300))

    def test_english_essay_fails(self):
        self.assertIn('Traditional Chinese',
                      validate_teacher_intro('I am a teacher. ' * 40))


class TeacherRegistrationFlowTests(TestCase):
    def _register_teacher(self, **overrides):
        response = self.client.post(reverse('register'), dict(FORM, **overrides))
        self.assertRedirects(response, reverse('register_code'))
        self.client.post(reverse('register_code'), {'code': _latest_code()})
        return User.objects.get(email=FORM['email'])

    def test_teacher_without_intro_is_rejected(self):
        data = dict(FORM)
        del data['teacher_intro']
        response = self.client.post(reverse('register'), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PendingRegistration.objects.exists())

    def test_student_needs_no_intro(self):
        data = dict(FORM, email='student@example.com')
        del data['is_teacher'], data['teacher_intro']
        data['date_of_birth'] = '2000-05-04'
        response = self.client.post(reverse('register'), data)
        self.assertRedirects(response, reverse('register_code'))

    def test_intro_reaches_account_and_manager_inbox(self):
        user = self._register_teacher()
        self.assertEqual(user.teacher_intro, INTRO)
        support = [m for m in mail.outbox
                   if m.to == ['pandaspeaksupport@gmail.com']]
        self.assertEqual(len(support), 1)
        self.assertEqual(support[0].subject, 'New PandaSpeak Teacher Application')
        self.assertIn(INTRO[:30], support[0].body)

    def test_teacher_verification_starts_review_but_does_not_activate(self):
        user = self._register_teacher()
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        url = reverse('verify_email', kwargs={
            'uidb64': uid, 'token': gen.make_token(user)})
        response = self.client.get(url)
        self.assertContains(response, 'Under Review')
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertIsNotNone(user.email_verified_at)

    def test_student_verification_still_activates(self):
        data = dict(FORM, email='student2@example.com')
        del data['is_teacher'], data['teacher_intro']
        data['date_of_birth'] = '2000-05-04'
        self.client.post(reverse('register'), data)
        self.client.post(reverse('register_code'), {'code': _latest_code()})
        user = User.objects.get(email='student2@example.com')
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        url = reverse('verify_email', kwargs={
            'uidb64': uid, 'token': gen.make_token(user)})
        self.client.get(url)
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_verified_teacher_awaiting_review_survives_the_sweep(self):
        user = self._register_teacher()
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified_at'])
        User.objects.filter(pk=user.pk).update(
            date_joined=timezone.now() - timedelta(hours=3))
        call_command('delete_unverified_users', stdout=StringIO())
        self.assertTrue(User.objects.filter(pk=user.pk).exists())

    def test_admin_approval_activates_and_emails_the_teacher(self):
        user = self._register_teacher()
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified_at'])
        admin_user = User.objects.create_superuser(
            email='boss@example.com', password='BossPass1!')
        self.client.force_login(admin_user)
        mail.outbox.clear()
        response = self.client.post(reverse('admin:account_customuser_changelist'), {
            'action': 'approve_teacher_accounts',
            '_selected_action': [str(user.pk)],
        })
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        approvals = [m for m in mail.outbox
                     if m.subject == 'Your PandaSpeak teacher account is approved']
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0].to, ['teacher@example.com'])
