from django.urls import path
from . import views
from . import stripe_subscription_views
from . import paypal_subscription_views
from . import subscription_guard_views
from . import cancel_views
from . import manager_views
from . import referral_payout_views

urlpatterns = [
    path('subscribe/', subscription_guard_views.guarded_subscribe, name='subscribe'),
    path('dispute-restricted/', subscription_guard_views.dispute_restricted, name='dispute_restricted'),
    path('manager/acknowledgements/', manager_views.acknowledgement_records, name='manager_acknowledgement_records'),
    path('manager/student-activity/', manager_views.student_activity, name='manager_student_activity'),
    path('manager/school-subscriptions/', manager_views.school_subscriptions, name='manager_school_subscriptions'),
    path('manager/school-subscriptions/activate/', manager_views.school_subscription_activate, name='manager_school_subscription_activate'),
    path('manager/school-subscriptions/deactivate/', manager_views.school_subscription_deactivate, name='manager_school_subscription_deactivate'),
    path('manager/student-activity/<int:user_id>/sync-stripe-dispute/', manager_views.sync_existing_stripe_dispute, name='manager_sync_stripe_dispute'),
    path('stripe/checkout/', subscription_guard_views.guarded_stripe_subscription_checkout, name='stripe_subscription_checkout'),
    path('stripe/upgrade-plus/', stripe_subscription_views.stripe_plus_upgrade, name='stripe_plus_upgrade'),
    path('stripe/plus-success/', stripe_subscription_views.stripe_plus_success, name='stripe_plus_success'),
    path('stripe/plus-migration/', stripe_subscription_views.stripe_plus_upgrade, name='stripe_plus_migration_checkout'),
    path('stripe/plus-migration-success/', stripe_subscription_views.stripe_plus_success, name='stripe_plus_migration_success'),
    path('stripe/success/', stripe_subscription_views.stripe_subscription_success, name='stripe_subscription_success'),
    path('stripe/webhook/', stripe_subscription_views.stripe_subscription_webhook, name='stripe_subscription_webhook'),
    path('paypal/webhook/', paypal_subscription_views.paypal_subscription_webhook, name='paypal_subscription_webhook'),
    path('checkout/<int:payment_id>/', views.create_tutoring_checkout_session, name='create_tutoring_checkout_session'),
    path('success/', paypal_subscription_views.paypal_subscription_success, name='subscription_success'),
    path('referrals/stripe/onboard/', referral_payout_views.referral_stripe_onboard, name='referral_stripe_onboard'),
    path('referrals/stripe/refresh/', referral_payout_views.referral_stripe_refresh, name='referral_stripe_refresh'),
    path('referrals/stripe/return/', referral_payout_views.referral_stripe_return, name='referral_stripe_return'),
    path('cancel-plus/', cancel_views.cancel_plus, name='cancel_plus'),
    path('cancel/', cancel_views.cancel_subscription, name='cancel_subscription'),
]
