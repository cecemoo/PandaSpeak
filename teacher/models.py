from django.db import models
from account.models import CustomUser
from course.models import StudentGroup


LEVEL_CHOICES = [
    ('unclassified', 'Unclassified'),
    ('level1', 'Level I - Beginner'),
    ('level2', 'Level II - Intermediate'),
    ('level3', 'Level III - Advanced'),
    ('all', 'All Levels'),

]



class VocabularyCategory(models.Model):
    category_name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    def __str__(self):
        return self.category_name



class Vocabulary(models.Model):
    word = models.CharField(max_length=100)
    pinyin = models.CharField(max_length=100, blank=True)
    english_translation = models.CharField(max_length=255, blank=True)
    meaning = models.TextField()
    example_sentence = models.CharField(max_length=500, blank=True)
    example_pinyin = models.CharField(max_length=500, blank=True)
    example_translation = models.CharField(max_length=500, blank=True)
    audio_file = models.FileField(upload_to='vocabulary_audio/', blank=True, null=True)
    category = models.ForeignKey(VocabularyCategory, on_delete=models.CASCADE, related_name='vocabularies', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    subcategory = models.CharField(max_length=100, blank=True, default='')

    VISIBILITY_CHOICES = [
    ('all', 'All Students'),
    ('groups', 'Selected Groups'),
    ]
    visibility = models.CharField(
        max_length=20,
        choices=VISIBILITY_CHOICES,
        default='all',
    )
    allowed_groups = models.ManyToManyField(
        StudentGroup,
        blank=True,
        related_name='vocabulary_materials',
    )



    level =models.CharField(
        max_length=20,
        choices = LEVEL_CHOICES,
        default = 'unclassified'
        )
    
    def __str__(self):
        return self.word
    



class Pronunciation(models.Model):
    symbol = models.CharField(max_length=5, blank=True)
    pinyin = models.CharField(max_length=10, blank=True)
    chinese_example = models.CharField(max_length=50, blank=True)
    pinyin_example = models.CharField(max_length=50, blank=True)
    english_example = models.CharField(max_length=50, blank=True)
    audio_file = models.FileField(upload_to='pronunciations/')
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    level =models.CharField(
        max_length=20,
        choices = LEVEL_CHOICES,
        default = 'unclassified'
        )

    def __str__(self):
        return self.symbol


class SentenceCategory(models.Model):
    category_name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    def __str__(self):
        return self.category_name
       

class Sentence(models.Model):
    text = models.TextField()
    pinyin = models.CharField(max_length=255, blank=True)
    translation = models.TextField(blank=True)
    audio_file = models.FileField(upload_to='sentences/', blank=True, null=True)
    category = models.ForeignKey(SentenceCategory, on_delete=models.CASCADE, related_name='sentences', blank=True, null=True)
    subcategory = models.CharField(max_length=100, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    level =models.CharField(
        max_length=20,
        choices = LEVEL_CHOICES,
        default = 'unclassified'
        )
    VISIBILITY_CHOICES = [
    ('all', 'All Students'),
    ('groups', 'Selected Groups'),
    ]
    visibility = models.CharField(
        max_length=20,
        choices=VISIBILITY_CHOICES,
        default='all',
    )
    allowed_groups = models.ManyToManyField(
        StudentGroup,
        blank=True,
        related_name='sentence_materials',
    )



    def __str__(self):
        return self.text[:50]  
    


class SentencePattern(models.Model):
    """A sentence frame with one or more fill-in slots, marked "…".

    Students learn by pattern: they see the frame (e.g. "我喜歡…"),
    practise swapping each slot with substitution options (e.g. the
    time words 今天/昨天/明天/最近 for "…我很忙", or both the time
    word and the object in "…我喜歡…"), and finally build their own
    sentences by filling the slots with vocabulary they have learned.
    Patterns are seeded, derived from real saved sentences, or
    created by a teacher in the admin.
    """
    SOURCE_CHOICES = [
        ('seed', 'Seed'),
        ('derived', 'Derived from sentences'),
        ('manual', 'Created by teacher'),
    ]
    frame = models.CharField(
        max_length=255,
        help_text='Sentence frame with "…" marking the fill-in slot, e.g. 我喜歡…')
    pinyin = models.CharField(
        max_length=255, blank=True,
        help_text='Pinyin of the frame, keeping "…" where the slot is.')
    meaning = models.CharField(
        max_length=255, blank=True,
        help_text='English meaning of the frame, e.g. "I like …".')
    level = models.CharField(
        max_length=20,
        choices=LEVEL_CHOICES,
        default='unclassified')
    category = models.ForeignKey(
        SentenceCategory, on_delete=models.SET_NULL,
        related_name='patterns', blank=True, null=True,
        help_text='Everyday situation this pattern belongs to.')
    examples = models.ManyToManyField(
        Sentence, blank=True, related_name='patterns',
        help_text='Saved sentences that demonstrate this pattern.')
    source = models.CharField(
        max_length=20, choices=SOURCE_CHOICES, default='manual')
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    class Meta:
        ordering = ['frame']
        constraints = [
            models.UniqueConstraint(
                fields=['frame', 'level'],
                name='unique_sentence_pattern_frame_level'),
        ]

    def __str__(self):
        return self.frame

    @property
    def slot_before(self):
        return self.frame.split('…')[0]

    @property
    def slot_after(self):
        parts = self.frame.split('…')
        return parts[1] if len(parts) > 1 else ''

    @property
    def frame_parts(self):
        """The fixed text pieces around the slots, in order."""
        return self.frame.split('…')

    @property
    def slot_count(self):
        return self.frame.count('…')


class PatternOption(models.Model):
    """One word or phrase that can fill one of a pattern's slots.

    Options power the substitution drill: tapping an option rebuilds
    the sentence. ``segment`` says which slot (0-based, left to right)
    the option belongs to, so a frame like "…我喜歡…" can offer time
    words for its first slot and foods for its second. When the option
    is the differing part of a real saved sentence, ``source_sentence``
    points at it so the drill can reuse that sentence's exact pinyin
    and recorded audio.
    """
    pattern = models.ForeignKey(
        SentencePattern, on_delete=models.CASCADE, related_name='options')
    segment = models.PositiveIntegerField(
        default=0,
        help_text='Which slot of the frame this option fills (0 = first "…").')
    text = models.CharField(max_length=100)
    pinyin = models.CharField(max_length=100, blank=True)
    translation = models.CharField(max_length=255, blank=True)
    order = models.PositiveIntegerField(default=0)
    source_sentence = models.ForeignKey(
        Sentence, on_delete=models.SET_NULL,
        related_name='pattern_options', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    class Meta:
        ordering = ['segment', 'order', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['pattern', 'segment', 'text'],
                name='unique_pattern_option_segment_text'),
        ]

    def __str__(self):
        return f'{self.pattern.frame} + {self.text}'


class IdiomCategory(models.Model):
    category_name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    def __str__(self):
        return self.category_name



class Idiom(models.Model):
    EXPRESSION_TYPES = [
        ("idiom", "Idiom"),
        ("proverb", "Proverb"),
        ("saying", "Saying"),
        ("phrase", "Phrase"),
        ("slang", "Slang"),
        ("quotation", "Quotation"),
    ]
    expression_type = models.CharField(max_length=30, choices=EXPRESSION_TYPES, default="idiom", verbose_name="Expression Type")
    subcategory = models.CharField(max_length=100, blank=True, default="", db_index=True)
    idiom = models.CharField(max_length=100)
    pinyin = models.CharField(max_length=100, blank=True)
    english_translation = models.CharField(max_length=255, blank=True)
    meaning = models.TextField()
    example_sentence = models.CharField(max_length=500, blank=True)
    example_pinyin = models.CharField(max_length=500, blank=True)
    example_translation = models.CharField(max_length=500, blank=True)
    audio_scenario_file = models.FileField(upload_to='idiom_scenarios/', blank=True, null=True)
    category = models.ForeignKey(IdiomCategory, on_delete=models.CASCADE, related_name='idioms', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    level =models.CharField(
        max_length=20,
        choices = LEVEL_CHOICES,
        default = 'unclassified'
        )
        
    VISIBILITY_CHOICES = [
    ('all', 'All Students'),
    ('groups', 'Selected Groups'),
    ]
    visibility = models.CharField(
        max_length=20,
        choices=VISIBILITY_CHOICES,
        default='all',
    )
    allowed_groups = models.ManyToManyField(
        StudentGroup,
        blank=True,
        related_name='idiom_materials',
    )



    def __str__(self):
        return self.idiom


class Tone(models.Model):

    TONE_CHOICES = [
        ('First Tone', 'First Tone'),
        ('Second Tone', 'Second Tone'),
        ('Third Tone', 'Third Tone'),
        ('Fourth Tone', 'Fourth Tone'),
    ]
    SYMBOL_CHOICES = [
        ('ˉ', '-'),
        ('ˊ', 'ˊ'),
        ('ˇ', 'ˇ'),
        ('ˋ', 'ˋ'),
    ]
    DESCRIPTION_CHOICES = [
        ('High Level', 'High Level'),
        ('Rising', 'Rising'),
        ('Falling-Rising', 'Falling-Rising'),
        ('Falling', 'Falling'),
    ]
    base_pinyin = models.CharField(max_length=20, blank=True)
    tone_name = models.CharField(max_length=50, choices=TONE_CHOICES)
    symbol = models.CharField(max_length=5, choices=SYMBOL_CHOICES)
    example = models.CharField(max_length=50)
    description = models.CharField(max_length=100, choices=DESCRIPTION_CHOICES)
    audio_file = models.FileField(upload_to='tones/')




class LearningSurvey(models.Model):
    teacher = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='created_surveys')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=False)
    # System-managed renewal survey (subscription.renewal_survey): sent
    # automatically to students 7 days before their subscription period
    # ends; answers go to the PandaSpeak managers, not a teacher.
    is_system_renewal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    availability_days = models.PositiveIntegerField(default=7, help_text="Number of days students can access this survey after it becomes available")
    published_at = models.DateTimeField(blank=True, null=True)
    student_group = models.ForeignKey(
        StudentGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='surveys'
    )

    def __str__(self):
        return self.title


class SurveyQuestion(models.Model):
   QUESTION_TYPES = [
    ("rating", "Rating 1-5"),
    ("multiple_choice", "Multiple Choice"),
    ("text", "Written Response"),
   ]
   survey = models.ForeignKey(LearningSurvey, on_delete=models.CASCADE, related_name='questions')
   question_text = models.CharField(max_length=500)
   question_type = models.CharField(max_length=50, choices=QUESTION_TYPES, default="rating")
   option_a = models.CharField(max_length=200, blank=True, null=True)
   option_b = models.CharField(max_length=200, blank=True, null=True)
   option_c = models.CharField(max_length=200, blank=True, null=True)
   option_d = models.CharField(max_length=200, blank=True, null=True)
   order = models.PositiveIntegerField(default=1)

   def __str__(self):
         return self.question_text


class SurveyResponse(models.Model):
    survey = models.ForeignKey(LearningSurvey, on_delete=models.CASCADE, related_name="responses")
    student = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name="survey_responses")
    submitted_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ("survey", "student")  

    def __str__(self):
        return f"{self.student} - {self.survey}"



class SurveyAnswer(models.Model):
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE)
    answer = models.TextField(blank=True, null=True)
    class Meta:
        unique_together = ("response", "question")

    def __str__(self):
        return f"{self.response.student} - {self.question.question_text}"


# Bingo models live in a separate module to keep this file manageable.
from .bingo_models import BingoGame, BingoCard


class LearningSubcategory(models.Model):
    material_type = models.CharField(max_length=20, choices=[('vocabulary','Vocabulary'),('sentence','Sentences'),('expression','Chinese Expressions')])
    category_id_value = models.PositiveIntegerField()
    name = models.CharField(max_length=100)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['material_type','category_id_value','name'],name='unique_learning_subcategory')]
    def __str__(self):
        return self.name
