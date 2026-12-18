"""Sentence-pattern seeding and derivation.

Patterns are how students now learn sentences: by frame (我喜歡…),
by everyday situation (the existing SentenceCategory list), and by
substitution (今天我很忙 → 今天/昨天/明天/最近). Since Cece's
Dec 18, 2026 revision, the centre of the section is the composer:
students replace SEVERAL words of a sentence at once — a frame can
have multiple slots, each with its own options — and the options
include words from the student's own learned vocabulary, so after
building up vocabulary they compose sentences from words they know.

This module provides:

* ``seed_sentence_patterns`` — Cece's two explicit seeds: the pattern
  我喜歡… and the sentence 今天我很忙 with its time-word substitution
  set 今天/昨天/明天/最近.
* ``derive_patterns`` — groups REAL saved sentences that share a
  frame and turns the differing parts into substitution options, so
  patterns launch with genuine examples instead of invented content.
  Only sentences visible to all students are used, so group-only
  material never leaks into a pattern.
* ``derive_multi_segment_patterns`` — aligns tokenised sentences in
  the same situation and turns positions that differ across two or
  three words at once into multi-slot frames (…我喜歡…).
* ``sentence_segments`` / ``composer_payload_for_sentence`` — analyse
  any saved example sentence into replaceable segments (time words
  and categorised vocabulary words) so it can be loaded into the
  composer as a starting point.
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


def compose_multi(frame, fillers):
    """Build a full sentence from a frame and one filler per slot."""
    parts = (frame or '').split(SLOT)
    out = [parts[0]]
    for index, filler in enumerate(fillers):
        out.append(filler)
        if index + 1 < len(parts):
            out.append(parts[index + 1])
    return ''.join(out)


def _tidy_pinyin(text):
    for mark in ('.', '?', '!', ',', '。', '？', '！', '，'):
        text = text.replace(' ' + mark, mark)
    return text


def compose_pinyin_multi(frame_pinyin, filler_pinyins):
    """Build full pinyin from a frame pinyin and one pinyin per slot."""
    if not frame_pinyin:
        return ' '.join(p.strip() for p in filler_pinyins if p and p.strip())
    parts = frame_pinyin.split(SLOT)
    if len(parts) != len(filler_pinyins) + 1:
        return ' '.join(p.strip() for p in filler_pinyins if p and p.strip())
    pieces = []
    for index, part in enumerate(parts):
        pieces.append(part.strip())
        if index < len(filler_pinyins):
            pieces.append((filler_pinyins[index] or '').strip())
    return _tidy_pinyin(' '.join(piece for piece in pieces if piece))


def _frame_pinyin(sentence_pinyin, word_pinyins):
    """Replace each word's pinyin, left to right, with the slot mark.

    Returns '' when any word's pinyin cannot be located, so callers
    can fall back to joining the chosen words' own pinyin.
    """
    result = sentence_pinyin or ''
    if not result:
        return ''
    cursor = 0
    for word_pinyin in word_pinyins:
        if not word_pinyin:
            return ''
        index = result.lower().find(word_pinyin.lower(), cursor)
        if index == -1:
            return ''
        result = result[:index] + SLOT + result[index + len(word_pinyin):]
        cursor = index + len(SLOT)
    return result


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


def _vocab_word_map():
    """Map every vocabulary word to its Vocabulary row (first wins)."""
    from .models import Vocabulary
    word_map = {}
    for vocab in Vocabulary.objects.all().order_by('id'):
        word_map.setdefault(vocab.word, vocab)
    return word_map


def _category_sizes():
    from django.db.models import Count

    from .models import Vocabulary
    return {
        row['category_id']: row['n']
        for row in Vocabulary.objects.values('category_id').annotate(n=Count('id'))
        if row['category_id'] is not None
    }


def _token_pinyin(token):
    vocab = token.get('vocab')
    if vocab is not None and vocab.pinyin:
        return vocab.pinyin
    return TIME_PINYIN.get(token['text'], '')


def tokenize_text(text, word_map):
    """Split a sentence into vocabulary/time/raw tokens, longest match.

    Raw tokens are runs of characters that are not a known vocabulary
    word or time word; they become the fixed text of a frame.
    """
    known = set(word_map) | set(TIME_WORDS)
    max_len = max((len(word) for word in known), default=1)
    tokens = []
    raw = ''

    def flush_raw():
        nonlocal raw
        if raw:
            tokens.append({'text': raw, 'kind': 'raw', 'vocab': None})
            raw = ''

    index = 0
    while index < len(text):
        match = None
        for size in range(min(max_len, len(text) - index), 0, -1):
            piece = text[index:index + size]
            if piece in known:
                match = piece
                break
        if match:
            flush_raw()
            tokens.append({
                'text': match,
                'kind': 'time' if match in TIME_WORDS else 'vocab',
                'vocab': word_map.get(match),
            })
            index += len(match)
        else:
            raw += text[index]
            index += 1
    flush_raw()
    return tokens


def _segments_from_tokens(sentence, tokens, category_sizes):
    """Turn tokens into frame parts + replaceable segments.

    A token is replaceable when it is a time word, or a vocabulary
    word whose category offers other words to swap in. Everything
    else stays as fixed frame text.
    """
    parts = ['']
    segments = []
    for token in tokens:
        replaceable = False
        if token['kind'] == 'time':
            replaceable = True
        elif token['kind'] == 'vocab' and token['vocab'] is not None:
            category_id = token['vocab'].category_id
            if category_id is not None and category_sizes.get(category_id, 0) >= 2:
                replaceable = True
        if replaceable:
            segments.append({
                'original': token['text'],
                'original_pinyin': _token_pinyin(token),
                'kind': token['kind'],
                'vocab_id': token['vocab'].id if token['vocab'] else None,
                'category_id': (
                    token['vocab'].category_id if token['vocab'] else None),
            })
            parts.append('')
        else:
            parts[-1] += token['text']
    frame_pinyin = ''
    if segments:
        frame_pinyin = _frame_pinyin(
            sentence.pinyin, [s['original_pinyin'] for s in segments])
    return {
        'frame': SLOT.join(parts),
        'parts': parts,
        'frame_pinyin': frame_pinyin,
        'segments': segments,
    }


def sentence_segments(sentence, word_map=None, category_sizes=None):
    """Analyse one saved sentence into a frame + replaceable segments.

    This powers "load an example into the composer": the sentence's
    time words and categorised vocabulary words become swappable
    segments, the rest is fixed text.
    """
    if word_map is None:
        word_map = _vocab_word_map()
    if category_sizes is None:
        category_sizes = _category_sizes()
    text = _strip_end(sentence.text)
    tokens = tokenize_text(text, word_map)
    return _segments_from_tokens(sentence, tokens, category_sizes)


def _derive_multi_segment_patterns(sentences):
    """Frames with 2+ slots, from sentences that differ in 2+ places.

    Sentences in the same situation are tokenised and aligned: a
    group of sentences with the same token count whose tokens agree
    everywhere except at two or three positions yields a frame whose
    slots are those positions, with the differing tokens as options.
    E.g. 今天我喜歡咖啡 / 明天我喜歡茶 / 今天他喜歡茶 gives frames
    like "…我喜歡…" (time word + object both swappable).
    """
    word_map = _vocab_word_map()
    category_sizes = _category_sizes()
    by_bucket = defaultdict(list)
    for sentence in sentences:
        text = _strip_end(sentence.text)
        tokens = tokenize_text(text, word_map)
        if not 3 <= len(tokens) <= 8:
            continue
        by_bucket[(sentence.category_id, len(tokens))].append((sentence, tokens))

    groups = {}
    for members in by_bucket.values():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                first, second = members[i], members[j]
                differing = [
                    k for k in range(len(first[1]))
                    if first[1][k]['text'] != second[1][k]['text']]
                if not 2 <= len(differing) <= 3:
                    continue
                signature = tuple(
                    SLOT if k in differing else token['text']
                    for k, token in enumerate(first[1]))
                group = groups.setdefault(signature, {})
                group[first[0].id] = first
                group[second[0].id] = second

    created = 0
    ranked = sorted(groups.items(), key=lambda item: -len(item[1]))
    for signature, members_by_id in ranked[:60]:
        members = list(members_by_id.values())
        slot_positions = [k for k, piece in enumerate(signature) if piece == SLOT]
        slot_values = {
            k: {tokens[k]['text'] for _s, tokens in members}
            for k in slot_positions}
        if any(len(values) < 2 for values in slot_values.values()):
            continue
        frame = ''.join(signature)
        first_sentence, first_tokens = members[0]
        frame_pinyin = _frame_pinyin(
            first_sentence.pinyin,
            [_token_pinyin(first_tokens[k]) for k in slot_positions])
        pattern = _get_or_create_pattern(
            frame, _mode_level([m[0] for m in members]), {
                'pinyin': frame_pinyin,
                'source': 'derived',
                'category_id': _mode_category([m[0] for m in members]),
            })
        created += 1
        pattern.examples.add(*[m[0] for m in members])
        for segment_index, position in enumerate(slot_positions):
            seen = []
            for member_sentence, member_tokens in members:
                value = member_tokens[position]['text']
                if value not in seen:
                    seen.append(value)
            for order, value in enumerate(seen[:12]):
                source = next(
                    m[0] for m in members if m[1][position]['text'] == value)
                token = next(
                    m[1][position] for m in members
                    if m[1][position]['text'] == value)
                PatternOption.objects.get_or_create(
                    pattern=pattern, segment=segment_index, text=value,
                    defaults={
                        'pinyin': _token_pinyin(token),
                        'order': order,
                        'source_sentence': source,
                    })
    return created


def derive_multi_segment_patterns(queryset=None):
    """Create/update multi-slot patterns from real saved sentences."""
    if queryset is None:
        queryset = Sentence.objects.filter(visibility='all')
    sentences = list(queryset.select_related('category'))
    return _derive_multi_segment_patterns(sentences)


def ensure_sentence_patterns(force_derive=False):
    """Seed Cece's examples and, until some exist, derive the rest."""
    seed_sentence_patterns()
    if force_derive or not SentencePattern.objects.filter(
            source='derived').exists():
        derive_patterns()
    if force_derive or not PatternOption.objects.filter(
            segment__gte=1).exists():
        derive_multi_segment_patterns()


