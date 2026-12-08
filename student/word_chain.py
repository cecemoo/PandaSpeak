"""Word Chain 接龍遊戲 — game logic.

The student and the panda take turns extending a chain of Traditional
Chinese words: each new word must start with the last character of the
previous word. Words come first from the site's own vocabulary — the
same Vocabulary data (and the same visibility rule) as the dashboard
search, scoped to the student's level cumulatively — the same
LEVEL_FILTER semantics as Panda Teacher: a Level 2 student plays with
Level 1 + Level 2 + All-Level words.

When a word is not in the site vocabulary, a bundled CC-CEDICT index
(student/word_chain_dict.py) is the fallback: a real Traditional word
from the dictionary is accepted for student plays, and the panda and
the candidate chips draw on it when the site pool runs out for a
character, so a chain only ends when neither source has a word. A word
typed in Simplified characters is converted to Traditional (OpenCC
's2tw', the same conversion the teacher forms apply to typed input)
and accepted in its Traditional form when that resolves.

Dead ends (Cece's ruling, Dec 8, 2026): when the panda's word leaves
the student a character that NO unused word in the full pool (site +
whole dictionary index) starts with, the round is over — the student
loses it, the game says so and offers a new game. The player is never
left staring at a rejection that points at suggestions that do not
exist; candidate chips and panda picks likewise relax the dictionary's
ordinary-word filter rather than hide a legally playable word.

Only words of 2+ characters are chain links (a one-character word makes
a poor link and the brief asks for 2+ to be preferred). The game itself
is stateless: the chain travels with the client and is fully
re-validated here on every play, so a tampered chain can never inflate
the saved best length.
"""
import random

from django.db.models import Q
from opencc import OpenCC

from teacher.models import Vocabulary

from . import word_chain_dict
from .bopomofo import pinyin_to_zhuyin

# Simplified -> Traditional, as used for typed input elsewhere on the
# site (teacher/forms.py uses the same 's2tw' conversion).
TRADITIONAL_CONVERTER = OpenCC('s2tw')

LEVELS = {'level1': 'Level I', 'level2': 'Level II', 'level3': 'Level III'}
# Cumulative level semantics, mirroring ai_teacher.LEVEL_FILTER.
LEVEL_FILTER = {
    'level1': ['level1', 'all'],
    'level2': ['level1', 'level2', 'all'],
    'level3': ['level1', 'level2', 'level3', 'all'],
}
MIN_WORD_LENGTH = 2
MAX_CANDIDATES = 8


def student_level(user):
    level = getattr(user, 'learning_level', 'level1') or 'level1'
    return level if level in LEVELS else 'level1'


def pool_queryset(user):
    """Vocabulary the student may play with (search's visibility rule)."""
    return Vocabulary.objects.filter(
        Q(visibility='all') |
        Q(visibility='groups', allowed_groups__students=user)
    ).filter(level__in=LEVEL_FILTER[student_level(user)]).distinct()


def load_pool(user):
    """The playable pool as a list of Vocabulary rows (2+ characters)."""
    rows = pool_queryset(user).exclude(word='').order_by('word', 'id')
    return [row for row in rows if len((row.word or '').strip()) >= MIN_WORD_LENGTH]


def serialize(entry):
    word = (entry.word or '').strip()
    pinyin = entry.pinyin or ''
    return {
        'word': word,
        'pinyin': pinyin,
        'bopomofo': pinyin_to_zhuyin(pinyin),
        'meaning': (entry.english_translation or entry.meaning or '').strip(),
        'source': getattr(entry, 'source', 'site'),
    }


def _site_index(pool):
    by_word = {}
    for row in pool:
        by_word.setdefault((row.word or '').strip(), row)
    return by_word


def resolve(pool, word, _site_index_cache=None):
    """Resolve a chain word to its entry: the site's Vocabulary row
    when the student has the word, otherwise a CC-CEDICT fallback
    entry, otherwise None."""
    index = _site_index_cache if _site_index_cache is not None else _site_index(pool)
    row = index.get(word)
    if row is not None:
        return row
    return word_chain_dict.lookup(word)


def _index_by_first_char(pool):
    index = {}
    for row in pool:
        word = (row.word or '').strip()
        if word:
            index.setdefault(word[0], []).append(row)
    return index


