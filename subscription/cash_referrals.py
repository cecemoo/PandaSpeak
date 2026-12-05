"""Cash referral program: $1 to the referrer on every subscription payment.

Runs alongside the free Plus month promotion (referrals.py). Attribution uses
the same Referral rows and the same per-user referral code/link; this module
only handles the money: crediting earnings on confirmed payments, voiding
them on refunds/disputes, balances, and the dashboard card context.
"""
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from .cash_referral_models import ReferralEarning, ReferralPayout
from .models import Referral, Subscription
from .referrals import referral_code_for

logger = logging.getLogger(__name__)

EARNING_AMOUNT = Decimal("1.00")
MINIMUM_PAYOUT = Decimal("10.00")

SOURCE_LABELS = {
    ReferralEarning.SOURCE_BASE: "Base subscription",
    ReferralEarning.SOURCE_PLUS: "Plus",
}


def credit_earning(*, payer, source, provider, payment_reference,
                  provider_charge_id="", provider_payment_intent_id=""):
    """Credit $1 to payer's referrer for one confirmed payment.

    Idempotent: ``payment_reference`` is unique, so a duplicate webhook
    delivery returns the existing earning instead of creating a second one.
    Returns the ReferralEarning, or None when no earning applies.
    """
    if not payer or not payment_reference:
        return None
    referral = (
        Referral.objects.select_related("referrer")
        .filter(referred_user=payer)
        .first()
    )
    if referral is None:
        return None
    referrer = referral.referrer
    if referrer.pk == payer.pk:
        return None  # No self-referral earnings, ever.
    if referrer.is_staff or not referrer.is_active:
        # Staff never earn. A blocked referrer (is_active=False — the
        # account-level block, e.g. after a subscription dispute) earns
        # nothing new while the block stands; earnings they already have
        # stay pending and frozen, never voided (see the payout command).
        # Both webhook crediting paths (Stripe invoice.paid, PayPal sale
        # completed) route through here, so this is the single choke point.
        return None
    earning, created = ReferralEarning.objects.get_or_create(
        payment_reference=payment_reference,
        defaults={
            "referrer": referrer,
            "referred_user": payer,
            "referral": referral,
            "source": source,
            "provider": provider,
            "provider_charge_id": provider_charge_id or "",
            "provider_payment_intent_id": provider_payment_intent_id or "",
            "amount": EARNING_AMOUNT,
        },
    )
    if created:
        logger.info(
            "Referral earning %s credited: referrer=%s payer=%s source=%s ref=%s",
            earning.pk, referrer.pk, payer.pk, source, payment_reference,
        )
    return earning


def _void_matching(qs, reason):
    now = timezone.now()
    count = 0
    for earning in qs:
        earning.status = ReferralEarning.STATUS_VOID
        earning.voided_at = now
        earning.void_reason = reason
        earning.save(update_fields=["status", "voided_at", "void_reason"])
        count += 1
    return count


def void_earning_by_reference(payment_reference, reason):
    """Void the earning created for one payment (e.g. a PayPal sale refund)."""
    if not payment_reference:
        return 0
    qs = ReferralEarning.objects.filter(
        payment_reference=payment_reference,
    ).exclude(status=ReferralEarning.STATUS_VOID)
    return _void_matching(qs, reason)


def void_earnings_for_charge(*, provider, charge_id="", payment_intent_id="",
                             payment_reference="", reason=""):
    """Void earnings tied to a refunded/disputed provider charge.

    Matches on whichever identifiers the event carries: the namespaced
    payment reference (Stripe invoice id), the charge id, or the payment
    intent id stored when the earning was credited.
    """
    from django.db.models import Q

    condition = Q()
    if payment_reference:
        condition |= Q(payment_reference=payment_reference)
    if charge_id:
        condition |= Q(provider_charge_id=charge_id)
    if payment_intent_id:
        condition |= Q(provider_payment_intent_id=payment_intent_id)
    if not condition:
        return 0
    qs = ReferralEarning.objects.filter(provider=provider).filter(condition).exclude(
        status=ReferralEarning.STATUS_VOID
    )
    return _void_matching(qs, reason)


def _sum(user, **filters):
    value = (
        ReferralEarning.objects.filter(referrer=user, **filters)
        .aggregate(total=Sum("amount"))
        .get("total")
    )
    return value or Decimal("0.00")


def earnings_summary(user):
    """Balance figures for the Refer & Earn dashboard card."""
    now = timezone.localtime()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    pending = _sum(user, status=ReferralEarning.STATUS_PENDING)
    paid = _sum(user, status=ReferralEarning.STATUS_PAID)
    this_month = (
        ReferralEarning.objects.filter(
            referrer=user, created_at__gte=month_start,
        )
        .exclude(status=ReferralEarning.STATUS_VOID)
        .aggregate(total=Sum("amount"))
        .get("total")
        or Decimal("0.00")
    )
    subscriber_ids = (
        ReferralEarning.objects.filter(referrer=user)
        .exclude(status=ReferralEarning.STATUS_VOID)
        .values_list("referred_user_id", flat=True)
        .distinct()
    )
    referred_subscribers = Subscription.objects.filter(
        user_id__in=list(subscriber_ids), is_active=True,
    ).count()
    recent = list(
        ReferralEarning.objects.filter(referrer=user)
        .order_by("-created_at")[:5]
    )
    for earning in recent:
        earning.source_label = SOURCE_LABELS.get(earning.source, earning.source)
    return {
        "referred_subscribers": referred_subscribers,
        "earnings_this_month": this_month,
        "pending_balance": pending,
        "total_earned": pending + paid,
        "recent_earnings": recent,
        "minimum_payout": MINIMUM_PAYOUT,
    }


def cash_referral_context(request):
    """Full context for the Refer & Earn card (both dashboards)."""
    user = request.user
    referral_path = reverse("register") + f"?ref={referral_code_for(user)}"
    context = {
        "cash_referral_url": request.build_absolute_uri(referral_path),
        "cash_stripe_connected": bool(user.stripe_account_id),
        "cash_stripe_payouts_enabled": bool(
            user.stripe_account_id and user.stripe_payouts_enabled
        ),
    }
    context.update(earnings_summary(user))
    return context


@transaction.atomic
def pending_balances_at_least(minimum=MINIMUM_PAYOUT):
    """User ids whose pending referral balance reaches the payout minimum.

    Blocked users (is_active=False) are excluded: their pending balance is
    frozen — the rows stay pending and untouched — and becomes payable
    again at the next payout run after a manual reactivation.
    """
    rows = (
        ReferralEarning.objects.filter(
            status=ReferralEarning.STATUS_PENDING, referrer__is_active=True,
        )
        .values("referrer_id")
        .annotate(total=Sum("amount"))
        .filter(total__gte=minimum)
        .order_by("referrer_id")
    )
    return [row["referrer_id"] for row in rows]
