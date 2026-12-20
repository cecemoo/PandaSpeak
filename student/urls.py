from django.urls import path
from . import views
from . import assessment
from . import bingo_views
from . import flashcard_views
from . import subscription_guard_views
from . import tone_views
from . import challenge_views
from . import word_drop_views
from . import word_chain_views
from . import treasure_hunt_views
from . import study_buddy_views
from . import ai_teacher_views, meeting_views
from . import dialogue_views
from . import listening_views
from . import places_views
from . import ai_conversation_views
from . import sentence_pattern_views
from . import culture_views
from . import culture_completion_views
from . import history_views
from . import plus_views
from subscription.decorators import subscription_required

urlpatterns = [
    path('student_dashboard/', views.student_dashboard, name='student_dashboard'),
    path('subscription_plans/', subscription_guard_views.guarded_subscription_plans, name='subscription_plans'),
    path('plus/', plus_views.plus_upgrade, name='plus_upgrade'),
    path('account_management_student/', views.account_management, name='account_management_student'),
    path('subscription_locked/', views.subscription_locked, name='subscription_locked'),
    path('access_learning_materials/', subscription_required(views.access_learning_materials), name='access_learning_materials'),
    path('learning_material_search/', subscription_required(views.learning_material_search), name='learning_material_search'),
    path('vocabularies/category/<int:category_id>/', subscription_required(views.vocabulary_category_page), name='vocabulary_category_page'),
    path('sentences/category/<int:category_id>/', subscription_required(views.sentence_category_page), name='sentence_category_page'),
    path('sentences/patterns/', sentence_pattern_views.sentence_patterns_home, name='sentence_patterns'),
    path('sentences/composer-data/', sentence_pattern_views.composer_data, name='sentence_composer_data'),
    path('sentences/my-sentences/save/', sentence_pattern_views.save_student_sentence, name='save_student_sentence'),
    path('sentences/free-build/words/', sentence_pattern_views.free_build_words, name='sentence_free_build_words'),
    path('sentences/free-build/check/', sentence_pattern_views.free_build_check, name='sentence_free_build_check'),
    path('sentences/free-build/save/', sentence_pattern_views.free_build_save, name='sentence_free_build_save'),
    path('sentences/my-sentences/<int:pk>/delete/', sentence_pattern_views.delete_student_sentence, name='delete_student_sentence'),
    path('idioms/category/<int:category_id>/', subscription_required(views.idiom_category_page), name='idiom_category_page'),
    path('pronunciations/', subscription_required(views.pronunciation_page), name='pronunciation_page'),
    path('pronunciations/next-tone-base/', subscription_required(tone_views.next_tone_base), name='next_tone_base'),
    path('cultural-insights/', subscription_required(culture_completion_views.cultural_insights), name='cultural_insights'),
    path('cultural-insights/lesson/<slug:slug>/', subscription_required(culture_completion_views.cultural_preview_detail), name='cultural_preview_detail'),
    path('cultural-insights/<int:pk>/', subscription_required(culture_views.cultural_insight_detail), name='cultural_insight_detail'),
    path('cultural-insights/<int:pk>/unlock/', subscription_required(culture_views.unlock_cultural_insight), name='unlock_cultural_insight'),
    path('chinese-history/', subscription_required(history_views.chinese_history), name='chinese_history'),
    path('chinese-history/dynasty/<slug:dynasty_slug>/', subscription_required(history_views.history_dynasty_detail), name='history_dynasty_detail'),
    path('chinese-history/lesson/<slug:slug>/', subscription_required(history_views.history_lesson_detail), name='history_lesson_detail'),
    path('flashcards/', subscription_required(flashcard_views.flashcards), name='student_flashcards'),
    path('flashcards/my-cards/', subscription_required(flashcard_views.manage_personal_flashcards), name='student_personal_flashcards'),
    path('flashcards/my-cards/<int:pk>/delete/', subscription_required(flashcard_views.delete_personal_flashcard), name='delete_personal_flashcard'),
    path('tests/', subscription_required(views.test_list), name='test_list'),
    path('tests/request-assessment/', subscription_required(assessment.request_assessment), name='request_assessment'),
    path('tests/requests/<int:request_id>/cancel/', subscription_required(assessment.cancel_assessment_request), name='cancel_assessment_request'),
    path('tests/<int:test_id>/', subscription_required(views.take_test), name='take_test'),
    path('tests/question/<int:question_id>/submit-speaking/', subscription_required(views.submit_speaking_answer), name='submit_speaking_answer'),
    path('tests/results/<int:submission_id>/', subscription_required(views.test_result), name='test_result'),
    path('test-results/', subscription_required(views.student_test_results), name='student_test_results'),
    path('surveys/<int:survey_id>/take/', subscription_required(views.take_learning_survey), name='take_learning_survey'),
    path('surveys/', subscription_required(views.student_survey_list), name='student_survey_list'),
    path('bingo/', subscription_required(bingo_views.bingo_game_list), name='student_bingo_list'),
    path('bingo/create/', subscription_required(bingo_views.create_personal_bingo), name='create_personal_bingo'),
    path('bingo/<int:game_id>/play/', subscription_required(bingo_views.play_bingo), name='play_bingo'),
    path('bingo/<int:game_id>/delete/', subscription_required(bingo_views.delete_personal_bingo), name='delete_personal_bingo'),
    path('chinese-challenge/', challenge_views.chinese_challenge, name='chinese_challenge'),
    path('chinese-challenge/question/', challenge_views.challenge_question, name='challenge_question'),
    path('treasure-hunt/', treasure_hunt_views.treasure_hunt, name='treasure_hunt'),
    path('treasure-hunt/state/', treasure_hunt_views.treasure_hunt_state, name='treasure_hunt_state'),
    path('ai-teacher/', subscription_required(ai_teacher_views.ai_teacher_page), name='ai_teacher'),
    path('ai-teacher/status/<int:pk>/', subscription_required(ai_teacher_views.ai_teacher_status), name='ai_teacher_status'),
    path('ai-teacher/retry/<int:pk>/', subscription_required(ai_teacher_views.ai_teacher_retry), name='ai_teacher_retry'),
    path('ai-teacher/video/<int:pk>.mp4', subscription_required(ai_teacher_views.ai_teacher_video), name='ai_teacher_video'),
    path('ai-teacher/complete/<int:pk>/', subscription_required(ai_teacher_views.ai_teacher_complete), name='ai_teacher_complete'),
    path('ai-teacher/learned/<int:pk>/', subscription_required(ai_teacher_views.ai_teacher_mark_learned), name='ai_teacher_mark_learned'),
    path('treasure-hunt/challenges/', treasure_hunt_views.treasure_hunt_challenges, name='treasure_hunt_challenges'),
    path('treasure-hunt/answer/', treasure_hunt_views.treasure_hunt_answer, name='treasure_hunt_answer'),
    path('treasure-hunt/reset/', treasure_hunt_views.treasure_hunt_reset, name='treasure_hunt_reset'),
    path('study-buddy/', study_buddy_views.study_buddy_home, name='study_buddy'),
    path('study-buddy/opt-in/', study_buddy_views.study_buddy_opt_in, name='study_buddy_opt_in'),
    path('study-buddy/identity/', study_buddy_views.study_buddy_identity, name='study_buddy_identity'),
    path('study-buddy/invite/<int:user_id>/', study_buddy_views.study_buddy_invite, name='study_buddy_invite'),
    path('study-buddy/invitations/<int:invite_id>/respond/', study_buddy_views.study_buddy_invite_respond, name='study_buddy_invite_respond'),
    path('study-buddy/invitations/<int:invite_id>/cancel/', study_buddy_views.study_buddy_invite_cancel, name='study_buddy_invite_cancel'),
    path('study-buddy/end/', study_buddy_views.study_buddy_end, name='study_buddy_end'),
    path('study-buddy/message/', study_buddy_views.study_buddy_message, name='study_buddy_message'),
    path('study-buddy/high-five/', study_buddy_views.study_buddy_high_five, name='study_buddy_high_five'),
    path('identity/setup/', study_buddy_views.identity_setup, name='identity_setup'),
    path('study-buddy/block/<int:user_id>/', study_buddy_views.study_buddy_block, name='study_buddy_block'),
    path('study-buddy/report/<int:user_id>/', study_buddy_views.study_buddy_report, name='study_buddy_report'),
    path('word-drop/', subscription_required(word_drop_views.word_drop), name='word_drop'),
    path('word-chain/', subscription_required(word_chain_views.word_chain), name='word_chain'),
    path('word-chain/new/', subscription_required(word_chain_views.word_chain_new), name='word_chain_new'),
    path('word-chain/play/', subscription_required(word_chain_views.word_chain_play), name='word_chain_play'),
    path('word-drop/items/', subscription_required(word_drop_views.word_drop_items), name='word_drop_items'),
    path('dialogues/', subscription_required(dialogue_views.dialogue_categories), name='dialogue_categories'),
    path('dialogues/<slug:category_slug>/', subscription_required(dialogue_views.dialogue_topics), name='dialogue_topics'),
    path('dialogues/play/<slug:topic_slug>/', subscription_required(dialogue_views.dialogue_play), name='dialogue_play'),
    path('listening/', subscription_required(listening_views.listening_home), name='listening_practice'),
    path('listening/<int:pk>/', subscription_required(listening_views.listening_dialogue), name='listening_dialogue'),
    path('famous-places/', subscription_required(places_views.famous_places), name='famous_places'),
    path('famous-places/complete/', subscription_required(places_views.famous_places_complete), name='famous_places_complete'),
    path('meetings/', meeting_views.meetings_home, name='meetings_home'),
    path('meetings/<int:pk>/opt-in/', meeting_views.meeting_opt_in, name='meeting_opt_in'),
    path('meetings/<int:pk>/opt-out/', meeting_views.meeting_opt_out, name='meeting_opt_out'),
    path('meetings/<int:pk>/room/', meeting_views.meeting_room, name='meeting_room'),
    path('meetings/<int:pk>/audio/status/', meeting_views.meeting_audio_status, name='meeting_audio_status'),
    path('meetings/<int:pk>/audio/<str:kind>.mp3', meeting_views.meeting_audio_file, name='meeting_audio_file'),
    path('meetings/<int:pk>/reply/', meeting_views.meeting_solo_reply, name='meeting_solo_reply'),
    path('meetings/<int:pk>/beacon/', meeting_views.meeting_room_beacon, name='meeting_room_beacon'),
    path('meetings/teacher-identity/', meeting_views.teacher_identity_settings, name='teacher_identity_settings'),
    path('meetings/manager/', meeting_views.manager_meetings, name='manager_meetings'),
    path('meetings/manager/<int:pk>/cancel/', meeting_views.manager_cancel_meeting, name='manager_cancel_meeting'),
    path('ai-conversation/', ai_conversation_views.ai_conversation, name='ai_conversation'),
    path('ai-conversation/traditionalize/', ai_conversation_views.ai_conversation_traditionalize, name='ai_conversation_traditionalize'),
    path('ai-conversation/reply/', ai_conversation_views.ai_conversation_reply, name='ai_conversation_reply'),
    path('ai-conversation/speech/', ai_conversation_views.ai_conversation_speech, name='ai_conversation_speech'),
    path('ai-usage-manager/', ai_conversation_views.ai_usage_manager, name='ai_usage_manager'),
    path('learning-materials/change-level/', subscription_required(views.change_learning_level), name='change_learning_level'),
    path('favorites/toggle/<str:item_type>/<int:item_id>/', subscription_required(views.toggle_favorite), name='toggle_favorite'),
    path('my-review/', subscription_required(views.my_review), name='my_review'),
    path('learned/toggle/<str:item_type>/<int:item_id>/', subscription_required(views.toggle_learned), name='toggle_learned'),
    path('learned/', subscription_required(views.learned_items), name='learned_items'),
]
