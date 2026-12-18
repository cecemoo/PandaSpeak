"""Sentence-pattern seeding and derivation.

Patterns are how students now learn sentences: by frame (我喜歡…),
by everyday situation (the existing SentenceCategory list), and by
substitution (今天我很忙 → 今天/昨天/明天/最近).

This module provides:

* ``seed_sentence_patterns`` — Cece's two explicit seeds: the pattern
  我喜歡… and the sentence 今天我很忙 with its time-word substitution
  set 今天/昨天/明天/最近.
* ``derive_patterns`` — groups REAL saved sentences that share a
  frame and turns the differing parts into substitution options, so
  patterns launch with genuine examples instead of invented content.
  Only sentences visible to all students are used, so group-only
  material never leaks into a pattern.
* ``ensure_sentence_patterns`` — idempotent entry point used by the
  student views and the ``derive_sentence_patterns`` management
  command. Seeds always run (a handful of get_or_create calls);
  derivation runs only until the first derived pattern exists, or
  when ``force=True``.
"""
from collections import Counter, defaultdict

from .models import PatternOption, Sentence, SentencePattern

SLOT = '…'
_SENTENCE_ENDINGS = '。！？.!? '

# Canonical time words for substitution drills, in teaching order.
# The first four are Cece's example set for 今天我很忙.
TIME_WORDS = ['今天', '昨天', '明天', '最近', '現在', '前天', '後天']
CECE_TIME_SET = ['今天', '昨天', '明天', '最近']
TIME_PINYIN = {
    '今天': 'jīntiān',
    '昨天': 'zuótiān',
    '明天': 'míngtiān',
    '最近': 'zuìjìn',
    '現在': 'xiànzài',
    '前天': 'qiántiān',
    '後天': 'hòutiān',
}


def split_frame(frame):
    """Split a frame (or frame pinyin) into (before, after) the slot."""
    parts = (frame or '').split(SLOT)
    before = parts[0]
    after = parts[1] if len(parts) > 1 else ''
    return before, after


def compose(frame, filler):
    """Build a full sentence from a frame and the slot filler."""
    before, after = split_frame(frame)
    return f'{before}{filler}{after}'


def compose_pinyin(frame_pinyin, filler_pinyin):
    """Build full pinyin from frame pinyin and the filler's pinyin."""
    if not frame_pinyin or not filler_pinyin:
        return ''
    before, after = split_frame(frame_pinyin)
    pieces = [before.strip(), filler_pinyin.strip(), after.strip()]
    return ' '.join(piece for piece in pieces if piece)


def _strip_end(text):
    return (text or '').strip().rstrip(_SENTENCE_ENDINGS)


def _mode_level(sentences):
    levels = [s.level for s in sentences if s.level != 'unclassified']
    if not levels:
        return 'unclassified'
    return Counter(levels).most_common(1)[0][0]


def _mode_category(sentences):
    categories = [s.category_id for s in sentences if s.category_id]
    if not categories:
        return None
    return Counter(categories).most_common(1)[0][0]


def _remove_pinyin_word(pinyin, word_pinyin):
    """Replace a word's pinyin inside a sentence pinyin with the slot."""
    if not pinyin or not word_pinyin:
        return ''
    index = pinyin.lower().find(word_pinyin.lower())
    if index == -1:
        return pinyin
    return (pinyin[:index] + SLOT + pinyin[index + len(word_pinyin):]).strip()


def _get_or_create_pattern(frame, level, defaults):
    pattern, _created = SentencePattern.objects.get_or_create(
        frame=frame, level=level, defaults=defaults)
    # Fill in blanks on an existing pattern without overwriting curation.
    changed = []
    for field in ('pinyin', 'meaning'):
        if not getattr(pattern, field) and defaults.get(field):
            setattr(pattern, field, defaults[field])
            changed.append(field)
    if pattern.category_id is None and defaults.get('category_id'):
        pattern.category_id = defaults['category_id']
        changed.append('category')
    if changed:
        pattern.save(update_fields=changed)
    return pattern


def seed_sentence_patterns():
    """Cece's two seed examples (Dec 18, 2026). Idempotent."""
    SentencePattern.objects.get_or_create(
        frame='我喜歡…', level='level1',
        defaults={
            'pinyin': 'Wǒ xǐhuān …',
            'meaning': 'I like …',
            'source': 'seed',
        })

    sentence, _ = Sentence.objects.get_or_create(
        text='今天我很忙。',
        defaults={
            'pinyin': 'Jīntiān wǒ hěn máng.',
            'translation': 'I am very busy today.',
            'level': 'level1',
            'visibility': 'all',
        })
    busy = _get_or_create_pattern('…我很忙', 'level1', {
        'pinyin': '… wǒ hěn máng.',
        'meaning': '… am very busy',
        'source': 'seed',
        'category_id': sentence.category_id,
    })
    busy.examples.add(sentence)
    for order, word in enumerate(CECE_TIME_SET):
        PatternOption.objects.get_or_create(
            pattern=busy, text=word,
            defaults={
                'pinyin': TIME_PINYIN[word],
                'order': order,
                'source_sentence': sentence if word == '今天' else None,
            })
    return busy


