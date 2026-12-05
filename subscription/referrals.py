from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import PlusReward, Referral, Subscription


REFERRAL_SESSION_KEY = "pandaspeak_referral_code"
REFERRAL_COOKIE_NAME = "pandaspeak_referral_code"
REFERRAL_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
FREE_PLUS_DAYS = 30


def remember_referral(request, code):
    if code:
        request.session[REFERRAL_SESSION_KEY] = code.strip()[:32]


def referral_code_from_request(request):
    """The referral code captured for this visitor, if any.

    The session value (set when the visitor arrived with ?ref=) wins; the
    durable 30-day cookie is the fallback so a visitor who clicked a referral
    link, browsed around, and comes back to register later in the visit — or
    in a later visit within 30 days — is still attributed. Tie rule: the most
    recent referral click wins (last touch), matching the session behaviour
    this replaces; once registration stores the Referral row it is permanent
    and is never overwritten.
    """
    code = request.session.get(REFERRAL_SESSION_KEY, "") or request.COOKIES.get(
        REFERRAL_COOKIE_NAME, ""
    )
    return (code or "").strip()[:32]


def referral_code_for(user):
    # Stable without storing a second profile/token table.
    return f"ps{user.pk:x}invite"


def attach_referral_from_code(user, code):
    """Attach a new student once. Self-referrals and invalid codes are ignored."""
    if not code or Referral.objects.filter(referred_user=user).exists():
        return None
    if not (code.startswith("ps") and code.endswith("invite")):
        return None
    try:
        referrer_id = int(code[2:-6], 16)
    except (TypeError, ValueError):
        return None
    referrer = user.__class__.objects.filter(pk=referrer_id, is_active=True).first()
    if not referrer or referrer.pk == user.pk or referrer.is_staff:
        return None
    # Teachers may be referrers: they earn cash referral earnings (see
    # cash_referrals.py). The free Plus month promotion stays limited to
    # student referrers — grant_referral_rewards() enforces that.
    return Referral.objects.create(referrer=referrer, referred_user=user, code=code)


@transaction.atomic
def grant_referral_rewards(referred_user):
    """Grant exactly once, after a referred student's annual payment is confirmed."""
    referral = Referral.objects.select_for_update().filter(
        referred_user=referred_user,
        rewarded_at__isnull=True,
    ).first()
    if not referral:
        return False
    if getattr(referral.referrer, "is_teacher", False) or referral.referrer.is_staff:
        # Free Plus months are a student-referrer promotion only. Teacher
        # referrers earn through the cash referral program instead, so the
        # free-month behaviour is unchanged from before teachers could be
        # recorded as referrers.
        return False
    if referral.referrer.is_active:
        PlusReward.objects.get_or_create(user=referral.referrer, referral=referral)
    # A blocked referrer (is_active=False) is granted no free Plus month:
    # while the block stands none of their rewards are paid out or granted
    # (the cash program freezes their balance the same way). The referred
    # student's own free month is unaffected, and the one-time reward event
    # is still consumed (rewarded_at below) — it is not re-granted later.
    PlusReward.objects.get_or_create(user=referral.referred_user, referral=referral)
    referral.rewarded_at = timezone.now()
    referral.save(update_fields=["rewarded_at"])
    return True


@transaction.atomic
def activate_available_free_months(user):
    """Immediately stack all earned months for a student without paid Plus.

    Paid Plus subscribers keep rewards available for Stripe to consume at a
    future monthly renewal instead of changing local access while Stripe bills.
    """
    sub = Subscription.objects.select_for_update().filter(user=user, is_active=True).first()
    if not sub or sub.plus_is_active:
        return 0
    rewards = list(
        PlusReward.objects.select_for_update().filter(
            user=user,
            status=PlusReward.STATUS_AVAILABLE,
        ).order_by("created_at")
    )
    if not rewards:
        return 0
    now = timezone.now()
    start = max(now, sub.plus_promo_access_until or now)
    sub.plus_promo_access_until = start + timedelta(days=FREE_PLUS_DAYS * len(rewards))
    sub.save(update_fields=["plus_promo_access_until"])
    for reward in rewards:
        reward.status = PlusReward.STATUS_APPLIED
        reward.applied_at = now
    PlusReward.objects.bulk_update(rewards, ["status", "applied_at"])
    return len(rewards)


def activate_next_free_month(user):
    # Backward-compatible helper for existing callers.
    return bool(activate_available_free_months(user))


@transaction.atomic
def consume_paid_plus_reward(user):
    """Mark one queued paid-Plus reward used after Stripe confirms a free invoice."""
    reward = PlusReward.objects.select_for_update().filter(
        user=user,
        status=PlusReward.STATUS_AVAILABLE,
    ).order_by("created_at").first()
    if not reward:
        return False
    reward.status = PlusReward.STATUS_APPLIED
    reward.applied_at = timezone.now()
    reward.save(update_fields=["status", "applied_at"])
    return True


def available_reward_count(user):
    return PlusReward.objects.filter(user=user, status=PlusReward.STATUS_AVAILABLE).count()
