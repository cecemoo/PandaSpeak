from django.contrib import admin

from .models import (
    AssessmentRequest, BuddyBlock, BuddyHighFive, BuddyInvitation,
    BuddyMessage, BuddyPair, PairRankState,
    BuddyReport, CulturalInsight, CulturalInsightUnlock, LanguageTest,
    StudentSpeakingAnswer, StudentTestSubmission, StudentListeningAnswer,
    StudyBuddyProfile, StudentSentence, TreasureHuntProgress, WeeklyStudentPoints,
    WordChainRecord,
    WeeklyTeamPoints,
)


@admin.register(CulturalInsight)
class CulturalInsightAdmin(admin.ModelAdmin):
    list_display = ('title', 'chinese_title', 'level', 'category', 'is_published', 'order', 'updated_at')
    list_filter = ('level', 'category', 'is_published')
    search_fields = ('title', 'chinese_title', 'summary', 'content')
    list_editable = ('is_published', 'order')
    ordering = ('level', 'order', 'title')


@admin.register(CulturalInsightUnlock)
class CulturalInsightUnlockAdmin(admin.ModelAdmin):
    list_display = ('student', 'insight', 'unlocked_at')
    list_filter = ('insight__level', 'insight__category')
    search_fields = ('student__email', 'insight__title', 'insight__chinese_title')
    readonly_fields = ('unlocked_at',)