EXAMPLE_LEVELS = {
    'level1': ['level1'],
    'level2': ['level1', 'level2'],
    'level3': ['level1', 'level2', 'level3'],
}


def _option_payload(pattern, option):
    source = option.source_sentence
    full_pinyin = ''
    audio_url = ''
    if source is not None:
        full_pinyin = source.pinyin
        if source.audio_file:
            audio_url = source.audio_file.url
    elif option.pinyin and pattern.pinyin and pattern.slot_count == 1:
        full_pinyin = compose_pinyin(pattern.pinyin, option.pinyin)
    return {
        'text': option.text,
        'pinyin': option.pinyin,
        'translation': option.translation,
        'full_text': compose(pattern.frame, option.text)
        if pattern.slot_count == 1 else '',
        'full_pinyin': full_pinyin,
        'audio_url': audio_url,
    }


def pattern_payload(pattern, example_levels=None):
    """Template/JS-ready data for one pattern's substitution drill.

    Works for single-slot and multi-slot frames: ``segments`` holds
    one option list per slot. ``example_levels`` optionally restricts
    the example sentences to the levels the student may see (same
    cumulative rule as the sentence category page).
    """
    options_by_segment = defaultdict(list)
    for option in pattern.options.all():
        options_by_segment[option.segment].append(
            _option_payload(pattern, option))
    segments = [
        {'index': index, 'options': options_by_segment.get(index, [])}
        for index in range(max(pattern.slot_count, 1))]
    pinyin_parts = (
        pattern.pinyin.split(SLOT)
        if pattern.pinyin and pattern.pinyin.count(SLOT) == pattern.slot_count
        else [''] * (pattern.slot_count + 1))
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
        'element_id': f'pattern-data-{pattern.id}',
        'has_options': any(segment['options'] for segment in segments),
        'frame': pattern.frame,
        'before': pattern.slot_before,
        'after': pattern.slot_after,
        'parts': pattern.frame_parts,
        'pinyin_parts': pinyin_parts,
        'slot_count': pattern.slot_count,
        'pinyin': pattern.pinyin,
        'meaning': pattern.meaning,
        'level': pattern.level,
        'level_display': pattern.get_level_display(),
        'options': segments[0]['options'] if segments else [],
        'segments': segments,
        'examples': examples,
    }


