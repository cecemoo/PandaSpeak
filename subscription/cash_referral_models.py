from django.conf import settings
from django.db import models

from .referral_models import Referral


class ReferralPayout(models.Model):
    """One monthly cash payout of referral earnings to a user's Stripe account."""

    STATUS_PENDING = "pending"
    STATUS_PAID = "paid"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_PAID, "Paid"),
        (STATUS_FAILED, "Failed"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="referral_payouts",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING)
    stripe_transfer_id = models.CharField(max_length=300, blank=True, default="")
    failure_reason = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Referral payout {self.pk} - {self.user} - ${self.amount} ({self.status})"


class ReferralEarning(models.Model):
    """$1 earned by a referrer for one subscription payment by a referred student.

    One row per payment: ``payment_reference`` is unique (Stripe invoice id or
    PayPal sale id, namespaced by provider) so duplicate webhook deliveries can
    never credit the same payment twice.
    """

    SOURCE_BASE = "base"
    SOURCE_PLUS = "plus"
    SOURCE_CHOICES = (
        (SOURCE_BASE, "Base subscription"),
        (SOURCE_PLUS, "Plus"),
    )

    PROVIDER_STRIPE = "stripe"
    PROVIDER_PAYPAL = "paypal"
    PROVIDER_CHOICES = (
        (PROVIDER_STRIPE, "Stripe"),
        (PROVIDER_PAYPAL, "PayPal"),
    )

    STATUS_PENDING = "pending"
    STATUS_PAID = "paid"
    STATUS_VOID = "void"
    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_PAID, "Paid"),
        (STATUS_VOID, "Void"),
    )

    referrer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="referral_earnings",
    )
    referred_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="referral_earnings_generated",
    )
    referral = models.ForeignKey(
        Referral,
        on_delete=models.CASCADE,
        related_name="cash_earnings",
    )
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    provider = models.CharField(max_length=10, choices=PROVIDER_CHOICES)
    # e.g. "stripe_invoice:in_..." or "paypal_sale:9AB...". Unique per payment.
    payment_reference = models.CharField(max_length=300, unique=True)
    # Provider identifiers used to match later refund/dispute events.
    provider_charge_id = models.CharField(max_length=300, blank=True, default="")
    provider_payment_intent_id = models.CharField(max_length=300, blank=True, default="")
    amount = models.DecimalField(max_digits=8, decimal_places=2, default="1.00")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING)
    payout = models.ForeignKey(
        ReferralPayout,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="earnings",
    )
    paid_at = models.DateTimeField(blank=True, null=True)
    voided_at = models.DateTimeField(blank=True, null=True)
    void_reason = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["referrer", "status"]),
            models.Index(fields=["provider_charge_id"]),
            models.Index(fields=["provider_payment_intent_id"]),
        ]

    def __str__(self):
        return (
            f"{self.referrer} earned ${self.amount} ({self.source}/{self.provider}) "
            f"from {self.referred_user} [{self.status}]"
        )
