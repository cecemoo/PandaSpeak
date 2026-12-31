from django.db import models
from django.utils import timezone

from account.models import CustomUser
from course.models import StudentGroup
from django.conf import settings
from teacher.models import Vocabulary, Sentence, Idiom


class CulturalInsight(models.Model):
    LEVEL_CHOICES = [('level2', 'Level II'), ('level3', 'Level III')]
    CATEGORY_CHOICES = [
        ('daily', 'Daily Life & Etiquette'), ('festival', 'Festivals & Traditions'),
        ('food', 'Food & Dining'), ('language', 'Language & Communication'),
        ('society', 'Society & Relationships'), ('history', 'History & Heritage'),
        ('regional', 'Regional Culture'), ('modern', 'Modern Culture'),
    ]
    title = models.CharField(max_length=200)
    chinese_title = models.CharField(max_length=200, blank=True)
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='daily')
    summary = models.CharField(max_length=350)
    content = models.TextField()
    useful_chinese = models.TextField(blank=True, help_text='Optional useful Traditional Chinese words or expressions.')
    did_you_know = models.TextField(blank=True)
    image = models.ImageField(upload_to='cultural_insights/', blank=True, null=True)
    audio = models.FileField(upload_to='cultural_insights/audio/', blank=True, null=True)
    is_published = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['level', 'order', 'title']

    def __str__(self):
        return f'{self.get_level_display()} - {self.title}'


class CulturalInsightUnlock(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cultural_insight_unlocks')
    insight = models.ForeignKey(CulturalInsight, on_delete=models.CASCADE, related_name='student_unlocks')
    unlocked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'insight'], name='unique_student_cultural_insight')]
        ordering = ['-unlocked_at']

    def __str__(self):
        return f'{self.student} - {self.insight}'


class CulturalInsightCompletion(models.Model):
    """Tracks completion of the built-in Cultural Insight lessons by stable lesson slug."""
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cultural_insight_completions')
    lesson_slug = models.SlugField(max_length=100)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'lesson_slug'], name='unique_student_cultural_lesson_completion')]
        ordering = ['-completed_at']

    def __str__(self):
        return f'{self.student} - {self.lesson_slug}'


class AchievementCelebration(models.Model):
    """Server-side record that an achievement has already been celebrated
    with the dashboard popup, so the popup fires once per achievement
    instead of relying on browser storage (which resets on a new
    browser/device or in private browsing). The sentinel name
    '__baseline__' marks that a student's pre-existing achievements were
    recorded without a popup when the tracking started for them."""
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='achievement_celebrations')
    achievement_name = models.CharField(max_length=100)
    celebrated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'achievement_name'], name='unique_student_achievement_celebration')]


class HistoryLessonCompletion(models.Model):
    """Tracks completion of built-in Chinese History lessons independently from culture lessons."""
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='history_lesson_completions')
    lesson_slug = models.SlugField(max_length=100)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'lesson_slug'], name='unique_student_history_lesson_completion')]
        ordering = ['-completed_at']

    def __str__(self):
        return f'{self.student} - {self.lesson_slug}'


class DialogueFreePlay(models.Model):
    """The one free Dialogue listening practice a non-Plus student may claim.

    Dialogue listening is a Plus feature; each student without Plus gets a
    single free dialogue — the first topic they open — which stays replayable.
    """
    student = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dialogue_free_play')
    topic_slug = models.SlugField(max_length=100)
    claimed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.student} - free dialogue {self.topic_slug}'


class AIConversationUsage(models.Model):
    KIND_CHOICES = [('reply', 'AI Reply'), ('speech', 'AI Speech'), ('sentence_check', 'Sentence Check')]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ai_conversation_usage')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    model_name = models.CharField(max_length=100, blank=True)
    input_units = models.PositiveIntegerField(default=0)
    output_units = models.PositiveIntegerField(default=0)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    cached = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['student', 'created_at']), models.Index(fields=['kind', 'created_at'])]


class AICachedSpeech(models.Model):
    cache_key = models.CharField(max_length=64, unique=True)
    voice = models.CharField(max_length=20)
    text = models.TextField()
    audio = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(auto_now=True)


# Every test is timed; a test without an instructor-set limit uses this default.
DEFAULT_TEST_TIME_LIMIT_MINUTES = 30


