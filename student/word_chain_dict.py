"""Word Chain fallback dictionary, derived from CC-CEDICT.

Word Chain plays from the site's own Vocabulary first. This module is
the fallback for real Traditional words the site has not taught yet —
Cece's call (Dec 8, 2026) after a student typed 情感 (a real word) and
the game rejected it for not being in the site Vocabulary.

Data: student/data/cedict_word_chain.tsv.gz, built by
student/data/build_cedict_index.py from CC-CEDICT
(https://cc-cedict.org), published by MDBG, licensed under the Creative
Commons Attribution-ShareAlike 4.0 International License
(https://creativecommons.org/licenses/by-sa/4.0/). The index is loaded
lazily on first use and cached in memory: a word -> (pinyin, gloss)
map plus a first-character index, so lookups never re-parse the file.
"""
import gzip
import random
import threading
from pathlib import Path

_DATA_PATH = Path(__file__).parent / 'data' / 'cedict_word_chain.tsv.gz'

_lock = threading.Lock()
_by_word = None    # word -> (display pinyin, gloss)
_by_first = None   # first character -> [word, ...]


class DictEntry:
    """A fallback-dictionary word, shaped like a Vocabulary row so
    word_chain.serialize() and the game views treat it uniformly."""

    source = 'dictionary'

    def __init__(self, word, pinyin, gloss):
        self.word = word
        self.pinyin = pinyin
        self.english_translation = gloss
        self.meaning = gloss

    def __repr__(self):
        return f'<DictEntry {self.word}>'


_TONE_VOWELS = {
    'a': 'āáǎà', 'e': 'ēéěè', 'i': 'īíǐì', 'o': 'ōóǒò',
    'u': 'ūúǔù', 'ü': 'ǖǘǚǜ',
}


def _mark_syllable(syllable):
    """qing2 -> qíng (tone mark placed by the standard Pinyin rules)."""
    tone = 0
    if syllable and syllable[-1].isdigit():
        tone = int(syllable[-1])
        syllable = syllable[:-1]
    if tone < 1 or tone > 4:
        return syllable
    lower = syllable.lower()
    target = None
    if 'a' in lower:
        target = lower.index('a')
    elif 'e' in lower:
        target = lower.index('e')
    elif 'ou' in lower:
        target = lower.index('ou')
    else:
        for idx in range(len(lower) - 1, -1, -1):
            if lower[idx] in _TONE_VOWELS:
                target = idx
                break
    if target is None:
        return syllable
    marked = _TONE_VOWELS[lower[target]][tone - 1]
    if syllable[target].isupper():
        marked = marked.upper()
    return syllable[:target] + marked + syllable[target + 1:]


def display_pinyin(numbered):
    """CC-CEDICT tone-numbered Pinyin -> the tone-marked Pinyin the site
    shows learners (qing2 gan3 -> qíng gǎn)."""
    return ' '.join(_mark_syllable(token) for token in numbered.split())


def _load():
    global _by_word, _by_first
    if _by_word is not None:
        return
    with _lock:
        if _by_word is not None:
            return
        by_word, by_first = {}, {}
        with gzip.open(_DATA_PATH, 'rt', encoding='utf-8') as fh:
            for line in fh:
                if line.startswith('#'):
                    continue
                parts = line.rstrip('\n').split('\t')
                if len(parts) != 3:
                    continue
                word, pinyin, gloss = parts
                by_word[word] = (display_pinyin(pinyin), gloss)
                by_first.setdefault(word[0], []).append(word)
        _by_word, _by_first = by_word, by_first


def lookup(word):
    """The DictEntry for ``word``, or None when the dictionary has it
    not (or has it only as a single character — chains need 2+)."""
    _load()
    found = _by_word.get(word)
    if found is None:
        return None
    pinyin, gloss = found
    return DictEntry(word, pinyin, gloss)


def _playable(word, gloss):
    """Heuristic 'ordinary word' filter for panda/candidate picks:
    skip proper nouns (CC-CEDICT capitalizes their glosses), surnames,
    and archaic/old/dialect-only entries. Student-typed words are NOT
    filtered this way — any real word they type counts."""
    if not gloss or gloss[0].isupper():
        return False
    lowered = gloss.lower()
    return not any(marker in lowered for marker in (
        'surname', '(archaic)', '(old)', '(dialect)', 'abbr.'))


def _tiered(words, rng):
    """Words ordered best-first for picks: 2-character words, then 3,
    then longer — shuffled within each length tier so picks vary
    between games."""
    tiers = {}
    for word in words:
        tiers.setdefault(len(word), []).append(word)
    ordered = []
    for length in (2, 3, 4, 5):
        tier = tiers.get(length, [])
        rng.shuffle(tier)
        ordered.extend(tier)
    return ordered


def options_starting_with(needed_char, used_words, rng=None):
    """Playable fallback words starting with ``needed_char``, best
    first: common 2-character words, then 3, then longer — shuffled
    within each length tier so picks vary between games. Only
    'ordinary' words (see _playable) are offered."""
    _load()
    rng = rng or random
    words = []
    for word in _by_first.get(needed_char, []):
        if word in used_words:
            continue
        _pinyin, gloss = _by_word[word]
        if _playable(word, gloss):
            words.append(word)
    return [lookup(word) for word in _tiered(words, rng)]


def unfiltered_options_starting_with(needed_char, used_words, rng=None):
    """EVERY unused dictionary word starting with ``needed_char``,
    best first, WITHOUT the ordinary-word filter. The last resort for
    chips and panda picks: some characters (199 in the index) have
    real, validatable words that are all proper nouns, surnames or
    dialect entries, so the filtered list comes back empty — a word
    the student could legally play must never be hidden from them."""
    _load()
    rng = rng or random
    words = [
        word for word in _by_first.get(needed_char, [])
        if word not in used_words
    ]
    return [lookup(word) for word in _tiered(words, rng)]


def any_word_starting_with(needed_char, used_words):
    """True when the FULL dictionary index (no playability filter) has
    an unused word starting with ``needed_char`` — one half of the
    dead-end test: a round is only over when neither the site pool nor
    this index can continue the chain."""
    _load()
    return any(
        word not in used_words
        for word in _by_first.get(needed_char, [])
    )
