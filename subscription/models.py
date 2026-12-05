from django.db import models
from account.models import CustomUser



class BlockedPurchaseEmail(models.Model):
    """Manager-maintained list of email addresses denied new purchases."""
    email = models.EmailField(max_length=254, unique=True)
    reason = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        CustomUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="purchase_email_blocks_created",
    )

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email


class Subscription(models.Model):
    # Base PandaSpeak membership. This remains the $15/year subscription even
    # when the student purchases or cancels the optional monthly Plus add-on.
    subscription_plan = models.CharField(max_length=300)
    subscription_cost = models.DecimalField(max_digits=8, decimal_places=2)
    paypal_subscription_id = models.CharField(max_length=300, blank=True, null=True)
    stripe_subscription_id = models.CharField(max_length=300, blank=True, null=True)
    pending_stripe_checkout_id = models.CharField(max_length=300, blank=True, default="")
    checkout_terms_accepted_at = models.DateTimeField(blank=True, null=True)
    checkout_terms_version = models.CharField(max_length=40, blank=True, default="")
    is_active = models.BooleanField(default=False)
    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, unique=True)
    is_cancelled = models.BooleanField(default=False)
    access_until = models.DateTimeField(blank=True, null=True)

    # School / group subscriptions are paid to PandaSpeak by the school
    # (offline), then activated manually by a manager. They carry no Stripe or
    # PayPal subscription and never renew automatically.
    PAYMENT_SOURCE_CHOICES = [
        ("individual", "Individual"),
        ("school", "School / group"),
    ]
    payment_source = models.CharField(max_length=20, choices=PAYMENT_SOURCE_CHOICES, default="individual")
    school_name = models.CharField(max_length=200, blank=True, default="")
    activated_by = models.ForeignKey(
        CustomUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="school_activations",
    )
    activated_at = models.DateTimeField(null=True, blank=True)

    # Dispute protection. A disputed account is preserved as evidence, but its
    # learning-material access is blocked immediately.
    is_disputed = models.BooleanField(default=False)
    dispute_status = models.CharField(max_length=40, blank=True, default="")
    dispute_provider = models.CharField(max_length=20, blank=True, default="")
    dispute_external_id = models.CharField(max_length=300, blank=True, default="")
    dispute_charge_id = models.CharField(max_length=300, blank=True, default="")
    disputed_at = models.DateTimeField(blank=True, null=True)

    # Paid Plus and promotional Plus are deliberately separate. A referral
    # reward must never make Django say "free" while Stripe is still billing.
    plus_stripe_subscription_id = models.CharField(max_length=300, blank=True, null=True)
    plus_is_active = models.BooleanField(default=False)
    plus_is_cancelled = models.BooleanField(default=False)
    plus_access_until = models.DateTimeField(blank=True, null=True)
    plus_promo_access_until = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"{self.user} - {self.subscription_plan} subscription"


class SubscriptionConsentEvent(models.Model):
    """Append-only evidence of a student's explicit checkout confirmation."""
    user = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="subscription_consent_events")
    accepted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    terms_version = models.CharField(max_length=40)
    terms_accepted = models.BooleanField(default=True)
    faq_accepted = models.BooleanField(default=True)
    payment_provider = models.CharField(max_length=20, blank=True)
    checkout_status = models.CharField(max_length=30, default="initiated")
    provider_session_id = models.CharField(max_length=300, blank=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        ordering = ["-accepted_at"]


class StudentActivity(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name="student_activities")
    activity_type = models.CharField(max_length=80, default="page_access")
    method = models.CharField(max_length=10, blank=True)
    path = models.CharField(max_length=500)
    view_name = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True)
    response_status = models.PositiveSmallIntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["activity_type", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.user} - {self.activity_type} - {self.created_at:%Y-%m-%d %H:%M:%S}"


class RenewalSurveyInvite(models.Model):
    """One automatic renewal-survey invitation for a subscription period.

    Created by send_subscription_reminders when a student's base
    subscription period ends in 7 days (see subscription.renewal_survey).
    One invite per (user, period_end); completed_at is stamped when the
    student submits the system renewal survey.
    """
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="renewal_survey_invites")
    subscription = models.ForeignKey(
        "Subscription", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="renewal_survey_invites",
    )
    period_end = models.DateTimeField()
    sent_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "period_end"], name="unique_renewal_survey_invite"),
        ]
        ordering = ["-sent_at"]

    def __str__(self):
        return f"Renewal survey invite for {self.user} (period ends {self.period_end:%Y-%m-%d})"


class TutoringPayment(models.Model):
    student_name = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="student_payments")
    teacher_name = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="teacher_payments", blank=True, null=True)
    stripe_payment_id = models.CharField(max_length=300, blank=True, null=True)
    class_name = models.CharField(max_length=300)
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    is_paid = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    platform_fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=20.00)

    def __str__(self):
        return f"{self.student_name} - {self.class_name} payment"


from .referral_models import PlusReward, Referral  # noqa: E402,F401
from .cash_referral_models import ReferralEarning, ReferralPayout  # noqa: E402,F401
