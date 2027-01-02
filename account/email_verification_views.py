import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.cache import cache
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import (base36_to_int, urlsafe_base64_decode,
                               urlsafe_base64_encode)

from .forms import CreateUserForm
from .models import CustomUser, Notification, PendingRegistration
from .push import send_push_to_user

logger = logging.getLogger(__name__)


# Cece (Jan 2, 2027): the activation link must be used within
# 30 minutes of being sent. Registration is an in-the-moment act —
# a real user clicks right away — and a short window clears bogus
# signups fast. Unverified accounts are deleted on the same window
# (see the delete_unverified_users command).
VERIFICATION_LINK_MAX_AGE_SECONDS = 30 * 60


class _EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """The stock token generator plus a 30-minute age limit.

    The stock timeout (PASSWORD_RESET_TIMEOUT, 3 days) is shared
    with password reset, so the shorter activation window is
    enforced here rather than by changing that setting.
    """

    def check_token(self, user, token):
        if not super().check_token(user, token):
            return False
        try:
            ts = base36_to_int(token.split('-')[0])
        except (ValueError, IndexError):
            return False
        age = self._num_seconds(self._now()) - ts
        return age <= VERIFICATION_LINK_MAX_AGE_SECONDS


email_verification_token_generator = _EmailVerificationTokenGenerator()


def _send_manager_registration_email(new_user, user_type):
    """Email the support inbox about a new registration.

    This notification lived in the old register view, which is no
    longer wired to a URL, so signups stopped emailing the inbox when
    the verification flow replaced it. A mail failure is logged, never
    raised — it must not break the signup.
    """
    if new_user.is_teacher:
        subject = 'New PandaSpeak Teacher Application'
        message = (
            'A new teacher account has been registered on PandaSpeak.\n\n'
            f'Name: {new_user.first_name} {new_user.last_name}\n'
            f'Email: {new_user.email}\n'
            'Account Type: Teacher\n'
            'Status: awaiting email verification, then manager review\n\n'
            'Self-introduction (Traditional Chinese):\n\n'
            f'{new_user.teacher_intro}\n\n'
            'To approve this teacher, open the admin, find the account, '
            'and run the "Approve teacher accounts" action. The account '
            'activates only after approval; the teacher can then sign in '
            'and connect Stripe for payouts.\n'
        )
    else:
        subject = 'New PandaSpeak Account Registration'
        message = (
            'A new account has been registered on PandaSpeak.\n\n'
            f'Name: {new_user.first_name} {new_user.last_name}\n'
            f'Email: {new_user.email}\n'
            f'Account Type: {user_type}\n'
            'Status: awaiting email verification\n'
        )
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=['pandaspeaksupport@gmail.com'],
            fail_silently=False,
        )
    except Exception:
        logger.exception(
            'Registration notification email failed for %s', new_user.email)
from subscription.models import Subscription
from subscription.referrals import (
    REFERRAL_COOKIE_MAX_AGE,
    REFERRAL_COOKIE_NAME,
    REFERRAL_SESSION_KEY,
    attach_referral_from_code,
    remember_referral,
)


def _is_pending_verification(user):
    """True only for an account still awaiting its FIRST verification.

    Verification (re)activation must apply to new signups only. An
    account that has signed in before is already verified, and an
    account with a payment dispute on record is blocked permanently
    (see subscription.stripe_subscription_views._block_user_for_dispute):
    neither may be reactivated by a verification link, or the block
    could be undone by simply asking for a fresh link.
    """
    if user.is_active or user.last_login is not None:
        return False
    subscription = Subscription.objects.filter(user=user).first()
    return not (
        subscription
        and (subscription.is_disputed or subscription.disputed_at is not None)
    )


