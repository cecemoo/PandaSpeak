"""Sentence learning: patterns, situations, and the sentence composer.

Redesign of the Sentence section (Cece, Dec 18, 2026; revised the
same day after her review): the heart of the section is word
replacement. Students take a sentence — a pattern frame or one of
the saved example sentences — and replace several of its words to
make the sentence they want for a different situation. Replacement
options include the words from the student's own learned vocabulary
that fit each slot, plus a "my words" tray with everything they have
learned, because composing a sentence is about composing words:
after building up vocabulary, students make sentences from the words
they learned. The saved sentences sit in a left sidebar as examples
and can be loaded into the composer as a starting point.
"""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from subscription.decorators import subscription_required
from teacher.models import Sentence, SentenceCategory, SentencePattern
from teacher.sentence_patterns import (
    EXAMPLE_LEVELS, compose, compose_pinyin, compose_multi,
    compose_pinyin_multi, composer_payload_for_pattern,
    composer_payload_for_sentence, ensure_sentence_patterns,
    pattern_dropdown_label, pattern_is_listed, pattern_payload,
)

from .ai_conversation_views import _student_level
from .bopomofo import pinyin_to_zhuyin
from .models import LearnedItem, StudentSentence
from .sentence_correction import (
    MAX_FREE_BUILD_CHARS, check_sentence, situation_word_chips,
    validate_words,
)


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
    """The student's learned vocabulary, as composer/builder chips."""
    items = (LearnedItem.objects
             .filter(student=request.user, vocabulary__isnull=False)
             .select_related('vocabulary', 'vocabulary__category')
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
            'category_id': vocab.category_id,
            'subcategory': vocab.subcategory or '',
        })
    return chips


def _add_zhuyin(payload):
    """Add BoPoMoFo renderings to a composer payload (in place)."""
    payload['zhuyin_parts'] = [
        pinyin_to_zhuyin(part) for part in payload['pinyin_parts']]
    for segment in payload['segments']:
        for option in segment['options']:
            option['zhuyin'] = pinyin_to_zhuyin(option.get('pinyin', ''))
    return payload


def visible_sentence(request, sentence_id):
    """A saved sentence this student may see, or None."""
    sentence = (Sentence.objects
                .filter(id=sentence_id)
                .filter(
                    Q(visibility='all')
                    | Q(visibility='groups',
                        allowed_groups__students=request.user))
                .distinct()
                .first())
    if sentence is None:
        return None
    allowed = EXAMPLE_LEVELS.get(
        request.user.learning_level, ['level1', 'level2', 'level3'])
    if sentence.level != 'unclassified' and sentence.level not in allowed:
        return None
    return sentence


def sidebar_sentences(request, selected_level):
    """The saved sentences shown as examples in the left sidebar."""
    sentences = (Sentence.objects
                 .filter(
                     Q(visibility='all')
                     | Q(visibility='groups',
                         allowed_groups__students=request.user))
                 .select_related('category')
                 .distinct())
    if selected_level == 'level1':
        sentences = sentences.filter(level='level1')
    elif selected_level == 'level2':
        sentences = sentences.filter(level__in=['level1', 'level2'])
    elif selected_level == 'level3':
        sentences = sentences.filter(level__in=['level1', 'level2', 'level3'])
    learned_ids = LearnedItem.objects.filter(
        student=request.user, sentence__isnull=False
    ).values_list('sentence_id', flat=True)
    sentences = sentences.exclude(id__in=learned_ids)
    return sentences.order_by(
        F('category__category_name').asc(nulls_last=True),
        'subcategory', 'text')[:80]


def grouped_sidebar_sentences(request, selected_level):
    """Sidebar examples grouped for the collapsible sidebar: one
    group per (category, subcategory), in sidebar order."""
    groups = []
    by_key = {}
    for sentence in sidebar_sentences(request, selected_level):
        subcategory = (sentence.subcategory or '').strip()
        key = (sentence.category_id, subcategory)
        group = by_key.get(key)
        if group is None:
            category_name = (
                sentence.category.category_name
                if sentence.category else 'Other Sentences 其他句子')
            title = category_name
            if subcategory:
                title = f'{category_name} · {subcategory}'
            group = {
                'category_name': category_name,
                'subcategory': subcategory,
                'title': title,
                'sentences': [],
            }
            by_key[key] = group
            groups.append(group)
        group['sentences'].append(sentence)
    return groups


