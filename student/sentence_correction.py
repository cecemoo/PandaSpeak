"""Free sentence building: situation word chips + AI correction.

Cece's direction (Dec 18, 2026): "In different situations, let they
build their own sentence and show correct sentence accordingly."
Inside an everyday situation the student composes a sentence freely —
word by word, in their own order, from their learned vocabulary and
the situation's words — and the system shows the CORRECT sentence:
their sentence with word order and grammar put right, so they learn
from the comparison.

The correction call reuses the site's OpenAI integration (the same
Responses API, key handling and Traditional-Chinese conversion as
the AI conversation feature). It is deliberately narrow: only word
order, grammar, particles and obvious word-choice errors are fixed,
and the student's own words and meaning are kept wherever possible.
Every failure mode degrades gracefully — the caller always gets the
student's own sentence back, never an exception it has to hide.
"""
import difflib
import json
import os
import re
from decimal import Decimal

import requests
from django.utils import timezone

from teacher.sentence_patterns import TIME_PINYIN, TIME_WORDS, tokenize_text

from .ai_conversation_views import _api_key, _reply_cost, _traditional
from .bopomofo import pinyin_to_zhuyin
from .models import AIConversationUsage

# Free-build sanity limits (Cece's cost/abuse guardrails).
MAX_FREE_BUILD_WORDS = 30
MAX_FREE_BUILD_CHARS = 100
MAX_WORD_CHARS = 20
SENTENCE_CHECK_DAILY_LIMIT = 30
USAGE_KIND = 'sentence_check'

_ENDINGS = '。！？.!?'


def _chip(vocab, learned=False):
    return {
        'id': vocab.id,
        'word': vocab.word,
        'pinyin': vocab.pinyin,
        'zhuyin': pinyin_to_zhuyin(vocab.pinyin),
        'translation': vocab.english_translation,
        'learned': learned,
    }


def situation_word_chips(category, learned_ids=(), level=None):
    """Words for one everyday situation, as free-build chips.

    The situation's words are the words that actually appear in its
    saved sentences (visible to this student via the caller's
    queryset rules — here: the category's sentences, level-filtered
    the same cumulative way as the category page) and that exist in
    the Vocabulary table. Words the student has already learned are
    left out — they are offered in the learned group instead.
    """
    from teacher.models import Sentence, Vocabulary

    sentences = Sentence.objects.filter(category=category)
    sentences = sentences.filter(visibility='all')
    if level == 'level1':
        sentences = sentences.filter(level='level1')
    elif level == 'level2':
        sentences = sentences.filter(level__in=['level1', 'level2'])
    elif level == 'level3':
        sentences = sentences.filter(
            level__in=['level1', 'level2', 'level3'])
    word_map = {}
    for vocab in Vocabulary.objects.all().order_by('id'):
        word_map.setdefault(vocab.word, vocab)
    seen = []
    seen_set = set()
    for text in sentences.values_list('text', flat=True):
        for token in tokenize_text(text.rstrip(_ENDINGS + ' '), word_map):
            word = token['text']
            if token['kind'] == 'raw' or word in seen_set:
                continue
            vocab = word_map.get(word)
            if vocab is None or vocab.id in learned_ids:
                continue
            seen_set.add(word)
            seen.append(vocab)
            if len(seen) >= 80:
                break
        if len(seen) >= 80:
            break
    return [_chip(vocab) for vocab in seen]


def validate_words(words):
    """Validate the tapped words of a free-built sentence.

    Returns the composed sentence text, or None when the submission
    is not sane: not a list, too many words, too long overall, or a
    "word" that is not a real vocabulary/time word (the chips only
    ever offer those, so anything else did not come from the page).
    """
    from teacher.models import Vocabulary

    if not isinstance(words, list) or not words:
        return None
    if len(words) > MAX_FREE_BUILD_WORDS:
        return None
    cleaned = []
    for word in words:
        if not isinstance(word, str):
            return None
        word = word.strip()
        if not word or len(word) > MAX_WORD_CHARS:
            return None
        cleaned.append(word)
    text = ''.join(cleaned)
    if len(text) > MAX_FREE_BUILD_CHARS:
        return None
    known = set(
        Vocabulary.objects.filter(word__in=cleaned)
        .values_list('word', flat=True))
    if any(word not in known and word not in TIME_WORDS
           for word in cleaned):
        return None
    if text[-1] not in _ENDINGS:
        text += '。'
    return text


def _pinyin_for_text(text, word_map=None):
    """Best-effort pinyin for a sentence, from its words' pinyin."""
    from teacher.sentence_patterns import _vocab_word_map

    if word_map is None:
        word_map = _vocab_word_map()
    pieces = []
    for token in tokenize_text((text or '').rstrip(_ENDINGS + ' '),
                               word_map):
        vocab = token.get('vocab')
        if vocab is not None and vocab.pinyin:
            pieces.append(vocab.pinyin)
        elif token['text'] in TIME_PINYIN:
            pieces.append(TIME_PINYIN[token['text']])
    return ' '.join(pieces)