def _derive_time_patterns(sentences):
    """Frames made by swapping a time word: …我很忙, 我…去學校, …"""
    groups = defaultdict(list)
    for sentence in sentences:
        text = _strip_end(sentence.text)
        for word in TIME_WORDS:
            if word in text:
                groups[text.replace(word, SLOT, 1)].append((sentence, word))
                break
    created = 0
    for frame, members in groups.items():
        first_sentence, first_word = members[0]
        pattern = _get_or_create_pattern(
            frame, _mode_level([m[0] for m in members]), {
                'pinyin': _remove_pinyin_word(
                    first_sentence.pinyin, TIME_PINYIN[first_word]),
                'source': 'derived',
                'category_id': _mode_category([m[0] for m in members]),
            })
        created += 1
        pattern.examples.add(*[m[0] for m in members])
        found = {}
        for member_sentence, word in members:
            found.setdefault(word, member_sentence)
        ordered = [w for w in TIME_WORDS if w in found or w in CECE_TIME_SET]
        for order, word in enumerate(ordered):
            PatternOption.objects.get_or_create(
                pattern=pattern, text=word,
                defaults={
                    'pinyin': TIME_PINYIN[word],
                    'order': order,
                    'source_sentence': found.get(word),
                })
    return created


def _derive_prefix_patterns(sentences):
    """Frames made from a shared opening: 我喜歡… , 我要… , …"""
    claimed = set()
    created = 0
    for prefix_len in (3, 2):
        groups = defaultdict(list)
        for sentence in sentences:
            if sentence.id in claimed:
                continue
            text = _strip_end(sentence.text)
            if len(text) <= prefix_len:
                continue
            prefix, remainder = text[:prefix_len], text[prefix_len:]
            if any(mark in prefix for mark in '，。！？、；：'):
                continue
            if remainder[:1] in '，。！？、；：':
                continue
            groups[prefix].append((sentence, remainder))
        for prefix, members in groups.items():
            remainders = {remainder for _s, remainder in members}
            if len(members) < 3 or len(remainders) < 3:
                continue
            pattern = _get_or_create_pattern(
                prefix + SLOT, _mode_level([m[0] for m in members]), {
                    'source': 'derived',
                    'category_id': _mode_category([m[0] for m in members]),
                })
            created += 1
            pattern.examples.add(*[m[0] for m in members])
            seen = set()
            for order, (member_sentence, remainder) in enumerate(members):
                if remainder in seen:
                    continue
                seen.add(remainder)
                if len(seen) > 12:
                    break
                PatternOption.objects.get_or_create(
                    pattern=pattern, text=remainder,
                    defaults={
                        'order': order,
                        'source_sentence': member_sentence,
                    })
            claimed.update(m[0].id for m in members)
    return created


def derive_patterns(queryset=None):
    """Create/update patterns from real saved sentences.

    Returns the number of pattern frames touched.
    """
    if queryset is None:
        queryset = Sentence.objects.filter(visibility='all')
    sentences = list(queryset.select_related('category'))
    return _derive_time_patterns(sentences) + _derive_prefix_patterns(sentences)


def ensure_sentence_patterns(force_derive=False):
    """Seed Cece's examples and, until some exist, derive the rest."""
    seed_sentence_patterns()
    if force_derive or not SentencePattern.objects.filter(
            source='derived').exists():
        derive_patterns()


EXAMPLE_LEVELS = {
    'level1': ['level1'],
    'level2': ['level1', 'level2'],
    'level3': ['level1', 'level2', 'level3'],
}


def pattern_payload(pattern, example_levels=None):
    """Template/JS-ready data for one pattern's substitution drill.

    ``example_levels`` optionally restricts the example sentences to
    the levels the student may see (same cumulative rule as the
    sentence category page).
    """
    options = []
    for option in pattern.options.all():
        full_text = compose(pattern.frame, option.text)
        full_pinyin = ''
        audio_url = ''
        source = option.source_sentence
        if source is not None:
            full_pinyin = source.pinyin
            if source.audio_file:
                audio_url = source.audio_file.url
        elif option.pinyin and pattern.pinyin:
            full_pinyin = compose_pinyin(pattern.pinyin, option.pinyin)
        options.append({
            'text': option.text,
            'pinyin': option.pinyin,
            'translation': option.translation,
            'full_text': full_text,
            'full_pinyin': full_pinyin,
            'audio_url': audio_url,
        })
    example_qs = pattern.examples.all()
    if example_levels:
        example_qs = example_qs.filter(level__in=example_levels)
    examples = [{
        'id': sentence.id,
        'text': sentence.text,
        'pinyin': sentence.pinyin,
        'translation': sentence.translation,
        'audio_url': sentence.audio_file.url if sentence.audio_file else '',
    } for sentence in example_qs]
    return {
        'id': pattern.id,
        'frame': pattern.frame,
        'before': pattern.slot_before,
        'after': pattern.slot_after,
        'pinyin': pattern.pinyin,
        'meaning': pattern.meaning,
        'level': pattern.level,
        'level_display': pattern.get_level_display(),
        'options': options,
        'examples': examples,
    }