def fit_learned_words(anchor_texts, kind, learned_chips, exclude_texts=()):
    """A student's learned words that fit a segment.

    Fit signals, best first: a time-word segment takes the student's
    learned time words; any other segment takes learned words from
    the same vocabulary category as the words already known to fit
    (the segment's anchor words). Composition freedom is preserved
    separately by the composer's "my words" tray, which offers every
    learned word for every segment.
    """
    if not learned_chips:
        return []
    anchors = [text for text in anchor_texts if text]
    if kind == 'time' or (anchors and all(t in TIME_WORDS for t in anchors)):
        fitted = [chip for chip in learned_chips if chip['word'] in TIME_WORDS]
    else:
        word_map = _vocab_word_map()
        categories = {
            word_map[text].category_id
            for text in anchors
            if text in word_map and word_map[text].category_id is not None}
        fitted = [
            chip for chip in learned_chips
            if chip.get('category_id') in categories]
    excluded = set(exclude_texts)
    return [chip for chip in fitted if chip['word'] not in excluded]


def _learned_option(chip):
    return {
        'text': chip['word'],
        'pinyin': chip['pinyin'],
        'translation': chip['translation'],
        'vocab_id': chip['id'],
        'learned': True,
    }


def _plain_option(text, pinyin='', translation='', vocab_id=None):
    return {
        'text': text,
        'pinyin': pinyin,
        'translation': translation,
        'vocab_id': vocab_id,
        'learned': False,
    }


