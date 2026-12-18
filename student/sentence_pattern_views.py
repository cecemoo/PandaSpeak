"""Sentence-pattern learning: patterns, situations, builder.

Redesign of the Sentence section (Cece, Dec 18, 2026): students learn
by sentence patterns (我喜歡…), browse by everyday situation (the
existing SentenceCategory list), practise with the substitution
method (今天我很忙 → 今天/昨天/明天/最近), and build their own
sentences from vocabulary they have learned.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from subscription.decorators import subscription_required
from teacher.models import SentenceCategory, SentencePattern
from teacher.sentence_patterns import (
    EXAMPLE_LEVELS, compose, compose_pinyin, ensure_sentence_patterns,
    pattern_payload,
)

from .bopomofo import pinyin_to_zhuyin
from .models import LearnedItem, StudentSentence


def level_filtered(request, queryset):
    """Same cumulative level filtering as the sentence category page."""
    selected_level = request.GET.get('level') or request.user.learning_level
    if selected_level == 'level1':
        queryset = queryset.filter(level='level1')
    elif selected_level == 'level2':
        queryset = queryset.filter(level__in=['level1', 'level2'])
    elif selected_level == 'level3':
        queryset = queryset.filter(level__in=['level1', 'level2', 'level3'])
    return queryset, selected_level


def learned_vocabulary(request):
    """The student's learned vocabulary, as builder chips."""
    items = (LearnedItem.objects
             .filter(student=request.user, vocabulary__isnull=False)
             .select_related('vocabulary')
             .order_by('vocabulary__word'))
    chips = []
    seen = set()
    for item in items:
        vocab = item.vocabulary
        if vocab.id in seen:
            continue
        seen.add(vocab.id)
        chips.append({
            'id': vocab.id,
            'word': vocab.word,
            'pinyin': vocab.pinyin,
            'zhuyin': pinyin_to_zhuyin(vocab.pinyin),
            'translation': vocab.english_translation,
        })
    return chips


@login_required(login_url='my_login')
@subscription_required
def sentence_patterns_home(request):
    ensure_sentence_patterns()
    patterns, selected_level = level_filtered(
        request,
        SentencePattern.objects.prefetch_related(
            'options', 'options__source_sentence', 'examples'))
    situations = (SentenceCategory.objects
                  .annotate(sentence_count=Count('sentences'))
                  .order_by('category_name'))
    request.session['last_learning'] = {
        'title': 'Sentences: Patterns',
        'url': reverse('sentence_patterns'),
    }
    builder_patterns = [{
        'id': p.id,
        'frame': p.frame,
        'before': p.slot_before,
        'after': p.slot_after,
        'pinyin': p.pinyin,
        'zhuyin': pinyin_to_zhuyin(p.pinyin),
    } for p in patterns]
    context = {
        'pattern_cards': [
            pattern_payload(p, EXAMPLE_LEVELS.get(selected_level))
            for p in patterns],
        'builder_patterns': builder_patterns,
        'situations': situations,
        'selected_level': selected_level,
        'learned_vocab': learned_vocabulary(request),
        'my_sentences': StudentSentence.objects.filter(
            student=request.user)[:50],
    }
    return render(request, 'student/sentence_patterns.html', context)


@login_required(login_url='my_login')
@subscription_required
@require_POST
def save_student_sentence(request):
    pattern = get_object_or_404(
        SentencePattern, id=request.POST.get('pattern_id'))
    vocabulary_id = request.POST.get('vocabulary_id')
    learned = (LearnedItem.objects
               .filter(student=request.user, vocabulary_id=vocabulary_id)
               .select_related('vocabulary')
               .first())
    if learned is None:
        messages.error(
            request,
            'You can only build sentences with vocabulary you have learned.')
        return redirect('sentence_patterns')
    vocab = learned.vocabulary
    StudentSentence.objects.create(
        student=request.user,
        pattern=pattern,
        frame_text=pattern.frame,
        filler_text=vocab.word,
        composed_text=compose(pattern.frame, vocab.word),
        composed_pinyin=compose_pinyin(pattern.pinyin, vocab.pinyin),
    )
    messages.success(request, 'Your sentence was saved to My Sentences.')
    return redirect('sentence_patterns')


@login_required(login_url='my_login')
@subscription_required
@require_POST
def delete_student_sentence(request, pk):
    sentence = get_object_or_404(
        StudentSentence, id=pk, student=request.user)
    sentence.delete()
    messages.success(request, 'Sentence removed.')
    return redirect('sentence_patterns')
