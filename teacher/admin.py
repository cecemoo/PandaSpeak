from django.contrib import admin
from .models import Vocabulary, Pronunciation, Sentence, Idiom, VocabularyCategory, SentenceCategory, IdiomCategory, Tone, LearningSurvey, SurveyQuestion, SurveyResponse, SurveyAnswer
from .models import SentencePattern, PatternOption

# Register your models here.

admin.site.register(Vocabulary)
admin.site.register(Pronunciation)
admin.site.register(Sentence)


class PatternOptionInline(admin.TabularInline):
    model = PatternOption
    extra = 1


@admin.register(SentencePattern)
class SentencePatternAdmin(admin.ModelAdmin):
    list_display = ('frame', 'level', 'category', 'source')
    list_filter = ('level', 'source', 'category')
    search_fields = ('frame', 'meaning')
    filter_horizontal = ('examples',)
    inlines = [PatternOptionInline]
admin.site.register(Idiom)
admin.site.register(VocabularyCategory)
admin.site.register(SentenceCategory)
admin.site.register(IdiomCategory)
admin.site.register(LearningSurvey)
admin.site.register(SurveyQuestion)
admin.site.register(SurveyResponse)
admin.site.register(SurveyAnswer)


class ToneAdmin(admin.ModelAdmin):
    list_display = ('tone_name', 'example')
    search_fields = ('tone_name', 'example')

admin.site.register(Tone, ToneAdmin)