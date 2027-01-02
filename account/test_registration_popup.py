"""The popup shown immediately after a successful registration.

Cece (2026-12-09): a few signups never verified their email. The
post-registration page used to be a plain text block that was easy to
skim past; it now opens a modal telling the new user to check their
inbox and click the verification link, with the same guidance left on
the page underneath once the popup is dismissed.
"""
import re

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from .models import CustomUser

FORM_DATA = {
    'email': 'popup@example.com',
    'first_name': 'Popup',
    'last_name': 'Tester',
    'password1': 'Str0ng!Passw0rd',
    'password2': 'Str0ng!Passw0rd',
    'date_of_birth': '2001-02-03',
}


class RegistrationVerificationPopupTests(TestCase):
    def _register(self, **overrides):
        data = dict(FORM_DATA, **overrides)
        response = self.client.post(reverse('register'), data)
        if response.status_code == 302:
            # Email-code step (Cece, 2026-12-26): the account — and so
            # the verification popup page — comes only after the code.
            code_mail = [m for m in mail.outbox
                         if m.subject == 'Your PandaSpeak registration code'][-1]
            code = re.search(r'\b(\d{6})\b', code_mail.body).group(1)
            response = self.client.post(reverse('register_code'), {'code': code})
        return response

    def test_successful_signup_shows_verification_popup(self):
        response = self._register()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'account/verification_sent.html')
        # The modal itself and its auto-open script.
        self.assertContains(response, 'id="verifyEmailModal"')
        self.assertContains(response, 'new bootstrap.Modal(modalEl).show()')
        self.assertContains(response, 'Almost there — verify your email!')

    def test_popup_shows_the_registered_email_and_instructions(self):
        response = self._register()
        self.assertContains(response, 'popup@example.com')
        self.assertContains(response, "won't be able to sign in until your email is verified")
        self.assertContains(response, 'within <strong>30 minutes</strong>')
        self.assertContains(response, 'spam, junk or promotions folder')
        # The resend path is offered inside the popup.
        self.assertContains(response, reverse('resend_verification'))

    def test_guidance_remains_on_the_page_under_the_popup(self):
        response = self._register()
        # Page content (outside the modal) carries the same essentials,
        # so the guidance survives dismissing the popup.
        self.assertContains(response, '<h2>Check Your Email</h2>')
        self.assertContains(response, 'removed after 30 minutes')

    def test_teacher_signup_gets_the_popup_too(self):
        response = self._register(email='popup-teacher@example.com', is_teacher='on',
                                  teacher_intro='我是一位中文老師，教中文十年了。' * 40)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="verifyEmailModal"')
        self.assertContains(response, 'popup-teacher@example.com')

    def test_signup_still_starts_inactive_and_sends_verification_email(self):
        self._register()
        user = CustomUser.objects.get(email='popup@example.com')
        self.assertFalse(user.is_active)
        subjects = [m.subject for m in mail.outbox]
        self.assertIn('Verify Your PandaSpeak Email', subjects)

    def test_failed_signup_shows_no_popup(self):
        response = self._register(password2='Different!Passw0rd')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'account/register.html')
        self.assertNotContains(response, 'id="verifyEmailModal"')