def _send_verification_email(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token_generator.make_token(user)
    verification_url = request.build_absolute_uri(
        reverse('verify_email', kwargs={'uidb64': uid, 'token': token})
    )
    if user.is_teacher:
        next_step = (
            'After you verify, our manager reviews your introduction. '
            'Once you are approved we will email you — then you can '
            'sign in and connect Stripe to get paid.')
    else:
        next_step = 'After verification, you can sign in to PandaSpeak.'
    send_mail(
        subject='Verify Your PandaSpeak Email',
        message=(
            f'Hello {user.first_name or "PandaSpeak learner"},\n\n'
            'Thank you for registering with PandaSpeak. Please verify your email address by opening the link below:\n\n'
            f'{verification_url}\n\n'
            f'This link is valid for 30 minutes. {next_step}\n\n'
            'If you did not create this account, you can ignore this email.\n\n'
            'Best regards,\n'
            'PandaSpeak\n'
            'Learn Chinese. Speak with Confidence.\n'
            'https://pandaspeak.org'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


def _send_teacher_stripe_reminder(request, user):
    connect_path = reverse('course:stripe_connect_onboard')
    connect_url = request.build_absolute_uri(connect_path)
    title = 'Connect Stripe to Receive Tutoring Payments'
    reminder_message = (
        'Welcome to PandaSpeak! Your introduction is with our manager for '
        'review. Once your account is approved and you can sign in, connect '
        'your Stripe account here so you can receive payment for tutoring '
        'sessions.'
    )

    Notification.objects.create(
        user=user,
        title=title,
        message=reminder_message,
        link=connect_path,
    )

    send_mail(
        subject='PandaSpeak Teacher Reminder: Connect Stripe to Get Paid',
        message=(
            f'Hello {user.first_name or "PandaSpeak Teacher"},\n\n'
            'Welcome to PandaSpeak!\n\n'
            'To receive payment for tutoring sessions, you need to connect '
            'your Stripe account to PandaSpeak. Your account activates after '
            'our manager reviews your introduction; once you are approved '
            'and can sign in, complete your Stripe payout setup here:\n\n'
            f'{connect_url}\n\n'
            'You can create and manage your teaching activities, but tutoring '
            'payments cannot be paid out to you until your Stripe account is '
            'connected and ready to receive payouts.\n\n'
            'Best regards,\n'
            'PandaSpeak\n'
            'Learn Chinese. Speak with Confidence.\n'
            'https://pandaspeak.org'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


PENDING_SESSION_KEY = 'pending_registration_id'
CODE_TTL_MINUTES = 10
MAX_CODE_ATTEMPTS = 5
MAX_CODE_RESENDS = 3


def _new_code():
    return f'{secrets.randbelow(1000000):06d}'


def _send_registration_code(pending):
    """Give the pending registration a fresh code and email it.

    Only the hash is stored. Sending a new code invalidates the old
    one and restarts the 10-minute window.
    """
    code = _new_code()
    pending.code_hash = make_password(code)
    pending.code_sent_at = timezone.now()
    pending.attempts = 0
    pending.save(update_fields=['code_hash', 'code_sent_at', 'attempts'])
    send_mail(
        subject='Your PandaSpeak registration code',
        message=(
            f'Hello {pending.first_name or "PandaSpeak learner"},\n\n'
            'Enter this code on the PandaSpeak registration page to '
            'confirm your email address:\n\n'
            f'{code}\n\n'
            'The code expires in 10 minutes. After it is accepted, we '
            'will email you a verification link — click that link to '
            'finish creating your account.\n\n'
            'If you did not try to register with PandaSpeak, you can '
            'ignore this email; no account will be created.\n\n'
            'Best regards,\n'
            'PandaSpeak\n'
            'Learn Chinese. Speak with Confidence.\n'
            'https://pandaspeak.org'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[pending.email],
        fail_silently=False,
    )


def _create_account_from_pending(request, pending):
    """Create the (still inactive) account for a code-proven pending
    registration and run the same follow-ups registration always ran:
    verification-link email, teacher Stripe reminder, manager email
    and notifications. The account activates only when the emailed
    verification link is clicked (see verify_email)."""
    new_user = CustomUser(
        email=pending.email,
        first_name=pending.first_name,
        last_name=pending.last_name,
        is_teacher=pending.is_teacher,
        teacher_intro=pending.teacher_intro,
        date_of_birth=pending.date_of_birth,
        news_emails=pending.news_emails,
    )
    new_user.password = pending.password_hash
    # Only registrations created through this flow start inactive.
    # Existing users in the database are never modified.
    new_user.is_active = False
    new_user.save()

    # Teachers do not participate in the student referral promotion.
    if not new_user.is_teacher:
        attach_referral_from_code(new_user, pending.referral_code)

    _send_verification_email(request, new_user)

    if new_user.is_teacher:
        _send_teacher_stripe_reminder(request, new_user)

    user_type = 'Teacher' if new_user.is_teacher else 'Student'
    _send_manager_registration_email(new_user, user_type)
    managers = CustomUser.objects.filter(is_staff=True, is_active=True)
    registration_message = (
        f'{new_user.get_full_name() or new_user.email} '
        f'registered a new {user_type.lower()} account and is awaiting email verification.'
    )
    for manager in managers:
        Notification.objects.create(
            user=manager,
            title='New Account Registration',
            message=registration_message,
            link=reverse('manager_dashboard'),
        )
        send_push_to_user(
            manager,
            'New Account Registration',
            registration_message,
            reverse('manager_dashboard'),
        )

    pending.delete()
    request.session.pop(PENDING_SESSION_KEY, None)
    response = render(request, 'account/verification_sent.html', {
        'email': new_user.email, 'is_teacher': new_user.is_teacher})
    # The referral code is consumed by this registration; do not let the
    # durable cookie attribute a second account from the same browser.
    response.delete_cookie(REFERRAL_COOKIE_NAME)
    return response


def register(request):
    if request.user.is_authenticated:
        if request.user.is_staff:
            return redirect('manager_dashboard')
        if request.user.is_teacher:
            return redirect('teacher_dashboard')
        return redirect('student_dashboard')

    # Keep a valid referral code while the student completes registration.
    remember_referral(request, request.GET.get('ref', ''))
    form = CreateUserForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        # Cece (2026-12-26): the account is NOT created yet. The form
        # data is parked as a pending registration and a 6-digit code
        # is emailed; only entering the code creates the account (see
        # register_code), and the account still needs the verification
        # link click to activate.
        cleaned = form.cleaned_data
        referral_code = (
            request.session.get(REFERRAL_SESSION_KEY, '')
            or request.COOKIES.get(REFERRAL_COOKIE_NAME, '')
        )
        pending, _created = PendingRegistration.objects.update_or_create(
            email=cleaned['email'],
            defaults={
                'first_name': cleaned.get('first_name', ''),
                'last_name': cleaned.get('last_name', ''),
                'password_hash': make_password(cleaned['password1']),
                'is_teacher': bool(cleaned.get('is_teacher')),
                'teacher_intro': cleaned.get('teacher_intro', '') or '',
                'date_of_birth': cleaned.get('date_of_birth'),
                'news_emails': bool(cleaned.get('news_emails')),
                'referral_code': (referral_code or '')[:32],
                'code_hash': '',
                'resends': 0,
                'created_at': timezone.now(),
            },
        )
        _send_registration_code(pending)
        request.session[PENDING_SESSION_KEY] = pending.pk
        return redirect('register_code')

    response = render(request, 'account/register.html', {'RegisterForm': form})
    ref_code = (request.GET.get('ref') or '').strip()[:32]
    if ref_code:
        # Persist the referrer for 30 days alongside the session, so the
        # attribution survives browsing away and coming back to register.
        response.set_cookie(
            REFERRAL_COOKIE_NAME,
            ref_code,
            max_age=REFERRAL_COOKIE_MAX_AGE,
            httponly=True,
            samesite='Lax',
            secure=bool(getattr(settings, 'SESSION_COOKIE_SECURE', False)),
        )
    return response


def _pending_from_session(request):
    pending_id = request.session.get(PENDING_SESSION_KEY)
    if not pending_id:
        return None
    return PendingRegistration.objects.filter(pk=pending_id).first()


def _code_expired(pending):
    return timezone.now() > pending.code_sent_at + timedelta(minutes=CODE_TTL_MINUTES)


def register_code(request):
    """Second registration step: enter the emailed 6-digit code.

    A correct, unexpired code creates the account (inactive) and moves
    on to the verification-link step. Five wrong entries — or letting
    the code expire for good — discards the pending registration.
    """
    pending = _pending_from_session(request)
    if pending is None:
        return redirect('register')
    error = ''
    if request.method == 'POST':
        code = (request.POST.get('code') or '').strip()
        if _code_expired(pending):
            error = 'That code has expired. Send yourself a new code below.'
        elif pending.attempts >= MAX_CODE_ATTEMPTS:
            error = 'Too many incorrect codes. Please start registration again.'
            pending.delete()
            request.session.pop(PENDING_SESSION_KEY, None)
            return redirect('register')
        elif code and check_password(code, pending.code_hash):
            return _create_account_from_pending(request, pending)
        else:
            pending.attempts += 1
            pending.save(update_fields=['attempts'])
            remaining = MAX_CODE_ATTEMPTS - pending.attempts
            if remaining <= 0:
                pending.delete()
                request.session.pop(PENDING_SESSION_KEY, None)
                messages.error(
                    request,
                    'Too many incorrect codes. Please start registration again.')
                return redirect('register')
            error = f'That code does not match. {remaining} attempt(s) left.'
    return render(request, 'account/register_code.html', {
        'email': pending.email,
        'error': error,
        'can_resend': pending.resends < MAX_CODE_RESENDS,
    })


def register_code_resend(request):
    """Email a fresh registration code for the session's pending
    registration (at most MAX_CODE_RESENDS times per registration)."""
    pending = _pending_from_session(request)
    if pending is not None and request.method == 'POST':
        if pending.resends < MAX_CODE_RESENDS:
            pending.resends += 1
            pending.save(update_fields=['resends'])
            try:
                _send_registration_code(pending)
                messages.success(request, 'A new code was sent to your email.')
            except Exception:
                logger.exception('Registration code resend failed for %s', pending.email)
                messages.error(request, 'The code could not be sent. Please try again.')
        else:
            messages.error(request, 'No more codes can be sent. Please start registration again.')
    return redirect('register_code')


def verify_email(request, uidb64, token):
    try:
        user_id = force_str(urlsafe_base64_decode(uidb64))
        user = CustomUser.objects.get(pk=user_id)
    except (TypeError, ValueError, OverflowError, CustomUser.DoesNotExist):
        user = None

    if user is not None and email_verification_token_generator.check_token(user, token):
        if not user.is_active and _is_pending_verification(user):
            user.email_verified_at = timezone.now()
            if user.is_teacher:
                # Cece (Jan 2, 2027): a teacher's account activates
                # only after the manager approves the introduction.
                # Verifying the email starts that review; it does
                # not activate the account or unlock Stripe.
                user.save(update_fields=['email_verified_at'])
                return render(request, 'account/verification_teacher_pending.html', {
                    'email': user.email})
            user.is_active = True
            user.save(update_fields=['is_active', 'email_verified_at'])
        if not user.is_active:
            # A valid token, but this account is not awaiting
            # verification — it was blocked (e.g. after a payment
            # dispute). Verification never reactivates a blocked
            # account; reactivation is a manual decision only.
            return render(request, 'account/verification_invalid.html', status=400)
        messages.success(request, 'Your email has been verified. You can now sign in to PandaSpeak.')
        return redirect('my_login')

    return render(request, 'account/verification_invalid.html', status=400)


RESEND_PER_EMAIL_LIMIT = 3  # new links per address per hour
RESEND_PER_IP_LIMIT = 10  # resend requests per IP per hour


def resend_verification(request):
    """Send a fresh verification link to an unverified account.

    The response is identical whether the address is unknown, already
    verified, or rate-limited, so the form cannot be used to check
    which emails are registered.
    """
    sent = False
    if request.method == 'POST':
        email = (request.POST.get('email') or '').strip().lower()
        if email:
            forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
            ip = forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR', '')
            email_key = f'resend_verify_email:{email}'
            ip_key = f'resend_verify_ip:{ip}'
            email_count = cache.get(email_key, 0)
            ip_count = cache.get(ip_key, 0)
            if email_count < RESEND_PER_EMAIL_LIMIT and ip_count < RESEND_PER_IP_LIMIT:
                cache.set(email_key, email_count + 1, 3600)
                cache.set(ip_key, ip_count + 1, 3600)
                user = CustomUser.objects.filter(email__iexact=email, is_active=False).first()
                if user is not None and _is_pending_verification(user):
                    try:
                        _send_verification_email(request, user)
                    except Exception:
                        logger.exception('Resend verification email failed for %s', email)
            sent = True
    return render(request, 'account/resend_verification.html', {'sent': sent})