class LanguageTest(models.Model):
    TEST_TYPES = [('speaking', 'Speaking'), ('listening', 'Listening'), ('mixed', 'Speaking & Listening')]
    title = models.CharField(max_length=200)
    teacher = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='language_tests', limit_choices_to={'is_teacher': True}, null=True, blank=True)
    level = models.CharField(max_length=50)
    test_type = models.CharField(max_length=20, choices=TEST_TYPES)
    description = models.TextField(blank=True)
    available_from = models.DateTimeField(blank=True, null=True)
    available_until = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    is_published = models.BooleanField(default=False)
    notification_sent = models.BooleanField(default=False)
    time_limit_minutes = models.PositiveIntegerField(null=True, blank=True, help_text='Optional time limit per student in minutes')
    student_group = models.ForeignKey(StudentGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='language_tests')
    assigned_students = models.ManyToManyField(CustomUser, blank=True, related_name='assigned_tests')
    is_manager_test = models.BooleanField(default=False)
    def __str__(self): return self.title

class AssessmentRequest(models.Model):
    """A student's request for a comprehensive assessment test.

    Assessments are generated instantly from the level's materials.
    Listening-only tests never create one of these; a generated speaking
    or speaking & listening test records one already fulfilled, linked to
    the test (fulfilled_test) — that link is what makes the test show up
    in the manager grading pages, where a manager scores the speaking
    part. Only when a level lacks the material for instant generation is
    a request left pending: the PandaSpeak team then prepares the test by
    hand from the manager dashboard (assigned to the student via
    LanguageTest.assigned_students) and the request is marked fulfilled
    when that test is published.
    """
    LEVEL_CHOICES = [('level1', 'Level I'), ('level2', 'Level II'), ('level3', 'Level III')]
    TEST_TYPE_CHOICES = [('speaking', 'Speaking'), ('mixed', 'Speaking & Listening')]
    STATUS_CHOICES = [('pending', 'Pending'), ('fulfilled', 'Fulfilled'), ('cancelled', 'Cancelled')]
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='assessment_requests')
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES)
    test_type = models.CharField(max_length=20, choices=TEST_TYPE_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    fulfilled_test = models.ForeignKey(LanguageTest, on_delete=models.SET_NULL, null=True, blank=True, related_name='assessment_requests')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self): return f"{self.student.email} - {self.get_level_display()} {self.get_test_type_display()} ({self.get_status_display()})"

class TestQuestion(models.Model):
    QUESTION_TYPES = [('listen_mc', 'Listening - Multiple Choice'), ('speak_read', 'Speaking - Read Aloud')]
    test = models.ForeignKey(LanguageTest, on_delete=models.CASCADE, related_name='questions')
    question_type = models.CharField(max_length=20, choices=QUESTION_TYPES)
    prompt = models.TextField()
    choice_a = models.CharField(max_length=500, blank=True, null=True); choice_b = models.CharField(max_length=500, blank=True, null=True); choice_c = models.CharField(max_length=500, blank=True, null=True); choice_d = models.CharField(max_length=500, blank=True, null=True)
    audio = models.FileField(upload_to='test_audio/', blank=True, null=True)
    correct_answer = models.TextField(blank=True, null=True)
    points = models.PositiveIntegerField(default=1); order = models.PositiveIntegerField(default=1)
    def __str__(self): return f"{self.test.title} - Question {self.order}"

class TimedTestAttempt(models.Model):
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    test = models.ForeignKey(LanguageTest, on_delete=models.CASCADE)
    started_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField()
    draft_answers = models.JSONField(default=dict, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    auto_submitted = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'test'], name='unique_timed_test_attempt')]

class StudentTestSubmission(models.Model):
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE); test = models.ForeignKey(LanguageTest, on_delete=models.CASCADE)
    submitted_at = models.DateTimeField(auto_now_add=True); listening_score = models.FloatField(blank=True, null=True); speaking_score = models.FloatField(blank=True, null=True); total_score = models.FloatField(blank=True, null=True); is_graded = models.BooleanField(default=False)
    def __str__(self): return f"{self.student.email} - {self.test.title}"

class StudentListeningAnswer(models.Model):
    submission = models.ForeignKey(StudentTestSubmission, on_delete=models.CASCADE); question = models.ForeignKey(TestQuestion, on_delete=models.CASCADE); answer = models.TextField(); is_correct = models.BooleanField(default=False); score = models.FloatField(default=0)
    def __str__(self): return f"{self.submission.student.email} - {self.question.test.title} - Question {self.question.order}"