def diff_tokens(attempt, corrected):
    """Word-level comparison of the attempt and the correction.

    Returns {'attempt': [...], 'corrected': [...]} where each token
    is {'text', 'status'} with status 'same', 'moved', 'added'
    (corrected side) or 'removed' (attempt side), so the page can
    highlight what changed: words that moved, were added, or were
    taken away.
    """
    from teacher.sentence_patterns import _vocab_word_map

    word_map = _vocab_word_map()
    attempt_tokens = [
        token['text'] for token in tokenize_text(
            (attempt or '').rstrip(_ENDINGS + ' '), word_map)]
    corrected_tokens = [
        token['text'] for token in tokenize_text(
            (corrected or '').rstrip(_ENDINGS + ' '), word_map)]
    matcher = difflib.SequenceMatcher(
        a=attempt_tokens, b=corrected_tokens, autojunk=False)
    attempt_status = ['same'] * len(attempt_tokens)
    corrected_status = ['same'] * len(corrected_tokens)
    removed_texts = []
    added_texts = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            # A matched word that sits at a different position in
            # the correction moved, even though it survived.
            for offset in range(i2 - i1):
                if i1 + offset != j1 + offset:
                    attempt_status[i1 + offset] = 'moved'
                    corrected_status[j1 + offset] = 'moved'
            continue
        for i in range(i1, i2):
            attempt_status[i] = 'removed'
            removed_texts.append(attempt_tokens[i])
        for j in range(j1, j2):
            corrected_status[j] = 'added'
            added_texts.append(corrected_tokens[j])
    # A word taken from one place and put in another was moved,
    # not removed + added.
    for i, status in enumerate(attempt_status):
        if status == 'removed' and attempt_tokens[i] in added_texts:
            attempt_status[i] = 'moved'
            added_texts.remove(attempt_tokens[i])
    for j, status in enumerate(corrected_status):
        if status == 'added' and corrected_tokens[j] in removed_texts:
            corrected_status[j] = 'moved'
            removed_texts.remove(corrected_tokens[j])
    # A "moved" word that ended up exactly where it started (only
    # the words around it changed) counts as unchanged.
    for i in range(min(len(attempt_tokens), len(corrected_tokens))):
        if (attempt_tokens[i] == corrected_tokens[i]
                and attempt_status[i] == 'moved'
                and corrected_status[i] == 'moved'):
            attempt_status[i] = 'same'
            corrected_status[i] = 'same'
    return {
        'attempt': [
            {'text': text, 'status': status}
            for text, status in zip(attempt_tokens, attempt_status)],
        'corrected': [
            {'text': text, 'status': status}
            for text, status in zip(corrected_tokens, corrected_status)],
    }


_SYSTEM_PROMPT = """You are PandaSpeak's sentence checker for adult learners of Traditional Chinese (Standard Mandarin, 標準國語).
A learner built their own sentence word by word inside an everyday situation. Show them the correct version of THEIR sentence.

Rules:
- Correct ONLY word order, grammar, measure words, particles (的/了/嗎/呢 etc.) and obvious word-choice errors.
- Keep the learner's own words and meaning wherever possible. Never swap their vocabulary for fancier words, never simplify their sentence away, never add new content, extra clauses or extra sentences.
- Write every Chinese character in Traditional Chinese. Never output Simplified Chinese characters.
- Speak natural modern Standard Mandarin (標準國語). Use「吃」not「喫」,「哪裡」not「哪兒」. Do not use Cantonese grammar or particles.
- If the learner's sentence is already correct and natural, return it unchanged and set "already_correct": true.
- "pinyin": the full pinyin of the corrected sentence, with tone marks, syllables separated by spaces, ending punctuation attached (e.g. "Jīntiān wǒ hěn máng.").
- "changes": at most 4 short, simple English notes, one per fix, naming the words involved, e.g. "Moved 「咖啡」 to after 「喜歡」" or "Added the measure word 「杯」". When already correct, return an empty list.
- Reply with ONLY this JSON object, no markdown, no code fences, no other text: {"corrected": "...", "pinyin": "...", "already_correct": false, "changes": ["...", "..."]}"""


def _extract_correction(text):
    """Parse the model's JSON answer, defensively.

    Returns {'corrected', 'pinyin', 'already_correct', 'changes'}
    or raises ValueError when the answer cannot be read.
    """
    cleaned = (text or '').strip()
    if cleaned.startswith('```'):
        cleaned = re.sub(r'^```[a-zA-Z]*\s*', '', cleaned)
        cleaned = re.sub(r'\s*```$', '', cleaned)
    start, end = cleaned.find('{'), cleaned.rfind('}')
    if start >= 0 and end > start:
        cleaned = cleaned[start:end + 1]
    data = json.loads(cleaned)
    corrected = _traditional(str(data.get('corrected', '')).strip())
    if not corrected:
        raise ValueError('The AI service returned an empty correction.')
    if corrected[-1] not in _ENDINGS:
        corrected += '。'
    pinyin = str(data.get('pinyin', '') or '').strip()
    changes = data.get('changes') or []
    if not isinstance(changes, list):
        changes = []
    changes = [
        str(change).strip()[:200] for change in changes
        if str(change).strip()][:4]
    return {
        'corrected': corrected[:MAX_FREE_BUILD_CHARS + 20],
        'pinyin': pinyin[:500],
        'already_correct': bool(data.get('already_correct')),
        'changes': changes,
    }


