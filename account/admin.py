from django.contrib import admin
from .models import (
    Announcement,
    AnnouncementDelivery,
    CustomUser,
    PlacementQuestion,
    PrivacyPolicy,
    TermsOfService,
)


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ('subject', 'created_by', 'created_at', 'queued_at', 'delivery_count')
    list_filter = ('created_at', 'queued_at')
    search_fields = ('subject', 'body', 'created_by__email')
    readonly_fields = ('created_at', 'queued_at')
    ordering = ('-created_at',)

    @admin.display(description='Deliveries')
    def delivery_count(self, obj):
        return obj.deliveries.count()


@admin.register(AnnouncementDelivery)
class AnnouncementDeliveryAdmin(admin.ModelAdmin):
    list_display = ('announcement', 'user', 'status')
    list_filter = ('status',)
    search_fields = ('announcement__subject', 'user__email')


@admin.register(CustomUser)
class CustomUserAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "last_name", "is_teacher", "is_staff", "stripe_connect_terms_accepted_at", "stripe_connect_terms_version")
    list_filter = ("is_teacher", "is_staff")
    search_fields = ("email", "first_name", "last_name", "stripe_account_id")
    readonly_fields = ("stripe_connect_terms_accepted_at", "stripe_connect_terms_version", "teacher_intro", "email_verified_at")
    actions = ("approve_teacher_accounts",)

    @admin.action(description="Approve teacher accounts (activates them)")
    def approve_teacher_accounts(self, request, queryset):
        """Cece (Jan 2, 2027): a teacher activates only after the
        manager reviews the Traditional Chinese self-introduction
        (it arrives in the support inbox at registration). Approving
        here activates the account and emails the teacher that they
        can sign in and connect Stripe for payouts."""
        from django.conf import settings
        from django.core.mail import send_mail
        approved, skipped = 0, 0
        for user in queryset:
            if not (user.is_teacher and not user.is_active
                    and user.email_verified_at is not None):
                skipped += 1
                continue
            user.is_active = True
            user.save(update_fields=["is_active"])
            approved += 1
            try:
                send_mail(
                    subject="Your PandaSpeak teacher account is approved",
                    message=(
                        f"Hello {user.first_name or 'PandaSpeak Teacher'},\n\n"
                        "Good news — your PandaSpeak teacher account is "
                        "approved and active. You can now sign in, and "
                        "connect Stripe from your teacher dashboard so "
                        "you can be paid for tutoring sessions.\n\n"
                        "Best regards,\n"
                        "PandaSpeak\n"
                        "Learn Chinese. Speak with Confidence.\n"
                        "https://pandaspeak.org"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[user.email],
                    fail_silently=False,
                )
            except Exception:
                pass
        self.message_user(
            request,
            f"Approved {approved} teacher account(s); "
            f"skipped {skipped} (not a verified, inactive teacher).")

admin.site.register(TermsOfService)
admin.site.register(PrivacyPolicy)
admin.site.register(PlacementQuestion)