class StudentSpeakingAnswer(models.Model):
    submission = models.ForeignKey(StudentTestSubmission, on_delete=models.CASCADE, related_name='speaking_answers', blank=True, null=True)
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE); question = models.ForeignKey(TestQuestion, on_delete=models.CASCADE); submitted_at = models.DateTimeField(auto_now_add=True); email_sent = models.BooleanField(default=False); email_sent_at = models.DateTimeField(blank=True, null=True); score = models.FloatField(blank=True, null=True); teacher_feedback = models.TextField(blank=True, null=True); audio_file = models.FileField(upload_to='speaking_answers/', blank=True, null=True)
    def __str__(self): return f"{self.student.email} - {self.question.test.title} - Question {self.question.order}"

class Favorite(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='favorites')
    vocabulary = models.ForeignKey(Vocabulary, on_delete=models.CASCADE, null=True, blank=True); sentence = models.ForeignKey(Sentence, on_delete=models.CASCADE, null=True, blank=True); idiom = models.ForeignKey(Idiom, on_delete=models.CASCADE, null=True, blank=True); created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return f"{self.student} - Favorite"

class LearnedItem(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='learned_items')
    vocabulary = models.ForeignKey(Vocabulary, on_delete=models.CASCADE, null=True, blank=True); sentence = models.ForeignKey(Sentence, on_delete=models.CASCADE, null=True, blank=True); idiom = models.ForeignKey(Idiom, on_delete=models.CASCADE, null=True, blank=True); learned_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return f"{self.student} - Learned Item"

class StudentSentence(models.Model):
    """A sentence a student built themselves with the sentence composer.

    The student starts from a SentencePattern or from one of the saved
    example sentences and replaces one or more of its words — with
    pattern options or with vocabulary they have learned — to make a
    sentence of their own. ``fillers`` holds the chosen word for each
    slot, in order; ``filler_text`` keeps them joined for display.
    When the composition started from an example sentence,
    ``source_sentence`` points at it.

    Free-built sentences (composed word by word inside a situation)
    instead fill ``original_text`` with the student's attempt and
    ``corrected_text``/``correction_notes`` with the corrected
    sentence the checker showed; ``composed_text`` then holds the
    corrected sentence and ``category`` the situation it was built in.
    """
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='student_sentences')
    pattern = models.ForeignKey('teacher.SentencePattern', on_delete=models.SET_NULL, null=True, blank=True, related_name='student_sentences')
    source_sentence = models.ForeignKey('teacher.Sentence', on_delete=models.SET_NULL, null=True, blank=True, related_name='student_versions')
    category = models.ForeignKey('teacher.SentenceCategory', on_delete=models.SET_NULL, null=True, blank=True, related_name='student_sentences')
    frame_text = models.CharField(max_length=255)
    filler_text = models.CharField(max_length=100)
    fillers = models.JSONField(default=list, blank=True)
    composed_text = models.CharField(max_length=500)
    composed_pinyin = models.CharField(max_length=500, blank=True)
    # Free-build flow (Dec 18, 2026): the student's own attempt and
    # the corrected sentence the system showed for it, so My
    # Sentences teaches from the difference. Blank for composer saves.
    original_text = models.CharField(max_length=500, blank=True, default='')
    corrected_text = models.CharField(max_length=500, blank=True, default='')
    correction_notes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self): return f"{self.student} - {self.composed_text}"


