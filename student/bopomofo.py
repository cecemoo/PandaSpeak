"""Convert Pinyin to BoPoMoFo (Zhuyin), following the site's convention of
showing both romanizations for Chinese text.

Handles tone-marked Pinyin (Běijīng), tone-numbered Pinyin (bei3jing1) and
plain Pinyin (beijing — rendered without tone marks). Multi-syllable input
may be space- or apostrophe-separated; unseparated strings are split
greedily against the table of valid Mandarin syllables.
"""
import random

# Tone-marked vowels -> (base vowel, tone). ü is normalized to 'v'.
_TONE_MARKS = {
    'ā': ('a', 1), 'á': ('a', 2), 'ǎ': ('a', 3), 'à': ('a', 4),
    'ē': ('e', 1), 'é': ('e', 2), 'ě': ('e', 3), 'è': ('e', 4),
    'ī': ('i', 1), 'í': ('i', 2), 'ǐ': ('i', 3), 'ì': ('i', 4),
    'ō': ('o', 1), 'ó': ('o', 2), 'ǒ': ('o', 3), 'ò': ('o', 4),
    'ū': ('u', 1), 'ú': ('u', 2), 'ǔ': ('u', 3), 'ù': ('u', 4),
    'ǖ': ('v', 1), 'ǘ': ('v', 2), 'ǚ': ('v', 3), 'ǜ': ('v', 4),
    'ü': ('v', 0), 'ń': ('n', 2), 'ň': ('n', 3), 'ǹ': ('n', 4), 'ḿ': ('m', 2),
}
_TONE_SYMBOLS = {0: '', 1: '', 2: 'ˊ', 3: 'ˇ', 4: 'ˋ', 5: '˙'}

_INITIAL_ZHUYIN = {
    'b': 'ㄅ', 'p': 'ㄆ', 'm': 'ㄇ', 'f': 'ㄈ', 'd': 'ㄉ', 't': 'ㄊ',
    'n': 'ㄋ', 'l': 'ㄌ', 'g': 'ㄍ', 'k': 'ㄎ', 'h': 'ㄏ', 'j': 'ㄐ',
    'q': 'ㄑ', 'x': 'ㄒ', 'zh': 'ㄓ', 'ch': 'ㄔ', 'sh': 'ㄕ', 'r': 'ㄖ',
    'z': 'ㄗ', 'c': 'ㄘ', 's': 'ㄙ',
}
_INITIALS = sorted(_INITIAL_ZHUYIN, key=len, reverse=True)
# Finals keyed by spelling after an initial ('v' stands for ü).
_FINAL_ZHUYIN = {
    'a': 'ㄚ', 'o': 'ㄛ', 'e': 'ㄜ', 'ai': 'ㄞ', 'ei': 'ㄟ', 'ao': 'ㄠ',
    'ou': 'ㄡ', 'an': 'ㄢ', 'en': 'ㄣ', 'ang': 'ㄤ', 'eng': 'ㄥ', 'er': 'ㄦ',
    'i': 'ㄧ', 'ia': 'ㄧㄚ', 'ie': 'ㄧㄝ', 'iao': 'ㄧㄠ', 'iu': 'ㄧㄡ',
    'ian': 'ㄧㄢ', 'in': 'ㄧㄣ', 'iang': 'ㄧㄤ', 'ing': 'ㄧㄥ',
    'u': 'ㄨ', 'ua': 'ㄨㄚ', 'uo': 'ㄨㄛ', 'uai': 'ㄨㄞ', 'ui': 'ㄨㄟ',
    'uan': 'ㄨㄢ', 'un': 'ㄨㄣ', 'uang': 'ㄨㄤ', 'ong': 'ㄨㄥ',
    'v': 'ㄩ', 've': 'ㄩㄝ', 'van': 'ㄩㄢ', 'vn': 'ㄩㄣ', 'iong': 'ㄩㄥ',
}
# Standalone syllables (no initial): y-/w- spellings and bare finals.
_ZERO_INITIAL = {
    'a': 'ㄚ', 'o': 'ㄛ', 'e': 'ㄜ', 'ai': 'ㄞ', 'ei': 'ㄟ', 'ao': 'ㄠ',
    'ou': 'ㄡ', 'an': 'ㄢ', 'en': 'ㄣ', 'ang': 'ㄤ', 'eng': 'ㄥ', 'er': 'ㄦ',
    'yi': 'ㄧ', 'ya': 'ㄧㄚ', 'ye': 'ㄧㄝ', 'yao': 'ㄧㄠ', 'you': 'ㄧㄡ',
    'yan': 'ㄧㄢ', 'yin': 'ㄧㄣ', 'yang': 'ㄧㄤ', 'ying': 'ㄧㄥ',
    'yong': 'ㄩㄥ', 'yu': 'ㄩ', 'yue': 'ㄩㄝ', 'yuan': 'ㄩㄢ', 'yun': 'ㄩㄣ',
    'wu': 'ㄨ', 'wa': 'ㄨㄚ', 'wo': 'ㄨㄛ', 'wai': 'ㄨㄞ', 'wei': 'ㄨㄟ',
    'wan': 'ㄨㄢ', 'wen': 'ㄨㄣ', 'wang': 'ㄨㄤ', 'weng': 'ㄨㄥ',
}
# Syllables whose final is a bare retroflex/sibilant "i" (no ㄧ is written).
_BARE_I_INITIALS = {'zh', 'ch', 'sh', 'r', 'z', 'c', 's'}