@login_required(login_url='my_login')
@subscription_required
def sentence_patterns_home(request):
    ensure_sentence_patterns()
    patterns, selected_level = level_filtered(
        request,
        SentencePattern.objects.select_related('category').prefetch_related(
            'options', 'options__source_sentence', 'examples'))
    situations = (SentenceCategory.objects
                  .annotate(sentence_count=Count('sentences'))
                  .order_by('category_name'))
    request.session['last_learning'] = {
        'title': 'Sentences: Patterns',
        'url': reverse('sentence_patterns'),
    }
    learned = learned_vocabulary(request)
    # Fallback level for composer payloads whose source (pattern or
    # sentence) is unclassified: the page's level context, else the
    # student's own level.
    fallback_level = (
        selected_level if selected_level in ('level1', 'level2', 'level3')
        else request.user.learning_level)
    # Only patterns a student can make sense of are listed: the
    # frame must anchor on real words and a real sentence must
    # attest it (pattern_is_listed). Junk rows derived before that
    # rule existed — frames of nothing but slots — are hidden
    # here, not deleted.
    pattern_list = [p for p in patterns if pattern_is_listed(p)]
    # Dropdown entries carry a meaning or an example so they read
    # as sentences, not bare fragments; curated patterns (Cece's
    # seeds and teacher-made ones) come first, then the derived
    # ones alphabetically.
    composer_patterns = sorted(
        ({'id': p.id, 'frame': p.frame,
          'label': pattern_dropdown_label(p),
          'slot_count': p.slot_count,
          'curated': p.source in ('seed', 'manual')}
         for p in pattern_list),
        key=lambda item: (not item['curated'], item['frame']))
    # The pattern cards are organised by situation (category) into
    # collapsible groups, mirroring the Examples sidebar: named
    # categories alphabetically, patterns without a situation last
    # in an "Other Patterns" group.
    example_levels = EXAMPLE_LEVELS.get(selected_level)
    pattern_groups = []
    groups_by_category = {}
    for pattern in pattern_list:
        group = groups_by_category.get(pattern.category_id)
        if group is None:
            group = {
                'category_id': pattern.category_id,
                'title': (pattern.category.category_name
                          if pattern.category
                          else 'Other Patterns 其他句型'),
                'cards': [],
            }
            groups_by_category[pattern.category_id] = group
            pattern_groups.append(group)
        group['cards'].append(pattern_payload(pattern, example_levels))
    pattern_groups.sort(
        key=lambda group: (group['category_id'] is None, group['title']))
    initial_composer = None
    sentence_id = request.GET.get('sentence')
    pattern_id = request.GET.get('pattern')
    if sentence_id:
        sentence = visible_sentence(request, sentence_id)
        if sentence is not None:
            initial_composer = _add_zhuyin(
                composer_payload_for_sentence(
                    sentence, learned, level=fallback_level))
    elif pattern_id:
        pattern = patterns.filter(id=pattern_id).first()
        if pattern is not None:
            initial_composer = _add_zhuyin(
                composer_payload_for_pattern(
                    pattern, learned, level=fallback_level))
    context = {
        'pattern_cards': [
            card for group in pattern_groups for card in group['cards']],
        'pattern_groups': pattern_groups,
        'composer_patterns': composer_patterns,
        'initial_composer': initial_composer,
        'example_sentences': sidebar_sentences(request, selected_level),
        'example_groups': grouped_sidebar_sentences(
            request, selected_level),
        'situations': situations,
        'selected_level': selected_level,
        'learned_vocab': learned,
        'my_sentences': StudentSentence.objects.filter(
            student=request.user)[:50],
    }
    return render(request, 'student/sentence_patterns.html', context)


@login_required(login_url='my_login')
@subscription_required
def composer_data(request):
    """JSON for the sentence composer: a pattern's or a sentence's
    replaceable segments and the words that can fill each one."""
    learned = learned_vocabulary(request)
    pattern_id = request.GET.get('pattern_id')
    sentence_id = request.GET.get('sentence_id')
    fallback_level = request.user.learning_level
    if pattern_id:
        pattern = get_object_or_404(
            SentencePattern.objects.prefetch_related('options'),
            id=pattern_id)
        return JsonResponse(_add_zhuyin(
            composer_payload_for_pattern(
                pattern, learned, level=fallback_level)))
    if sentence_id:
        sentence = visible_sentence(request, sentence_id)
        if sentence is None:
            return JsonResponse({'error': 'Sentence not available.'},
                                status=404)
        return JsonResponse(_add_zhuyin(
            composer_payload_for_sentence(
                sentence, learned, level=fallback_level)))
    return JsonResponse({'error': 'Nothing to load.'}, status=400)