class TreasureHuntProgress(models.Model):
    """Treasure Hunt Adventure progress, one row per student and level.

    Solo hunts (``mode='solo'``) belong to one student. Team hunts
    (``mode='team'``) are a single shared row for a Study Buddy pair:
    ``student`` holds the pair's first member (the row's anchor) and
    ``team_pair`` points at the BuddyPair, so both buddies play — and
    score — in the same hunt.
    """
    LEVEL_CHOICES = [('level1', 'Level I'), ('level2', 'Level II'), ('level3', 'Level III')]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='treasure_hunts')
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    mode = models.CharField(max_length=10, default='solo')
    team_pair = models.ForeignKey(
        'BuddyPair', on_delete=models.CASCADE, null=True, blank=True,
        related_name='team_hunts',
        help_text='Set on team hunts: the Study Buddy pair sharing this run.')
    completed_stops = models.JSONField(default=list, blank=True)
    treasures = models.JSONField(default=list, blank=True)
    # stop slug -> challenge types whose points have already been paid,
    # so replaying a stop's questions cannot farm points.
    solved_challenges = models.JSONField(default=dict, blank=True)
    # challenge type -> identifiers of the items served in the current
    # hunt, and in the previous hunt (last_served_items). On restart the
    # current set becomes the last set, and challenge generation prefers
    # pool items outside it, so a restarted hunt deals fresh questions.
    served_items = models.JSONField(default=dict, blank=True)
    last_served_items = models.JSONField(default=dict, blank=True)
    # stop slug -> slug of the stop whose treasure this stop awards in the
    # current hunt. Shuffled for each new hunt (the golden key always
    # stays at the Temple of Heaven, the final stop).
    treasure_assignment = models.JSONField(default=dict, blank=True)
    total_score = models.PositiveIntegerField(default=0)
    chest_unlocked = models.BooleanField(default=False)
    chest_unlocked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'level'], condition=models.Q(mode='solo'),
                name='unique_solo_treasure_hunt_level'),
            models.UniqueConstraint(
                fields=['team_pair', 'level'], condition=models.Q(mode='team'),
                name='unique_team_treasure_hunt_level'),
        ]
        ordering = ['level']

    def __str__(self):
        return f'{self.student} - Treasure Hunt {self.get_level_display()} ({self.total_score} pts)'


# ---------------------------------------------------------------------------
# Study Buddy — opt-in buddy matching, invitations, practice messages,
# safety tools, and the weekly point aggregates that feed the buddy
# dashboard goal and the Team Treasure Hunt rankings.
# ---------------------------------------------------------------------------

class StudyBuddyProfile(models.Model):
    """A student's Study Buddy settings. Only opted-in students are
    discoverable as potential buddies."""
    student = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='study_buddy_profile')
    opted_in = models.BooleanField(default=False)
    # Age privacy (Cece, 2026-12-31): a student's age is NEVER shown
    # to other students. It is only used internally as a pairing
    # indicator, and only while this is on — a student (seniors in
    # particular) can turn it off and their age is then not used for
    # matching at all, in either direction.
    use_age_for_matching = models.BooleanField(default=True)
    nickname = models.CharField(max_length=30, blank=True, default='')
    nickname_only = models.BooleanField(default=False)
    IMAGE_TYPE_CHOICES = [
        ('upload', 'Uploaded picture'),
        ('avatar', 'Avatar'),
        ('animal', 'Animal'),
    ]
    image_type = models.CharField(max_length=10, choices=IMAGE_TYPE_CHOICES, default='animal')
    image_key = models.CharField(max_length=30, blank=True, default='panda')
    image_upload = models.ImageField(upload_to='study_buddy/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.student} - Study Buddy ({"in" if self.opted_in else "out"})'

    def public_name(self, fallback_name):
        """The name other students see for this student: the nickname
        when nickname-only display is on and a nickname is set,
        otherwise the student's normal display name."""
        nickname = (self.nickname or '').strip()
        if self.nickname_only and nickname:
            return nickname
        return fallback_name


class BuddyPair(models.Model):
    """An active primary study-buddy relationship between two students.

    ``user_a`` is always the member with the smaller user id so a pair
    has one canonical row. A student appears in at most one pair — the
    views enforce that when invitations are accepted. The pair's
    ``level`` is the learning level the two students shared when they
    paired up; it is the level their Team Treasure Hunt is played at.
    """
    LEVEL_CHOICES = [('level1', 'Level I'), ('level2', 'Level II'), ('level3', 'Level III')]
    user_a = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_pair_as_a')
    user_b = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_pair_as_b')
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user_a', 'user_b'], name='unique_buddy_pair'),
            models.CheckConstraint(condition=~models.Q(user_a=models.F('user_b')), name='buddy_pair_not_self'),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user_a} & {self.user_b} ({self.get_level_display()})'

    def other(self, user):
        return self.user_b if user == self.user_a else self.user_a

    def includes(self, user):
        return user in (self.user_a, self.user_b)


