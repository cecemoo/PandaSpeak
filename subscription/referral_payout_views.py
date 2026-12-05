"""Stripe Connect onboarding for cash referral payouts — open to every user.

Teachers already connect through the tutoring flow in course.views; both
flows write the same CustomUser.stripe_account_id, so a teacher who connected
for tutoring is already connected here (and vice versa). This flow exists so
students can connect too, and so either dashboard's Refer & Earn card can
refresh the payouts-enabled status.
"""
import logging

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone as django_timezone

logger = logging.getLogger(__name__)

REFERRAL_CONNECT_TERMS_VERSION = "2026-12-05"


def _api_key():
    return getattr(settings, "STRIPE_SUBSCRIPTION_SECRET_KEY", "") or settings.STRIPE_SECRET_KEY


def _dashboard_name(user):
    return "teacher_dashboard" if getattr(user, "is_teacher", False) else "student_dashboard"


def refresh_stripe_payout_status(user):
    """Fetch the connected account and store its payouts-enabled flag.

    Returns the Stripe account object, or None when there is no account or
    Stripe cannot be reached.
    """
    if not user.stripe_account_id:
        return None
    try:
        account = stripe.Account.retrieve(user.stripe_account_id, api_key=_api_key())
    except stripe.error.StripeError:
        logger.exception("Could not retrieve connected account for user %s", user.pk)
        return None
    enabled = bool(getattr(account, "payouts_enabled", False))
    if user.stripe_payouts_enabled != enabled:
        user.stripe_payouts_enabled = enabled
        user.save(update_fields=["stripe_payouts_enabled"])
    return account


@login_required(login_url="my_login")
def referral_stripe_onboard(request):
    user = request.user
    dashboard = _dashboard_name(user)
    # A first-time connection needs the payout terms acknowledged on the
    # Refer & Earn card; users who already have an account may simply refresh
    # their onboarding link (Stripe links expire and are single-use).
    if not user.stripe_account_id:
        if request.method != "POST" or request.POST.get("accept_referral_connect_terms") != "yes":
            messages.error(
                request,
                "Please review and acknowledge the referral payout terms before connecting Stripe.",
            )
            return redirect(dashboard)
        user.stripe_connect_terms_accepted_at = django_timezone.now()
        user.stripe_connect_terms_version = REFERRAL_CONNECT_TERMS_VERSION
        user.save(update_fields=["stripe_connect_terms_accepted_at", "stripe_connect_terms_version"])
    try:
        if not user.stripe_account_id:
            account = stripe.Account.create(
                type="express",
                country="US",
                email=user.email,
                capabilities={
                    "card_payments": {"requested": True},
                    "transfers": {"requested": True},
                },
                metadata={
                    "user_id": str(user.pk),
                    "purpose": "pandaspeak_referral_payouts",
                },
                api_key=_api_key(),
            )
            user.stripe_account_id = account.id
            user.save(update_fields=["stripe_account_id"])
        account_link = stripe.AccountLink.create(
            account=user.stripe_account_id,
            refresh_url=request.build_absolute_uri(reverse("referral_stripe_refresh")),
            return_url=request.build_absolute_uri(reverse("referral_stripe_return")),
            type="account_onboarding",
            api_key=_api_key(),
        )
        return redirect(account_link.url)
    except stripe.error.StripeError:
        logger.exception("Referral Stripe Connect onboarding failed for user %s", user.pk)
        messages.error(request, "Stripe could not start the account setup. Please try again.")
        return redirect(dashboard)


@login_required(login_url="my_login")
def referral_stripe_refresh(request):
    return redirect("referral_stripe_onboard")


@login_required(login_url="my_login")
def referral_stripe_return(request):
    user = request.user
    dashboard = _dashboard_name(user)
    if not user.stripe_account_id:
        messages.error(request, "No Stripe account was found.")
        return redirect(dashboard)
    account = refresh_stripe_payout_status(user)
    if account is None:
        messages.error(request, "Stripe account status could not be checked.")
    elif getattr(account, "details_submitted", False):
        if user.stripe_payouts_enabled:
            messages.success(request, "Your Stripe account is connected and payouts are enabled.")
        else:
            messages.success(
                request,
                "Your Stripe account information was submitted. Payouts will be enabled once Stripe finishes verifying your details.",
            )
    else:
        messages.warning(request, "Your Stripe account setup is not complete yet.")
    return redirect(dashboard)