def _build_syllable_set():
    finals = ['a', 'o', 'e', 'ai', 'ei', 'ao', 'ou', 'an', 'en', 'ang', 'eng',
              'i', 'ia', 'ie', 'iao', 'iu', 'ian', 'in', 'iang', 'ing',
              'u', 'ua', 'uo', 'uai', 'ui', 'uan', 'un', 'uang', 'ong']
    syllables = set(_ZERO_INITIAL)
    for initial in _INITIAL_ZHUYIN:
        if initial in ('j', 'q', 'x'):
            for final in ['i', 'ia', 'ie', 'iao', 'iu', 'ian', 'in', 'iang',
                          'ing', 'iong', 'u', 'ue', 'uan', 'un']:
                syllables.add(initial + final)
        else:
            for final in finals:
                syllables.add(initial + final)
        if initial in ('n', 'l'):
            for final in ['v', 've']:
                syllables.add(initial + final)
    syllables.add('er')
    return syllables


_SYLLABLES = _build_syllable_set()
_MAX_SYLLABLE_LEN = max(len(s) for s in _SYLLABLES)


def _split_skeleton(skeleton):
    """Split a toneless pinyin string into syllables.

    Works right to left taking the longest valid syllable at the end,
    which resolves common ambiguities (shuneng -> shu + neng, not
    shun + eng). Falls back to the whole string when no split works.
    """
    parts, rest = [], skeleton
    while rest:
        matched = None
        for size in range(min(_MAX_SYLLABLE_LEN, len(rest)), 0, -1):
            if rest[-size:] in _SYLLABLES:
                matched = rest[-size:]
                break
        if matched is None:
            return [skeleton]
        parts.append(matched)
        rest = rest[:-len(matched)]
    return list(reversed(parts))


def _skeleton_and_tones(token):
    """Return (skeleton, vowel tones, digit tones).

    Vowel tones map a skeleton index to its tone (from a tone mark); digit
    tones map a skeleton end-index to its tone (bei3 = tone 3 for the
    syllable ending at that point).
    """
    skeleton, tones, digit_tones = '', {}, {}
    for ch in token.lower():
        if ch in _TONE_MARKS:
            base, tone = _TONE_MARKS[ch]
            tones[len(skeleton)] = tone
            skeleton += base
        elif ch.isdigit():
            digit_tones[len(skeleton)] = int(ch)
        else:
            skeleton += ch
    return skeleton, tones, digit_tones


def _convert_skeleton(skeleton, tone):
    if skeleton in _ZERO_INITIAL:
        return _ZERO_INITIAL[skeleton] + _TONE_SYMBOLS.get(tone, '')
    initial = ''
    for cand in _INITIALS:
        if skeleton.startswith(cand):
            initial = cand
            break
    if not initial:
        return ''
    final = skeleton[len(initial):]
    if initial in ('j', 'q', 'x'):
        final = {'u': 'v', 'ue': 've', 'uan': 'van', 'un': 'vn'}.get(final, final)
    if final == 'i' and initial in _BARE_I_INITIALS:
        return _INITIAL_ZHUYIN[initial] + _TONE_SYMBOLS.get(tone, '')
    zhuyin_final = _FINAL_ZHUYIN.get(final)
    if zhuyin_final is None:
        return ''
    return _INITIAL_ZHUYIN[initial] + zhuyin_final + _TONE_SYMBOLS.get(tone, '')


def pinyin_to_zhuyin(pinyin):
    """Convert a pinyin string to space-separated BoPoMoFo syllables."""
    if not pinyin:
        return ''
    out = []
    for token in pinyin.replace("'", ' ').replace('’', ' ').split():
        skeleton, tones, digit_tones = _skeleton_and_tones(token)
        parts = _split_skeleton(skeleton)
        pos = 0
        for part in parts:
            tone = digit_tones.get(pos + len(part), 0)
            for idx in range(pos, pos + len(part)):
                if tones.get(idx):
                    tone = tones[idx]
            converted = _convert_skeleton(part, tone)
            if converted:
                out.append(converted)
            pos += len(part)
    return ' '.join(out)


_TONE_VOWELS = {
    'a': 'āáǎà', 'e': 'ēéěè', 'i': 'īíǐì', 'o': 'ōóǒò', 'u': 'ūúǔù', 'v': 'ǖǘǚǜ',
}
_PLAIN_OF = {}
for _base, _forms in _TONE_VOWELS.items():
    for _idx, _form in enumerate(_forms):
        _PLAIN_OF[_form] = (_base, _idx + 1)
_PLAIN_OF['ü'] = ('v', 0)


def shift_tone(pinyin):
    """Return the pinyin with one syllable's tone changed (for distractors).

    Works on tone-marked pinyin; returns None when no syllable carries a
    tone mark to shift.
    """
    marked = [i for i, ch in enumerate(pinyin) if ch.lower() in _PLAIN_OF
              and _PLAIN_OF[ch.lower()][1] > 0]
    if not marked:
        return None
    i = random.choice(marked)
    ch = pinyin[i]
    base, tone = _PLAIN_OF[ch.lower()]
    target = random.choice([t for t in (1, 2, 3, 4) if t != tone])
    marked_char = _TONE_VOWELS[base][target - 1]
    if ch.isupper():
        marked_char = marked_char.upper()
    return pinyin[:i] + marked_char + pinyin[i + 1:]