class BuddyInvitation(models.Model):
    STATUS_CHOICES = [('pending', 'Pending'), ('accepted', 'Accepted'),
                      ('declined', 'Declined'), ('cancelled', 'Cancelled')]
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_invitations_sent')
    receiver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_invitations_received')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.sender} -> {self.receiver} ({self.status})'


class BuddyMessage(models.Model):
    """A plain-text practice message between the two members of a pair."""
    pair = models.ForeignKey(BuddyPair, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_messages_sent')
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'{self.sender} to buddy at {self.created_at:%Y-%m-%d %H:%M}'


class BuddyBlock(models.Model):
    """One student blocking another: ends any pair/invitations between
    them and prevents future invitations in either direction."""
    blocker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_blocks_made')
    blocked = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_blocks_received')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['blocker', 'blocked'], name='unique_buddy_block')]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.blocker} blocked {self.blocked}'


class BuddyReport(models.Model):
    """A moderation report about another student, reviewed in admin."""
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_reports_made')
    reported = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_reports_received')
    reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.reporter} reported {self.reported}'


class WeeklyStudentPoints(models.Model):
    """Treasure Hunt points a student personally earned in solo hunts in
    one ISO week — feeds the buddy dashboard's shared weekly goal."""
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='weekly_hunt_points')
    iso_year = models.PositiveIntegerField()
    iso_week = models.PositiveIntegerField()
    points = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['student', 'iso_year', 'iso_week'], name='unique_weekly_student_points')]
        ordering = ['-iso_year', '-iso_week']

    def __str__(self):
        return f'{self.student} - {self.iso_year}-W{self.iso_week}: {self.points} pts'


class WeeklyTeamPoints(models.Model):
    """Treasure Hunt points a buddy pair earned together in team hunts
    in one ISO week — feeds the weekly team rankings and the shared
    weekly goal."""
    pair = models.ForeignKey(BuddyPair, on_delete=models.CASCADE, related_name='weekly_points')
    iso_year = models.PositiveIntegerField()
    iso_week = models.PositiveIntegerField()
    points = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['pair', 'iso_year', 'iso_week'], name='unique_weekly_team_points')]
        ordering = ['-iso_year', '-iso_week', '-points']

    def __str__(self):
        return f'{self.pair} - {self.iso_year}-W{self.iso_week}: {self.points} pts'


class BuddyHighFive(models.Model):
    """A congratulatory high-five from one study buddy to the other.

    A move-up event on the total-progress leaderboard (see
    PairRankState) makes one high-five available to each member;
    sending consumes that member's availability until the pair moves
    up again. The receiver is always the sender's buddy — the pair's
    other member.
    """
    pair = models.ForeignKey(BuddyPair, on_delete=models.CASCADE, related_name='high_fives')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_high_fives_sent')
    receiver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buddy_high_fives_received')
    date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.sender} high-fived {self.receiver} on {self.date}'


class PairRankState(models.Model):
    """A buddy pair's last seen total-progress leaderboard rank.

    Refreshed every time the leaderboard is computed (see
    study_buddy.total_progress_leaderboard). When a pair's current
    rank is better than ``last_rank``, that move-up event makes one
    high-five available to EACH member (the ``high_five_available_*``
    flags); sending a high-five consumes that member's flag until
    the next move-up. The first time a pair is seen, the baseline is
    recorded without triggering an event.
    """
    pair = models.OneToOneField(BuddyPair, on_delete=models.CASCADE, related_name='rank_state')
    last_rank = models.PositiveIntegerField(null=True, blank=True)
    last_event_rank = models.PositiveIntegerField(null=True, blank=True)
    high_five_available_a = models.BooleanField(default=False)
    high_five_available_b = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.pair} - last rank {self.last_rank}'

    def available_for(self, user):
        if user.pk == self.pair.user_a_id:
            return self.high_five_available_a
        return self.high_five_available_b

    def consume_for(self, user):
        if user.pk == self.pair.user_a_id:
            self.high_five_available_a = False
            self.save(update_fields=['high_five_available_a', 'updated_at'])
        else:
            self.high_five_available_b = False
            self.save(update_fields=['high_five_available_b', 'updated_at'])