def candidates(pool, needed_char, used_words, limit=MAX_CANDIDATES, rng=None):
    """Serialized unused words starting with ``needed_char``: the site
    pool first; when the site has none for the character, fallback
    dictionary words, so the student is never left without a hint.
    The dictionary's ordinary-word filter is relaxed when it would
    hide every word: if any unused word the student could legally
    play exists, at least one suggestion is always offered."""
    rng = rng or random
    options = [
        row for row in pool
        if (row.word or '').strip().startswith(needed_char)
        and (row.word or '').strip() not in used_words
    ]
    rng.shuffle(options)
    if options:
        return [serialize(row) for row in options[:limit]]
    fallback = word_chain_dict.options_starting_with(needed_char, used_words, rng)
    if not fallback:
        fallback = word_chain_dict.unfiltered_options_starting_with(
            needed_char, used_words, rng)
    return [serialize(entry) for entry in fallback[:limit]]


def has_continuation(pool, needed_char, used_words):
    """True when a legal next word exists in the FULL playable pool —
    an unused site Vocabulary word or any unused word in the whole
    dictionary index (unfiltered). When this is False the round is a
    dead end and must be ended, never left sitting with no move."""
    for row in pool:
        word = (row.word or '').strip()
        if word.startswith(needed_char) and word not in used_words:
            return True
    return word_chain_dict.any_word_starting_with(needed_char, used_words)


def choose_opening(pool, rng=None):
    """A random opening word that has at least one valid follow-up, so
    the student's first turn is always playable. None when the pool is
    too small to start a chain."""
    rng = rng or random
    index = _index_by_first_char(pool)
    starters = []
    for row in pool:
        word = (row.word or '').strip()
        followers = [
            other for other in index.get(word[-1], [])
            if (other.word or '').strip() != word
        ]
        if followers:
            starters.append(row)
    if not starters:
        return None
    return rng.choice(starters)


def validate_chain(pool, chain_words):
    """Validate a whole chain. Returns an error dict or None.

    Every word must resolve — a known pool word or a fallback
    dictionary word — no word may repeat, and each word must start
    with the previous word's last character.
    """
    index = _site_index(pool)
    seen = set()
    previous = None
    for word in chain_words:
        if resolve(pool, word, index) is None:
            return {'code': 'unknown_word', 'word': word}
        if word in seen:
            return {'code': 'already_used', 'word': word}
        if previous is not None and word[0] != previous[-1]:
            return {'code': 'wrong_start', 'word': word, 'needed': previous[-1]}
        seen.add(word)
        previous = word
    return None


def validate_play(pool, chain_words, played):
    """Validate the student's next word against the current chain.

    Returns (entry, None) on success — a site Vocabulary row or a
    fallback DictEntry — or (None, error dict) where the error carries
    a machine-readable ``code`` and a friendly message. Checks run in
    the order a player would want explained: the word must be one we
    can verify, must not repeat, and must start with the needed
    character. A word typed in Simplified characters is converted to
    Traditional and, when the Traditional form resolves, accepted as
    that form (the returned entry carries the Traditional word).
    """
    played = (played or '').strip()
    if not played:
        return None, {
            'code': 'empty',
            'message': 'Type a word first, or tap one of the suggested words.',
        }
    index = _site_index(pool)
    entry = resolve(pool, played, index)
    if entry is None:
        converted = TRADITIONAL_CONVERTER.convert(played)
        if converted and converted != played:
            entry = resolve(pool, converted, index)
            if entry is not None:
                played = converted
    if entry is None:
        return None, {
            'code': 'unknown_word',
            'message': f'「{played}」 isn\'t a word we can verify — it may not be '
                       'a Traditional Chinese word. Try one of the suggested '
                       'words below!',
        }
    if played in chain_words:
        return None, {
            'code': 'already_used',
            'message': f'「{played}」 is already in this chain — each word can only be used once.',
        }
    if chain_words:
        needed = chain_words[-1][-1]
        if played[0] != needed:
            return None, {
                'code': 'wrong_start',
                'message': f'Your word must start with 「{needed}」 — '
                           f'the last character of 「{chain_words[-1]}」.',
                'needed': needed,
            }
    return entry, None


def panda_reply(pool, chain_words, rng=None):
    """The panda's next word: a random unused pool word starting with
    the chain's last character; when the site pool has none, a fallback
    dictionary word (the ordinary-word filter relaxed as a last
    resort, so the panda only concedes when the full pool is truly
    empty). None only when neither source has a word (the panda
    concedes and the student wins the chain)."""
    rng = rng or random
    if not chain_words:
        return None
    needed = chain_words[-1][-1]
    options = [
        row for row in pool
        if (row.word or '').strip().startswith(needed)
        and (row.word or '').strip() not in chain_words
    ]
    if options:
        return rng.choice(options)
    used = set(chain_words)
    fallback = word_chain_dict.options_starting_with(needed, used, rng)
    if not fallback:
        fallback = word_chain_dict.unfiltered_options_starting_with(
            needed, used, rng)
    if fallback:
        return fallback[0]
    return None
