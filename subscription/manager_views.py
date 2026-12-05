from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.mail import send_mail
from django.db.models import Count, Max, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from account.models import Notification, CustomUser
from .models import StudentActivity, Subscription, SubscriptionConsentEvent, BlockedPurchaseEmail
from . import stripe_subscription_views


def _manager(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)


def _notify_dispute_suspension(local):
    student = local.user
    Notification.objects.create(
        user=student,
        title="PandaSpeak Access Suspended - Payment Dispute",
        message=(
            "A payment dispute has been reported for your PandaSpeak annual subscription. "
            "Your paid learning-material and activity access is suspended while the dispute remains open. "
            "If you did not intend to dispute this payment, please contact your bank or card issuer and ask them to withdraw the dispute. "
            "PandaSpeak will restore eligible access after Stripe confirms the dispute has been resolved in PandaSpeak's favor."
        ),
        link="/subscription/dispute-restricted/",
    )

    if student.email:
        greeting_name = student.first_name or student.get_full_name() or "Student"
        send_mail(
            subject="PandaSpeak Access Suspended - Payment Dispute",
            message=(
                f"Dear {greeting_name},\n\n"
                "We received notice through Stripe that a payment dispute has been opened for your PandaSpeak annual subscription. "
                "While the dispute is open, your access to PandaSpeak paid learning materials and activities has been suspended.\n\n"
                "If you did not intend to dispute this payment and would like your access restored, please contact your bank or card issuer and ask them to withdraw the dispute. "
                "PandaSpeak cannot restore access based only on a request from the cardholder; we must first receive confirmation through Stripe that the dispute has been resolved in PandaSpeak's favor. "
                "Once Stripe confirms that outcome and your subscription is otherwise eligible, PandaSpeak will restore your access automatically.\n\n"
                "If you have questions, please contact PandaSpeak Support at pandaspeaksupport@gmail.com.\n\n"
                "Best regards,\n"
                "PandaSpeak Team"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[student.email],
            fail_silently=True,
        )


def _subscription_from_dispute_checkout(dispute):
    """Verify a dispute through its Charge/PaymentIntent/Checkout Session.

    Older PandaSpeak subscriptions can keep the authoritative PandaSpeak user
    metadata on the Checkout Session rather than on the Subscription object.
    """
    api_key = stripe_subscription_views._subscription_api_key()
    charge_id = stripe_subscription_views._stripe_value(dispute, "charge")
    if not charge_id:
        return None, None

    charge = stripe.Charge.retrieve(charge_id, api_key=api_key)
    payment_intent_id = stripe_subscription_views._stripe_value(charge, "payment_intent")
    if not payment_intent_id:
        return None, charge_id

    sessions = stripe.checkout.Session.list(
        api_key=api_key,
        payment_intent=payment_intent_id,
        limit=10,
    )
    for session in sessions.auto_paging_iter():
        metadata = stripe_subscription_views._stripe_value(session, "metadata", {}) or {}
        if stripe_subscription_views._stripe_value(metadata, "purpose") != "pandaspeak_annual_subscription":
            continue
        sid = stripe_subscription_views._stripe_value(session, "subscription")
        if not sid:
            continue
        remote = stripe.Subscription.retrieve(sid, api_key=api_key)
        remote["metadata"] = metadata
        return remote, charge_id
    return None, charge_id


def _verified_subscription_from_dispute(dispute):
    # Prefer Checkout Session verification because that is where PandaSpeak's
    # purpose/user metadata lives for legacy annual subscriptions. The shared
    # subscription lookup remains a fallback for older invoice-based payments.
    remote, charge_id = _subscription_from_dispute_checkout(dispute)
    if remote is not None:
        return remote, charge_id
    return stripe_subscription_views._stripe_subscription_from_dispute(dispute)


@login_required
@user_passes_test(_manager)
def student_activity(request):
    query = (request.GET.get("q") or "").strip()
    selected_user_id = request.GET.get("student") or ""

    subscriptions = (
        Subscription.objects.select_related("user")
        .filter(user__is_teacher=False, user__is_staff=False)
        .annotate(last_activity=Max("user__student_activities__created_at"), activity_count=Count("user__student_activities"))
        .order_by("-last_activity", "user__email")
    )
    if query:
        subscriptions = subscriptions.filter(
            Q(user__email__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
        )

    activities = StudentActivity.objects.select_related("user")
    selected_subscription = None
    if selected_user_id:
        selected_subscription = subscriptions.filter(user_id=selected_user_id).first()
        if selected_subscription:
            activities = activities.filter(user_id=selected_subscription.user_id)
    else:
        activities = activities.none()

    return render(
        request,
        "subscription/manager_student_activity.html",
        {
            "subscriptions": subscriptions[:200],
            "activities": activities[:500],
            "selected_subscription": selected_subscription,
            "query": query,
        },
    )


@login_required
@user_passes_test(_manager)
@require_POST
def sync_existing_stripe_dispute(request, user_id):
    """Verify an existing Stripe dispute and attach it to the correct student."""
    local = Subscription.objects.select_related("user").filter(user_id=user_id).first()
    if not local or not local.stripe_subscription_id:
        messages.error(request, "This student does not have a Stripe annual subscription to verify.")
        return redirect(f"/subscription/manager/student-activity/?student={user_id}")

    dispute_id = (request.POST.get("stripe_dispute_id") or "").strip()
    if not dispute_id.startswith("du_"):
        messages.error(request, "Enter a valid Stripe dispute ID beginning with du_.")
        return redirect(f"/subscription/manager/student-activity/?student={user_id}")

    if local.dispute_external_id and local.dispute_external_id != dispute_id:
        messages.error(request, "A different Stripe dispute is already attached to this subscription. No changes were made.")
        return redirect(f"/subscription/manager/student-activity/?student={user_id}")

    try:
        dispute = stripe.Dispute.retrieve(
            dispute_id,
            api_key=stripe_subscription_views._subscription_api_key(),
        )
        remote, charge_id = _verified_subscription_from_dispute(dispute)
    except stripe.error.StripeError:
        messages.error(request, "Stripe could not verify that dispute right now. No access changes were made.")
        return redirect(f"/subscription/manager/student-activity/?student={user_id}")

    if remote is None:
        messages.error(
            request,
            "Stripe could not connect this dispute to a PandaSpeak annual subscription. No changes were made.",
        )
        return redirect(
            f"/subscription/manager/student-activity/?student={user_id}"
        )
    metadata = stripe_subscription_views._stripe_value(
        remote, "metadata", {}
    ) or {}
    purpose = str(
        stripe_subscription_views._stripe_value(
            metadata, "purpose", ""
        )
    ).strip()
    stripe_user_id = str(
        stripe_subscription_views._stripe_value(
            metadata, "user_id", ""
        )
    ).strip()
    if (
        purpose != "pandaspeak_annual_subscription"
        or stripe_user_id != str(user_id)
    ):
        messages.error(
            request,
            "Stripe's PandaSpeak user metadata does not match this student. No changes were made.",
        )
        return redirect(
            f"/subscription/manager/student-activity/?student={user_id}"
        )

    status = stripe_subscription_views._stripe_value(dispute, "status", "open") or "open"
    if status in ("won", "warning_closed"):
        messages.info(request, "Stripe shows this dispute as resolved in PandaSpeak's favor, so access was not blocked.")
        return redirect(f"/subscription/manager/student-activity/?student={user_id}")

    newly_blocked = not local.is_disputed
    local.is_disputed = True
    local.dispute_status = status
    local.dispute_provider = "stripe"
    local.dispute_external_id = dispute_id
    local.dispute_charge_id = charge_id or ""
    if not local.disputed_at:
        local.disputed_at = timezone.now()
    local.is_active = False
    local.plus_is_active = False
    local.save(update_fields=[
        "is_disputed",
        "dispute_status",
        "dispute_provider",
        "dispute_external_id",
        "dispute_charge_id",
        "disputed_at",
        "is_active",
        "plus_is_active",
    ])
    # Same consequence as the webhook path: a verified dispute blocks
    # the account itself, permanently (manual reactivation only).
    stripe_subscription_views._block_user_for_dispute(local)

    if newly_blocked:
        _notify_dispute_suspension(local)

    messages.success(
        request,
        f"Stripe dispute {dispute_id} was verified. {local.user.email} is now blocked from paid learning materials and activities while the dispute remains unresolved.",
    )
    return redirect(f"/subscription/manager/student-activity/?student={user_id}")


@login_required
@user_passes_test(_manager)
def acknowledgement_records(request):
    query = (request.GET.get('q') or '').strip()
    students = Subscription.objects.select_related('user').filter(user__is_teacher=False, user__is_staff=False)
    teachers = CustomUser.objects.filter(is_teacher=True)
    if query:
        students = students.filter(Q(user__email__icontains=query) | Q(user__first_name__icontains=query) | Q(user__last_name__icontains=query))
        teachers = teachers.filter(Q(email__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query))
    return render(request, 'subscription/manager_acknowledgements.html', {'student_records': students.order_by('-checkout_terms_accepted_at')[:500], 'teacher_records': teachers.order_by('-stripe_connect_terms_accepted_at')[:500], 'query': query, 'consent_events': SubscriptionConsentEvent.objects.select_related('user').filter(user__email__icontains=query).order_by('user__email', '-accepted_at')[:500]})


@login_required
@user_passes_test(_manager)
def school_subscriptions(request):
    """Manager page for school / group subscriptions paid offline by a school."""
    query = (request.GET.get("q") or "").strip()
    student_rows = []
    if query:
        students = (
            CustomUser.objects.filter(is_teacher=False, is_staff=False)
            .filter(
                Q(email__icontains=query)
                | Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
            )
            .order_by("email")[:50]
        )
        subs_by_user = {
            sub.user_id: sub
            for sub in Subscription.objects.filter(user_id__in=[student.id for student in students])
        }
        student_rows = [(student, subs_by_user.get(student.id)) for student in students]

    school_subs = (
        Subscription.objects.select_related("user", "activated_by")
        .filter(payment_source="school")
        .order_by("school_name", "user__email")
    )
    return render(
        request,
        "subscription/manager_school_subscriptions.html",
        {
            "query": query,
            "student_rows": student_rows,
            "school_subscriptions": school_subs,
            "default_end_date": (timezone.localdate() + timedelta(days=365)).isoformat(),
        },
    )


@login_required
@user_passes_test(_manager)
@require_POST
def school_subscription_activate(request):
    """Activate a base subscription for a student whose school paid PandaSpeak."""
    raw_student_id = (request.POST.get("student_id") or "").strip()
    student = None
    if raw_student_id.isdecimal():
        student = CustomUser.objects.filter(
            pk=raw_student_id, is_teacher=False, is_staff=False
        ).first()
    if student is None:
        messages.error(request, "Student not found. No changes were made.")
        return redirect("manager_school_subscriptions")

    school_name = (request.POST.get("school_name") or "").strip()[:200]
    if not school_name:
        messages.error(request, "Enter the school / group name before activating.")
        return redirect("manager_school_subscriptions")

    try:
        end_date = date.fromisoformat((request.POST.get("end_date") or "").strip())
    except ValueError:
        messages.error(request, "Enter a valid access end date.")
        return redirect("manager_school_subscriptions")
    if end_date < timezone.localdate():
        messages.error(request, "The access end date is in the past. Choose a future date.")
        return redirect("manager_school_subscriptions")

    subscription, _created = Subscription.objects.get_or_create(
        user=student,
        defaults={"subscription_plan": "standard", "subscription_cost": Decimal("15.00")},
    )
    if subscription.is_disputed:
        messages.error(
            request,
            f"{student.email} has a payment dispute on record. No changes were made.",
        )
        return redirect("manager_school_subscriptions")
    if (
        subscription.payment_source != "school"
        and subscription.is_active
        and (subscription.stripe_subscription_id or subscription.paypal_subscription_id)
    ):
        messages.error(
            request,
            f"{student.email} already has an active individual subscription. No changes were made.",
        )
        return redirect("manager_school_subscriptions")

    subscription.subscription_plan = "standard"
    subscription.subscription_cost = Decimal("15.00")
    subscription.is_active = True
    subscription.is_cancelled = False
    subscription.access_until = timezone.make_aware(
        datetime.combine(end_date, dt_time(23, 59, 59)),
        timezone.get_current_timezone(),
    )
    subscription.payment_source = "school"
    subscription.school_name = school_name
    subscription.activated_by = request.user
    subscription.activated_at = timezone.now()
    subscription.save()

    messages.success(
        request,
        f"School subscription activated for {student.email} through {school_name} until {end_date:%b %d, %Y}.",
    )
    return redirect("manager_school_subscriptions")


@login_required
@user_passes_test(_manager)
@require_POST
def school_subscription_deactivate(request):
    """Turn off a school-paid subscription; school fields stay for history."""
    raw_id = (request.POST.get("subscription_id") or "").strip()
    subscription = None
    if raw_id.isdecimal():
        subscription = (
            Subscription.objects.select_related("user")
            .filter(pk=raw_id, payment_source="school")
            .first()
        )
    if subscription is None:
        messages.error(request, "School subscription not found. No changes were made.")
        return redirect("manager_school_subscriptions")

    subscription.is_active = False
    subscription.save(update_fields=["is_active"])
    messages.success(
        request,
        f"School subscription deactivated for {subscription.user.email}.",
    )
    return redirect("manager_school_subscriptions")


@login_required(login_url="my_login")
@user_passes_test(_manager, login_url="my_login")
def manager_purchase_blocklist(request):
    """Manage known email addresses denied future PandaSpeak purchases."""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            email = (request.POST.get("email") or "").strip().lower()
            reason = (request.POST.get("reason") or "").strip()[:300]
            from django.core.validators import validate_email
            from django.core.exceptions import ValidationError
            try:
                validate_email(email)
            except ValidationError:
                messages.error(request, "Enter a valid email address.")
            else:
                block, created = BlockedPurchaseEmail.objects.get_or_create(
                    email=email, defaults={"reason": reason, "created_by": request.user}
                )
                messages.success(request, "Email added to the purchase blocklist." if created else "This email is already blocked.")
        elif action == "remove":
            pk = request.POST.get("block_id")
            deleted, _ = BlockedPurchaseEmail.objects.filter(pk=pk).delete() if pk and pk.isdecimal() else (0, {})
            if deleted:
                messages.success(request, "Email removed from the purchase blocklist.")
            else:
                messages.error(request, "Blocklist entry not found.")
        return redirect("manager_purchase_blocklist")
    entries = BlockedPurchaseEmail.objects.select_related("created_by").order_by("-created_at")
    system_blocks = Subscription.objects.filter(is_disputed=True).select_related("user").order_by("-disputed_at", "user__email")
    return render(request, "subscription/manager_purchase_blocklist.html", {"entries": entries, "system_blocks": system_blocks})