class PersonalFlashcard(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='personal_flashcards')
    source_vocabulary = models.ForeignKey(Vocabulary, on_delete=models.SET_NULL, null=True, blank=True, related_name='personal_flashcards'); source_sentence = models.ForeignKey(Sentence, on_delete=models.SET_NULL, null=True, blank=True, related_name='personal_flashcards'); source_idiom = models.ForeignKey(Idiom, on_delete=models.SET_NULL, null=True, blank=True, related_name='personal_flashcards')
    front = models.CharField(max_length=300); pinyin = models.CharField(max_length=300, blank=True); meaning = models.CharField(max_length=500); example = models.TextField(blank=True); notes = models.TextField(blank=True); created_at = models.DateTimeField(auto_now_add=True); updated_at = models.DateTimeField(auto_now=True)
    class Meta: ordering = ['-created_at']
    def __str__(self): return f"{self.student} - {self.front}"


class AITeacherClass(models.Model):
    """A generated Panda AI Teacher video class, cached and shared.

    One row per (level, content type, topic, date, visibility signature)
    combination. The video is generated once in the background; every
    student whose visible items for that combination are the same reuses
    the cached MP4. ``snapshot`` freezes everything the page needs — the
    taught items, the narration script and the quiz — so later edits to
    the source materials never change a class students already watched.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('generating', 'Generating'),
        ('ready', 'Ready'),
        ('error', 'Error'),
    ]
    TYPE_CHOICES = [
        ('words', 'Words'),
        ('sentences', 'Sentences'),
        ('expressions', 'Expressions'),
    ]
    cache_key = models.CharField(max_length=64, unique=True)
    class_date = models.DateField()
    level = models.CharField(max_length=20)
    content_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    category_id = models.IntegerField(null=True, blank=True)
    category_name = models.CharField(max_length=100, blank=True, default='')
    subcategory = models.CharField(max_length=100, blank=True, default='')
    topic_label = models.CharField(max_length=220, blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    # Generation attempts for this record. Auto-retry is capped (see
    # ai_teacher_views.MAX_ATTEMPTS); a manual "Try again" resets it.
    # Also fences background threads: a thread may only write its
    # result while the record still carries its attempt number.
    attempts = models.PositiveSmallIntegerField(default=0)
    video_path = models.CharField(max_length=300, blank=True, default='')
    duration_seconds = models.FloatField(null=True, blank=True)
    snapshot = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default='')
    # Environment preflight from the latest generation attempt
    # (ffmpeg / CJK font / media dir / TTS backend checks). Staff-only
    # diagnostics: shown to staff on the page, never to students.
    preflight_info = models.TextField(blank=True, default='')
    # When the one-per-record failure diagnostics email (full error +
    # preflight to the support inbox) was sent. Set exactly once: the
    # send is claimed by atomically flipping this from NULL, so page
    # loads, status polls and manual retries can never re-send it.
    failure_report_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-class_date', '-created_at']

    def __str__(self):
        return f'AI Teacher {self.class_date} {self.level}/{self.content_type}/{self.topic_label} [{self.status}]'


class AITeacherCompletion(models.Model):
    """A student finished a Panda Teacher video class.

    Recorded by the class page (POST to the completion endpoint when
    the video ends or the end-of-class quiz is fully answered). One row
    per student and class — feeds the Weekly Adventure mission.
    """
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ai_teacher_completions')
    class_record = models.ForeignKey(AITeacherClass, on_delete=models.CASCADE, related_name='completions')
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'class_record'], name='unique_student_ai_teacher_completion')]
        ordering = ['-completed_at']

    def __str__(self):
        return f'{self.student} - completed {self.class_record}'


class AITeacherLearnedItem(models.Model):
    """One learning-material item a student marked as learned via the
    Panda Teacher "I've got this" button (Cece, 2026-12-04).

    Item selection for every future class excludes these, so a student
    is never re-taught content they said they know. ``item_type``
    matches AITeacherClass.content_type ('words' / 'sentences' /
    'expressions') and ``item_id`` is the pk in the matching teacher
    model (Vocabulary / Sentence / Idiom).
    """
    ITEM_TYPE_CHOICES = [
        ('words', 'Word'),
        ('sentences', 'Sentence'),
        ('expressions', 'Expression'),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ai_teacher_learned_items')
    item_type = models.CharField(max_length=20, choices=ITEM_TYPE_CHOICES)
    item_id = models.PositiveIntegerField()
    learned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'item_type', 'item_id'], name='unique_student_ai_teacher_learned_item')]
        indexes = [models.Index(fields=['student', 'item_type'])]
        ordering = ['-learned_at']

    def __str__(self):
        return f'{self.student} - learned {self.item_type} #{self.item_id}'


class FamousSpotQuizCompletion(models.Model):
    """A student finished the quiz at one Famous Spots & Food map stop.

    The stop quizzes are answered in the browser; the page reports back
    here once every question in a stop's quiz has been answered. One
    row per student and stop — feeds the Weekly Adventure mission.
    """
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='famous_spot_quiz_completions')
    spot_slug = models.SlugField(max_length=100)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'spot_slug'], name='unique_student_famous_spot_completion')]
        ordering = ['-completed_at']

    def __str__(self):
        return f'{self.student} - Famous Spot quiz {self.spot_slug}'


class VirtualMeeting(models.Model):
    """A Panda Teacher virtual meeting, scheduled by a manager
    (Cece, 2026-12-04).

    All students and teachers are notified when one is scheduled and
    choose whether to opt in. The room is a Jitsi Meet embed under an
    unguessable room name; Panda Teacher hosts from the meeting page
    (greeting + topic + a countdown that ends the session when the
    scheduled minutes run out). ``starts_at`` is stored as an aware
    datetime; ``timezone_name`` is the zone the manager scheduled in,
    which is the zone announced in notifications.
    """
    JOIN_EARLY_MINUTES = 5

    topic = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField(default=15)
    timezone_name = models.CharField(max_length=64, default='America/Chicago')
    room_name = models.CharField(max_length=80, unique=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='meetings_created')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['starts_at']

    def __str__(self):
        return f'{self.topic} @ {self.starts_at:%Y-%m-%d %H:%M}'

    @property
    def ends_at(self):
        from datetime import timedelta
        return self.starts_at + timedelta(minutes=self.duration_minutes)

    @property
    def join_opens_at(self):
        from datetime import timedelta
        return self.starts_at - timedelta(minutes=self.JOIN_EARLY_MINUTES)

    def state(self, now):
        """'upcoming' (room not open yet), 'open' (join window through
        the scheduled end) or 'ended'."""
        if now >= self.ends_at:
            return 'ended'
        if now >= self.join_opens_at:
            return 'open'
        return 'upcoming'

    def is_open(self, now):
        return self.state(now) == 'open'

    def has_ended(self, now):
        return self.state(now) == 'ended'

    def seconds_until_start(self, now):
        return max(0, int((self.starts_at - now).total_seconds()))

    def seconds_remaining(self, now):
        return max(0, int((self.ends_at - now).total_seconds()))


class MeetingOptIn(models.Model):
    """One user's RSVP to a VirtualMeeting. Opting out deletes the row."""
    meeting = models.ForeignKey(VirtualMeeting, on_delete=models.CASCADE, related_name='opt_ins')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='meeting_opt_ins')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['meeting', 'user'], name='unique_meeting_opt_in')]
        ordering = ['created_at']

    def __str__(self):
        return f'{self.user} opted into {self.meeting}'