@admin.register(TreasureHuntProgress)
class TreasureHuntProgressAdmin(admin.ModelAdmin):
    list_display = ('student', 'level', 'mode', 'total_score', 'chest_unlocked', 'updated_at')
    list_filter = ('level', 'mode', 'chest_unlocked')
    search_fields = ('student__email',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(StudyBuddyProfile)
class StudyBuddyProfileAdmin(admin.ModelAdmin):
    list_display = ('student', 'opted_in', 'nickname', 'nickname_only',
                    'image_type', 'image_key', 'updated_at')
    list_filter = ('opted_in', 'nickname_only', 'image_type')
    search_fields = ('student__email', 'student__first_name', 'student__last_name', 'nickname')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(BuddyPair)
class BuddyPairAdmin(admin.ModelAdmin):
    list_display = ('user_a', 'user_b', 'level', 'created_at')
    list_filter = ('level',)
    search_fields = ('user_a__email', 'user_b__email')
    readonly_fields = ('created_at',)


@admin.register(BuddyInvitation)
class BuddyInvitationAdmin(admin.ModelAdmin):
    list_display = ('sender', 'receiver', 'status', 'created_at', 'responded_at')
    list_filter = ('status',)
    search_fields = ('sender__email', 'receiver__email')
    readonly_fields = ('created_at', 'responded_at')


@admin.register(BuddyMessage)
class BuddyMessageAdmin(admin.ModelAdmin):
    list_display = ('sender', 'pair', 'created_at')
    search_fields = ('sender__email', 'body')
    readonly_fields = ('pair', 'sender', 'body', 'created_at')


@admin.register(BuddyHighFive)
class BuddyHighFiveAdmin(admin.ModelAdmin):
    list_display = ('sender', 'receiver', 'pair', 'date', 'created_at')
    list_filter = ('date',)
    search_fields = ('sender__email', 'receiver__email')
    readonly_fields = ('pair', 'sender', 'receiver', 'date', 'created_at')


@admin.register(PairRankState)
class PairRankStateAdmin(admin.ModelAdmin):
    list_display = ('pair', 'last_rank', 'last_event_rank',
                    'high_five_available_a', 'high_five_available_b',
                    'updated_at')
    search_fields = ('pair__user_a__email', 'pair__user_b__email')
    readonly_fields = ('pair', 'last_rank', 'last_event_rank',
                       'high_five_available_a', 'high_five_available_b',
                       'updated_at')


@admin.register(BuddyBlock)
class BuddyBlockAdmin(admin.ModelAdmin):
    list_display = ('blocker', 'blocked', 'created_at')
    search_fields = ('blocker__email', 'blocked__email')
    readonly_fields = ('created_at',)


@admin.register(BuddyReport)
class BuddyReportAdmin(admin.ModelAdmin):
    list_display = ('reporter', 'reported', 'reason', 'created_at')
    search_fields = ('reporter__email', 'reported__email', 'reason')
    readonly_fields = ('reporter', 'reported', 'reason', 'created_at')
    ordering = ('-created_at',)


@admin.register(WeeklyStudentPoints)
class WeeklyStudentPointsAdmin(admin.ModelAdmin):
    list_display = ('student', 'iso_year', 'iso_week', 'points')
    list_filter = ('iso_year', 'iso_week')
    search_fields = ('student__email',)


@admin.register(WeeklyTeamPoints)
class WeeklyTeamPointsAdmin(admin.ModelAdmin):
    list_display = ('pair', 'iso_year', 'iso_week', 'points')
    list_filter = ('iso_year', 'iso_week')
    search_fields = ('pair__user_a__email', 'pair__user_b__email')


admin.site.register(LanguageTest)
admin.site.register(StudentSpeakingAnswer)


@admin.register(AssessmentRequest)
class AssessmentRequestAdmin(admin.ModelAdmin):
    list_display = ('student', 'level', 'test_type', 'status', 'created_at')
    list_filter = ('status', 'level', 'test_type')
    search_fields = ('student__email',)
    ordering = ('-created_at',)


class StudentListeningAnswerInline(admin.TabularInline):
    model = StudentListeningAnswer
    extra = 0
    can_delete = False
    readonly_fields = ('question', 'answer', 'is_correct', 'score')
    fields = readonly_fields
    show_change_link = False


class StudentSpeakingAnswerInline(admin.TabularInline):
    model = StudentSpeakingAnswer
    extra = 0
    can_delete = False
    readonly_fields = ('question', 'audio_file', 'score', 'teacher_feedback', 'submitted_at')
    fields = readonly_fields
    show_change_link = False


@admin.register(StudentTestSubmission)
class StudentTestSubmissionAdmin(admin.ModelAdmin):
    list_display = ('student', 'test', 'submitted_at', 'listening_score',
                    'speaking_score', 'total_score', 'grading_status')
    list_filter = ('is_graded', 'test__test_type', 'submitted_at')
    search_fields = ('student__email', 'test__title')
    readonly_fields = ('student', 'test', 'submitted_at', 'listening_score',
                       'speaking_score', 'total_score', 'is_graded')
    inlines = (StudentListeningAnswerInline, StudentSpeakingAnswerInline)
    ordering = ('-submitted_at',)

    @admin.display(description='Status')
    def grading_status(self, obj):
        if obj.is_graded:
            return 'Graded'
        if obj.speaking_answers.filter(score__isnull=True).exists():
            return 'Waiting for speaking grade'
        return 'Completed'


@admin.register(WordChainRecord)
class WordChainRecordAdmin(admin.ModelAdmin):
    list_display = ('student', 'best_chain_length', 'games_played', 'games_won', 'updated_at')
    list_filter = ()
    search_fields = ('student__email',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(StudentSentence)
class StudentSentenceAdmin(admin.ModelAdmin):
    list_display = ('student', 'composed_text', 'pattern', 'created_at')
    search_fields = ('student__email', 'composed_text')
    readonly_fields = ('student', 'pattern', 'source_sentence', 'frame_text',
                       'filler_text', 'fillers', 'composed_text',
                       'composed_pinyin', 'created_at')


from .models import ListeningAttempt, ListeningDialogue, ListeningQuestion


class ListeningQuestionInline(admin.TabularInline):
    model = ListeningQuestion
    extra = 3
    ordering = ('order',)


@admin.register(ListeningDialogue)
class ListeningDialogueAdmin(admin.ModelAdmin):
    list_display = ('title_en', 'title_zh', 'category', 'level', 'duration_seconds', 'is_active', 'sort_order')
    list_filter = ('level', 'category', 'is_active')
    search_fields = ('title_en', 'title_zh', 'setting')
    list_editable = ('is_active', 'sort_order')
    ordering = ('level', 'sort_order', 'title_en')
    inlines = (ListeningQuestionInline,)
    prepopulated_fields = {'slug': ('title_en',)}


@admin.register(ListeningAttempt)
class ListeningAttemptAdmin(admin.ModelAdmin):
    list_display = ('student', 'dialogue', 'correct_count', 'total_questions', 'created_at')
    list_filter = ('dialogue__level', 'dialogue__category')
    search_fields = ('student__email', 'dialogue__title_en')
    readonly_fields = ('student', 'dialogue', 'correct_count', 'total_questions', 'answers', 'created_at')