def _compose_from_selections(request, payload, learned):
    """Validate composer selections and compose the sentence.

    Every chosen word must be one of the segment's offered options,
    the segment's original word, or one of the student's own learned
    words (the "my words" tray — composition freedom). Returns
    (fillers, composed_text, composed_pinyin) or None when a
    selection is not allowed.
    """
    try:
        selections = json.loads(request.POST.get('selections') or '[]')
    except (TypeError, ValueError):
        return None
    chosen = {}
    for entry in selections:
        if isinstance(entry, dict) and 'segment' in entry:
            try:
                chosen[int(entry['segment'])] = entry
            except (TypeError, ValueError):
                return None
    learned_by_word = {chip['word']: chip for chip in learned}
    fillers = []
    filler_pinyins = []
    for segment in payload['segments']:
        entry = chosen.get(segment['index'], {})
        text = (entry.get('text') or segment['original'] or '').strip()
        option = next(
            (o for o in segment['options'] if o['text'] == text), None)
        if option is not None:
            fillers.append(text)
            filler_pinyins.append(option.get('pinyin', ''))
        elif text in learned_by_word:
            fillers.append(text)
            filler_pinyins.append(learned_by_word[text]['pinyin'])
        elif text == segment['original']:
            fillers.append(text)
            filler_pinyins.append(segment.get('original_pinyin', ''))
        else:
            return None
    frame_pinyin = '…'.join(payload['pinyin_parts'])
    if not any(part.strip() for part in payload['pinyin_parts']):
        frame_pinyin = ''
    return (
        fillers,
        compose_multi(payload['frame'], fillers),
        compose_pinyin_multi(frame_pinyin, filler_pinyins),
    )


@login_required(login_url='my_login')
@subscription_required
@require_POST
def save_student_sentence(request):
    learned = learned_vocabulary(request)
    pattern_id = request.POST.get('pattern_id')
    source_sentence_id = request.POST.get('source_sentence_id')

    # Legacy single-filler form (kept for compatibility).
    if 'selections' not in request.POST and request.POST.get('vocabulary_id'):
        pattern = get_object_or_404(SentencePattern, id=pattern_id)
        learned_item = (LearnedItem.objects
                        .filter(student=request.user,
                                vocabulary_id=request.POST['vocabulary_id'])
                        .select_related('vocabulary')
                        .first())
        if learned_item is None:
            messages.error(
                request,
                'You can only build sentences with vocabulary you have learned.')
            return redirect('sentence_patterns')
        vocab = learned_item.vocabulary
        StudentSentence.objects.create(
            student=request.user,
            pattern=pattern,
            frame_text=pattern.frame,
            filler_text=vocab.word,
            fillers=[vocab.word],
            composed_text=compose(pattern.frame, vocab.word),
            composed_pinyin=compose_pinyin(pattern.pinyin, vocab.pinyin),
        )
        messages.success(request, 'Your sentence was saved to My Sentences.')
        return redirect('sentence_patterns')

    pattern = None
    source_sentence = None
    if source_sentence_id:
        source_sentence = visible_sentence(request, source_sentence_id)
        if source_sentence is None:
            messages.error(request, 'That example sentence is not available.')
            return redirect('sentence_patterns')
        payload = composer_payload_for_sentence(source_sentence, learned)
    elif pattern_id:
        pattern = get_object_or_404(
            SentencePattern.objects.prefetch_related('options'),
            id=pattern_id)
        payload = composer_payload_for_pattern(pattern, learned)
    else:
        messages.error(request, 'Choose a pattern or an example first.')
        return redirect('sentence_patterns')

    if not payload['segments']:
        messages.error(
            request, 'This sentence has no words you can replace yet.')
        return redirect('sentence_patterns')
    result = _compose_from_selections(request, payload, learned)
    if result is None:
        messages.error(
            request,
            'You can only build sentences with the offered words or '
            'vocabulary you have learned.')
        return redirect('sentence_patterns')
    fillers, composed_text, composed_pinyin = result
    StudentSentence.objects.create(
        student=request.user,
        pattern=pattern,
        source_sentence=source_sentence,
        frame_text=payload['frame'],
        filler_text=' + '.join(fillers)[:100],
        fillers=fillers,
        composed_text=composed_text,
        composed_pinyin=composed_pinyin,
    )
    messages.success(request, 'Your sentence was saved to My Sentences.')
    return redirect('sentence_patterns')