class TeacherMeetingProfile(models.Model):
    """A teacher's meeting identity: nickname + picture, mirroring the
    student Study Buddy identity system (own photo upload, character
    avatar, or animal medallion; panda by default). This is what the
    teacher appears as in virtual meetings."""
    IMAGE_TYPE_CHOICES = [
        ('upload', 'Uploaded picture'),
        ('avatar', 'Avatar'),
        ('animal', 'Animal'),
    ]
    teacher = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='meeting_profile')
    nickname = models.CharField(max_length=30, blank=True, default='')
    image_type = models.CharField(max_length=10, choices=IMAGE_TYPE_CHOICES, default='animal')
    image_key = models.CharField(max_length=30, blank=True, default='panda')
    image_upload = models.ImageField(upload_to='meeting_teachers/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.teacher} - meeting identity'


class WordChainRecord(models.Model):
    """Word Chain 接龍遊戲 per-student record: the student's longest
    chain ever built against the panda, plus how many chains they have
    started and won. One row per student; the game itself is stateless
    (the chain travels with the client and is re-validated server-side
    on every play), so this row only keeps the durable best."""
    student = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='word_chain_record')
    best_chain_length = models.PositiveIntegerField(default=0)
    games_played = models.PositiveIntegerField(default=0)
    games_won = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.student} - Word Chain best {self.best_chain_length}'