def composer_payload_for_pattern(pattern, learned_chips=()):
    """Composer data for a pattern: one segment per slot.

    Each segment's options are the pattern's curated options plus the
    student's own learned words that fit the slot.
    """
    parts = pattern.frame_parts
    pinyin_parts = (
        pattern.pinyin.split(SLOT)
        if pattern.pinyin and pattern.pinyin.count(SLOT) == pattern.slot_count
        else [''] * (len(parts)))
    options_by_segment = defaultdict(list)
    for option in pattern.options.all():
        options_by_segment[option.segment].append(option)
    segments = []
    for index in range(pattern.slot_count):
        pattern_options = options_by_segment.get(index, [])
        options = [
            _plain_option(o.text, o.pinyin, o.translation)
            for o in pattern_options]
        anchors = [o.text for o in pattern_options]
        kind = (
            'time' if anchors and all(t in TIME_WORDS for t in anchors)
            else 'vocab')
        for chip in fit_learned_words(
                anchors, kind, learned_chips,
                exclude_texts={o.text for o in pattern_options}):
            options.append(_learned_option(chip))
        segments.append({
            'index': index,
            'original': pattern_options[0].text if pattern_options else '',
            'original_pinyin': (
                pattern_options[0].pinyin if pattern_options else ''),
            'kind': kind,
            'options': options,
        })
    return {
        'kind': 'pattern',
        'pattern_id': pattern.id,
        'source_sentence_id': None,
        'frame': pattern.frame,
        'parts': parts,
        'pinyin_parts': pinyin_parts,
        'segments': segments,
    }


def composer_payload_for_sentence(sentence, learned_chips=()):
    """Composer data for one saved example sentence.

    The sentence's time words and categorised vocabulary words become
    swappable segments. Options come from the same vocabulary
    category, from patterns built on this sentence, from the
    canonical time-word set — and always include the student's own
    learned words that fit.
    """
    from .models import Vocabulary
    word_map = _vocab_word_map()
    analysis = sentence_segments(sentence, word_map)
    learned_words = {chip['word'] for chip in learned_chips}

    # Options contributed by single-slot patterns built on this
    # sentence: the pattern's filler for this sentence identifies
    # which segment its options belong to.
    pattern_options = defaultdict(list)
    text = _strip_end(sentence.text)
    for pattern in sentence.patterns.all():
        if pattern.slot_count != 1:
            continue
        before, after = pattern.slot_before, pattern.slot_after
        if not text.startswith(before) or not text.endswith(after):
            continue
        filler = text[len(before):len(text) - len(after) if after else len(text)]
        for segment in analysis['segments']:
            if segment['original'] == filler:
                for option in pattern.options.filter(segment=0):
                    pattern_options[id(segment)].append(option)

    segments = []
    for segment in analysis['segments']:
        options = []
        seen = set()

        def add(option):
            if option['text'] not in seen:
                seen.add(option['text'])
                options.append(option)

        add(_plain_option(
            segment['original'], segment['original_pinyin'],
            vocab_id=segment['vocab_id']))
        options[0]['original'] = True
        if segment['kind'] == 'time':
            for word in TIME_WORDS:
                vocab = word_map.get(word)
                add(_plain_option(
                    word, TIME_PINYIN[word],
                    vocab_id=vocab.id if vocab else None))
        elif segment['category_id'] is not None:
            siblings = (Vocabulary.objects
                        .filter(category_id=segment['category_id'])
                        .exclude(word=segment['original'])
                        .order_by('word')[:12])
            for vocab in siblings:
                add(_plain_option(
                    vocab.word, vocab.pinyin, vocab.english_translation,
                    vocab_id=vocab.id))
        for option in pattern_options.get(id(segment), []):
            add(_plain_option(option.text, option.pinyin, option.translation))
        for chip in fit_learned_words(
                [segment['original']], segment['kind'], learned_chips,
                exclude_texts=seen):
            add(_learned_option(chip))
        for option in options:
            option['learned'] = option['learned'] or (
                option['text'] in learned_words)
        segments.append({
            'index': len(segments),
            'original': segment['original'],
            'original_pinyin': segment['original_pinyin'],
            'kind': segment['kind'],
            'options': options,
        })
    pinyin_parts = (
        analysis['frame_pinyin'].split(SLOT)
        if analysis['frame_pinyin']
        else [''] * (len(analysis['parts'])))
    return {
        'kind': 'sentence',
        'pattern_id': None,
        'source_sentence_id': sentence.id,
        'frame': analysis['frame'],
        'parts': analysis['parts'],
        'pinyin_parts': pinyin_parts,
        'segments': segments,
    }