def _request_correction(text, level, situation_name=''):
    """One OpenAI round trip -> the parsed correction dict.

    Raises requests.RequestException / RuntimeError / ValueError on
    any failure; check_sentence turns those into the graceful
    fallback.
    """
    model = (os.getenv('OPENAI_SENTENCE_CHECK_MODEL')
             or os.getenv('OPENAI_AI_CONVERSATION_MODEL', 'gpt-5.6-luna'))
    user_content = f'Learner level: {level}.'
    if situation_name:
        user_content += f' Situation: {situation_name}.'
    user_content += f'\nLearner sentence: {text}'
    payload = {
        'model': model,
        'input': [
            {'role': 'system', 'content': _SYSTEM_PROMPT},
            {'role': 'user', 'content': user_content},
        ],
        'max_output_tokens': 350,
    }
    response = requests.post(
        'https://api.openai.com/v1/responses',
        headers={'Authorization': f'Bearer {_api_key()}',
                 'Content-Type': 'application/json'},
        json=payload, timeout=30)
    response.raise_for_status()
    data = response.json()
    text_out = data.get('output_text', '').strip()
    if not text_out:
        parts = []
        for item in data.get('output', []):
            for content in item.get('content', []):
                if (content.get('type') == 'output_text'
                        and content.get('text')):
                    parts.append(content['text'])
        text_out = '\n'.join(parts).strip()
    if not text_out:
        raise RuntimeError('The AI service returned an empty response.')
    usage = data.get('usage') or {}
    result = _extract_correction(text_out)
    result['model'] = model
    result['input_tokens'] = int(usage.get('input_tokens', 0) or 0)
    result['output_tokens'] = int(usage.get('output_tokens', 0) or 0)
    return result


def _checks_used_today(user):
    start = timezone.localtime().replace(
        hour=0, minute=0, second=0, microsecond=0)
    return AIConversationUsage.objects.filter(
        student=user, kind=USAGE_KIND, created_at__gte=start).count()


def check_sentence(user, text, level='1', situation_name=''):
    """Check one free-built sentence. Never raises.

    Returns a result dict the view can hand straight to the page:
    the student's sentence (always), and — when the AI answered —
    the corrected sentence with pinyin/zhuyin, the change list and
    the word-level diff. On any failure (or the daily cap) the
    result carries checked=False and a friendly note, with the
    student's sentence preserved as composed.
    """
    attempt_pinyin = _pinyin_for_text(text)
    result = {
        'checked': False,
        'original': text,
        'original_pinyin': attempt_pinyin,
        'original_zhuyin': pinyin_to_zhuyin(attempt_pinyin),
        'corrected': text,
        'corrected_pinyin': attempt_pinyin,
        'corrected_zhuyin': pinyin_to_zhuyin(attempt_pinyin),
        'already_correct': False,
        'changes': [],
        'diff': diff_tokens(text, text),
        'note': '',
        'remaining': max(
            0, SENTENCE_CHECK_DAILY_LIMIT - _checks_used_today(user)),
    }
    if _checks_used_today(user) >= SENTENCE_CHECK_DAILY_LIMIT:
        result['note'] = (
            'You have used all of today\'s sentence checks. '
            'Here is your sentence as you built it — you can still '
            'save it, and checking comes back tomorrow.')
        result['remaining'] = 0
        return result
    try:
        correction = _request_correction(text, level, situation_name)
    except (requests.RequestException, RuntimeError, ValueError,
            KeyError, TypeError):
        result['note'] = (
            'Sentence checking is unavailable right now. Here is '
            'your sentence as you built it — you can still listen '
            'to it and save it.')
        return result
    AIConversationUsage.objects.create(
        student=user, kind=USAGE_KIND, model_name=correction['model'],
        input_units=correction['input_tokens'],
        output_units=correction['output_tokens'],
        estimated_cost_usd=_reply_cost(
            correction['input_tokens'], correction['output_tokens']))
    corrected = correction['corrected']
    corrected_pinyin = correction['pinyin'] or _pinyin_for_text(corrected)
    already_correct = (
        correction['already_correct']
        or corrected.rstrip(_ENDINGS) == text.rstrip(_ENDINGS))
    if already_correct:
        corrected = text
        corrected_pinyin = attempt_pinyin
    result.update({
        'checked': True,
        'corrected': corrected,
        'corrected_pinyin': corrected_pinyin,
        'corrected_zhuyin': pinyin_to_zhuyin(corrected_pinyin),
        'already_correct': already_correct,
        'changes': [] if already_correct else correction['changes'],
        'diff': diff_tokens(text, corrected),
        'remaining': max(
            0, SENTENCE_CHECK_DAILY_LIMIT - _checks_used_today(user)),
    })
    return result