class ListeningDialogue(models.Model):
    """One Listening Practice 聽力練習 dialogue: an audio conversation
    plus comprehension questions, organised by category and level.

    Seed content lives in student/listening_data.py and is synced into
    these rows by `ensure_listening_dialogues()` (lazily, on first use)
    or the `seed_listening_practice` management command. Teachers can
    also add dialogues by hand here in the admin: `script` is a JSON
    list of {"speaker": "a"|"b", "text": "…", "pinyin": "…"} lines and
    `speakers` a JSON object {"a": {"label": "…"}, "b": {"label": "…"}}.
    Audio files live in student/static/student/listening/<slug>.mp3 and
    are produced by the `generate_listening_audio` command; an uploaded
    `audio` file, when present, takes precedence over the static file.
    """
    LEVEL_CHOICES = [(1, 'Level 1'), (2, 'Level 2'), (3, 'Level 3')]
    CATEGORY_CHOICES = [
        ('daily-conversation', 'Daily Conversation 日常對話'),
        ('shopping-money', 'Shopping & Money 購物與金錢'),
        ('restaurant', 'At the Restaurant 在餐廳'),
        ('travel-directions', 'Travel & Directions 旅行與問路'),
        ('health', 'Health 健康'),
        ('making-plans', 'Making Plans 約時間'),
    ]
    slug = models.SlugField(max_length=80, unique=True)
    title_en = models.CharField(max_length=200)
    title_zh = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default='daily-conversation')
    level = models.PositiveSmallIntegerField(choices=LEVEL_CHOICES, default=1)
    setting = models.CharField(max_length=300, blank=True,
                                 help_text='One-line English description of the situation.')
    speakers = models.JSONField(default=dict, blank=True)
    script = models.JSONField(default=list, blank=True,
                              help_text='Ordered lines: [{"speaker": "a", "text": "…", "pinyin": "…"}].')
    audio = models.FileField(upload_to='listening_practice/', blank=True, null=True)
    duration_seconds = models.FloatField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['level', 'sort_order', 'title_en']

    def __str__(self):
        return f'Level {self.level} - {self.title_en}'

    @property
    def static_audio_path(self):
        return f'student/listening/{self.slug}.mp3'

    @property
    def audio_url(self):
        """Uploaded audio wins; otherwise the generated static file."""
        if self.audio:
            return self.audio.url
        from django.templatetags.static import static
        # Version query busts browser caches (static files are served with a
        # multi-hour max-age, so a re-voiced file under the same name would
        # otherwise keep playing the old copy). Bump on every re-voice.
        return static(self.static_audio_path) + '?v=20261221'

    @property
    def duration_label(self):
        if self.duration_seconds:
            seconds = int(round(self.duration_seconds))
            if seconds >= 60:
                return f'{seconds // 60}:{seconds % 60:02d}'
            return f'{seconds}s'
        return {1: '≈30s', 2: '≈40s', 3: '≈1:00'}.get(self.level, '')


class ListeningQuestion(models.Model):
    """One comprehension question for a ListeningDialogue."""
    dialogue = models.ForeignKey(ListeningDialogue, on_delete=models.CASCADE, related_name='questions')
    question_text = models.CharField(max_length=300)
    options = models.JSONField(default=list, help_text='List of 3-4 answer options (strings).')
    correct_index = models.PositiveSmallIntegerField(default=0,
                                                     help_text='Index (0-based) of the correct option.')
    explanation = models.CharField(max_length=300, blank=True,
                                   help_text='Optional one-line explanation shown after answering.')
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f'{self.dialogue} - Q{self.order + 1}: {self.question_text[:40]}'


class ListeningAttempt(models.Model):
    """A student's scored attempt at one listening dialogue."""
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='listening_attempts')
    dialogue = models.ForeignKey(ListeningDialogue, on_delete=models.CASCADE, related_name='attempts')
    correct_count = models.PositiveSmallIntegerField(default=0)
    total_questions = models.PositiveSmallIntegerField(default=0)
    answers = models.JSONField(default=dict, blank=True,
                               help_text='{"<question_id>": <chosen option index>}')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.student} - {self.dialogue} ({self.correct_count}/{self.total_questions})'

    @property
    def score_percent(self):
        if not self.total_questions:
            return 0
        return round(100 * self.correct_count / self.total_questions)