def _json_body(request):
    try:
        body = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


@login_required(login_url='my_login')
@subscription_required
def free_build_words(request):
    """JSON: the word chips for free-building in one situation.

    Two groups: the situation's own words (words that appear in its
    saved sentences and exist in the Vocabulary table) and the
    student's learned vocabulary.
    """
    category = get_object_or_404(
        SentenceCategory, id=request.GET.get('category_id'))
    level = request.GET.get('level')
    if level not in EXAMPLE_LEVELS:
        level = request.user.learning_level
    learned = learned_vocabulary(request)
    learned_ids = {chip['id'] for chip in learned}
    return JsonResponse({
        'category_id': category.id,
        'category_name': category.category_name,
        'situation': situation_word_chips(category, learned_ids, level),
        'learned': learned,
    })


@login_required(login_url='my_login')
@subscription_required
@require_POST
def free_build_check(request):
    """JSON: check a free-built sentence and show the correct one.

    Always answers 200 with the student's sentence preserved — when
    the AI checker is unavailable (or today's cap is reached) the
    payload carries checked=False and a note instead of a correction.
    """
    body = _json_body(request)
    if body is None:
        return JsonResponse({'error': 'Invalid request.'}, status=400)
    text = validate_words(body.get('words'))
    if text is None:
        return JsonResponse(
            {'error': 'Build your sentence from the word chips first '
                      '(up to 30 words).'},
            status=400)
    category = None
    if body.get('category_id'):
        category = SentenceCategory.objects.filter(
            id=body['category_id']).first()
    result = check_sentence(
        request.user, text, level=_student_level(request.user),
        situation_name=category.category_name if category else '')
    result['category_id'] = category.id if category else None
    return JsonResponse(result)


@login_required(login_url='my_login')
@subscription_required
@require_POST
def free_build_save(request):
    """JSON: save a free-built sentence pair to My Sentences.

    Stores the corrected sentence as the sentence, together with the
    student's original attempt and the checker's notes, so the list
    teaches from the difference.
    """
    body = _json_body(request)
    if body is None:
        return JsonResponse({'error': 'Invalid request.'}, status=400)
    original = str(body.get('original_text', '')).strip()
    corrected = str(body.get('corrected_text', '')).strip()
    pinyin = str(body.get('corrected_pinyin', '')).strip()
    if not corrected or len(corrected) > MAX_FREE_BUILD_CHARS + 20:
        return JsonResponse(
            {'error': 'There is no checked sentence to save.'}, status=400)
    if len(original) > MAX_FREE_BUILD_CHARS + 20 or len(pinyin) > 500:
        return JsonResponse({'error': 'That sentence is too long.'},
                            status=400)
    changes = body.get('changes') or []
    if not isinstance(changes, list):
        changes = []
    changes = [str(change).strip()[:200] for change in changes
               if str(change).strip()][:4]
    words = body.get('words') or []
    if not isinstance(words, list):
        words = []
    words = [str(word).strip() for word in words
             if isinstance(word, str) and str(word).strip()][:30]
    category = None
    if body.get('category_id'):
        category = SentenceCategory.objects.filter(
            id=body['category_id']).first()
    saved = StudentSentence.objects.create(
        student=request.user,
        category=category,
        frame_text=(
            f'Free build: {category.category_name}'
            if category else 'Free build 自由造句'),
        filler_text=' + '.join(words)[:100],
        fillers=words,
        composed_text=corrected,
        composed_pinyin=pinyin,
        original_text=original,
        corrected_text=corrected,
        correction_notes=changes,
    )
    return JsonResponse({'ok': True, 'id': saved.id})


@login_required(login_url='my_login')
@subscription_required
@require_POST
def delete_student_sentence(request, pk):
    sentence = get_object_or_404(
        StudentSentence, id=pk, student=request.user)
    sentence.delete()
    messages.success(request, 'Sentence removed.')
    return redirect('sentence_patterns')
