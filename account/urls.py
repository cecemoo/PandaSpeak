from django.urls import path
from django.views.generic import TemplateView
from subscription import manager_views as purchase_manager_views
from . import views
from . import internal_views
from . import manager_tests
from . import manager_surveys
from . import managers
from . import announcement_views
from . import contact_views
from . import email_verification_views
from . import challenge_views, help_chat_views, password_reset_views
from django.contrib.auth import views as auth_views

urlpatterns = [
    path('internal/cron/lead-followups/', internal_views.lead_followups_trigger, name='lead_followups_trigger'),
    path('help-chat/', help_chat_views.help_chat, name='help_chat'),
    path('help-chat/guide/', help_chat_views.help_guide_view, name='help_guide'),
    path('challenge/next/', challenge_views.challenge_next, name='challenge_next'),
    path('manager/subcategories/', views.manage_learning_subcategory, name='manage_learning_subcategory'),
    path('manager/purchase-blocklist/', purchase_manager_views.manager_purchase_blocklist, name='manager_purchase_blocklist'),
    path('manager_dashboard/surveys/renewal-responses/', manager_surveys.manager_renewal_survey_responses, name='manager_renewal_survey_responses'),
    path('manager_dashboard/tests/', manager_tests.manager_test_list, name='manager_test_list'),
    path('manager_dashboard/tests/create/', manager_tests.manager_create_test, name='manager_create_test'),
    path('manager_dashboard/tests/grading/', manager_tests.manager_grading_list, name='manager_grading_list'),
    path('manager_dashboard/tests/grading/<int:submission_id>/', manager_tests.manager_grading_detail, name='manager_grading_detail'),
    path('manager_dashboard/tests/grading/answer/<int:answer_id>/', manager_tests.manager_grade_speaking_answer, name='manager_grade_speaking_answer'),
    path('manager_dashboard/tests/<int:test_id>/edit/', manager_tests.manager_edit_test, name='manager_edit_test'),
    path('manager_dashboard/tests/<int:test_id>/questions/', manager_tests.manager_test_questions, name='manager_test_questions'),
    path('manager_dashboard/tests/<int:test_id>/questions/<int:question_id>/delete/', manager_tests.manager_delete_test_question, name='manager_delete_test_question'),
    path('manager_dashboard/tests/<int:test_id>/publish/', manager_tests.manager_publish_test, name='manager_publish_test'),
    path('manager_dashboard/tests/<int:test_id>/delete/', manager_tests.manager_delete_test, name='manager_delete_test'),
    path('email-preferences/', announcement_views.preferences, name='email_preferences'),
    path('news/unsubscribe/<str:token>/', announcement_views.unsubscribe, name='news_unsubscribe'),
    path('announcements/', announcement_views.compose, name='announcements'),
    path('announcements/<int:pk>/', announcement_views.preview, name='announcement_preview'),
    path('', views.home, name='home'), path('about/', TemplateView.as_view(template_name='account/about.html'), name='about'), path('learn-traditional-chinese-online/', TemplateView.as_view(template_name='account/learn-traditional-chinese-online.html'), name='learn_traditional_chinese_online'), path('bopomofo-for-adults/', TemplateView.as_view(template_name='account/bopomofo-for-adults.html'), name='bopomofo_for_adults'), path('learn-chinese-idioms/', TemplateView.as_view(template_name='account/learn-chinese-idioms.html'), name='learn_chinese_idioms'), path('free-bopomofo-chart/', views.bopomofo_chart_lead, name='free_bopomofo_chart'), path('free-bopomofo-chart/sent/', TemplateView.as_view(template_name='account/free-bopomofo-chart-sent.html'), name='free_bopomofo_chart_sent'), path('free-chinese-idioms/', views.chinese_idioms_lead, name='free_chinese_idioms'), path('free-chinese-idioms/sent/', TemplateView.as_view(template_name='account/free-chinese-idioms-sent.html'), name='free_chinese_idioms_sent'), path('lead-unsubscribe/<str:token>/', views.lead_unsubscribe, name='lead_unsubscribe'), path('register/', email_verification_views.register, name='register'), path('register/code/', email_verification_views.register_code, name='register_code'), path('register/code/resend/', email_verification_views.register_code_resend, name='register_code_resend'), path('verify-email/<uidb64>/<token>/', email_verification_views.verify_email, name='verify_email'), path('resend-verification/', email_verification_views.resend_verification, name='resend_verification'), path('my_login/', views.my_login, name='my_login'), path('user_logout/', views.user_logout, name='user_logout'),
    path('contact/', contact_views.contact, name='contact'),
    path('password-reset/', auth_views.PasswordResetView.as_view(template_name='account/password_reset.html', email_template_name='account/password_reset_email.html', subject_template_name='account/password_reset_subject.txt'), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(template_name='account/password_reset_done.html'), name='password_reset_done'), path('password-reset-confirm/<uidb64>/<token>/', password_reset_views.PasswordResetConfirmView.as_view(template_name='account/password_reset_confirm.html'), name='password_reset_confirm'), path('password-reset-complete/', auth_views.PasswordResetCompleteView.as_view(template_name='account/password_reset_complete.html'), name='password_reset_complete'),
    path('faq/', views.faq, name='faq'), path('terms/', views.terms, name='terms'), path('privacy/', views.privacy, name='privacy'), path('manager_dashboard/', views.manager_dashboard, name='manager_dashboard'), path('booking_management/', views.booking_management, name='booking_management'), path('booking/<int:booking_id>/refund/', views.refund_booking, name='refund_booking'),
    path('categories/', views.categories, name='categories'), path('add_vocab_category/', views.add_vocab_category, name='add_vocab_category'), path('add_sentence_category/', views.add_sentence_category, name='add_sentence_category'), path('add_idiom_category/', views.add_idiom_category, name='add_idiom_category'),
    path('vocab_category/<int:category_id>/edit/', views.edit_vocab_category, name='edit_vocab_category'), path('sentence_category/<int:category_id>/edit/', views.edit_sentence_category, name='edit_sentence_category'), path('idiom_category/<int:category_id>/edit/', views.edit_idiom_category, name='edit_idiom_category'),
    path('vocab_category/<int:category_id>/delete/', views.delete_vocab_category, name='delete_vocab_category'), path('sentence_category/<int:category_id>/delete/', views.delete_sentence_category, name='delete_sentence_category'), path('idiom_category/<int:category_id>/delete/', views.delete_idiom_category, name='delete_idiom_category'),
    path('vocabularies/', views.vocabularies, name='vocabularies'), path('vocabulary/<int:vocab_id>/edit/', views.edit_vocabulary, name='edit_vocabulary'), path('vocabulary/<int:vocab_id>/delete/', views.delete_vocabulary, name='delete_vocabulary'),
    path('sentences/', views.sentences, name='sentences'), path('sentence/<int:sentence_id>/edit/', views.edit_sentence, name='edit_sentence'), path('sentence/<int:sentence_id>/delete/', views.delete_sentence, name='delete_sentence'),
    path('idioms/', views.idioms, name='idioms'), path('idiom/<int:idiom_id>/edit/', views.edit_idiom, name='edit_idiom'), path('idiom/<int:idiom_id>/delete/', views.delete_idiom, name='delete_idiom'),
    path('pronunciations/', views.pronunciations, name='pronunciations'), path('pronunciation/<int:pronunciation_id>/edit/', views.edit_pronunciation, name='edit_pronunciation'), path('pronunciation/<int:pronunciation_id>/delete/', views.delete_pronunciation, name='delete_pronunciation'),
    path('tones/', views.tones, name='tones'), path('tone/<int:tone_id>/edit/', views.edit_tone, name='edit_tone'), path('tone/<int:tone_id>/delete/', views.delete_tone, name='delete_tone'),
    path('lessons/', views.lessons, name='lessons'), path('lesson/<int:lesson_id>/delete/', views.delete_lesson, name='delete_lesson'),
    path('placement-questions/', views.manage_placement_questions, name='manage_placement_questions'), path('placement-questions/add/', views.add_placement_question, name='add_placement_question'), path('placement-test/', views.placement_test, name='placement_test'), path('placement-test/email-result/', views.email_placement_test_result, name='email_placement_test_result'),
    path('notifications/', views.notifications, name='notifications'), path('notifications/<int:notification_id>/read/', views.mark_notification_read, name='mark_notification_read'), path('push/subscribe/', views.save_push_subscription, name='save_push_subscription'), path('push/unsubscribe/', views.delete_push_subscription, name='delete_push_subscription'), path('service-worker.js', views.service_worker, name='service_worker'),
]
