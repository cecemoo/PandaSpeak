"""Word Chain 接龍遊戲 — game logic.

The student and the panda take turns extending a chain of Traditional
Chinese words from the site's own vocabulary: each new word must start
with the last character of the previous word. Words are drawn from the
same Vocabulary data (and the same visibility rule) as the dashboard
search, scoped to the student's level cumulatively — the same
LEVEL_FILTER semantics as Panda Teacher: a Level 2 student plays with
Level 1 + Level 2 + All-Level words.

Only words of 2+ characters are chain links (a one-character word makes
a poor link and the brief asks for 2+ to be preferred). The game itself
is stateless: the chain travels with the client and is fully
re-validated here on every play, so a tampered chain can never inflate
the saved best length.
"""
import random

from django.db.models import Q

from teacher.models import Vocabulary

from .bopomofo import pinyin_to_zhuyin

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


def serialize(row):
    word = (row.word or '').strip()
    pinyin = row.pinyin or ''
    return {
        'word': word,
        'pinyin': pinyin,
        'bopomofo': pinyin_to_zhuyin(pinyin),
        'meaning': (row.english_translation or row.meaning or '').strip(),
    }


def _index_by_first_char(pool):
    index = {}
    for row in pool:
        word = (row.word or '').strip()
        if word:
            index.setdefault(word[0], []).append(row)
    return index


def candidates(pool, needed_char, used_words, limit=MAX_CANDIDATES, rng=None):
    """Serialized unused pool words starting with ``needed_char``."""
    rng = rng or random
    options = [
        row for row in pool
        if (row.word or '').strip().startswith(needed_char)
        and (row.word or '').strip() not in used_words
    ]
    rng.shuffle(options)
    return [serialize(row) for row in options[:limit]]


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

    Every word must be a known pool word, no word may repeat, and each
    word must start with the previous word's last character.
    """
    by_word = {}
    for row in pool:
        by_word.setdefault((row.word or '').strip(), row)
    seen = set()
    previous = None
    for word in chain_words:
        if word not in by_word:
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

    Returns (row, None) on success or (None, error dict) where the
    error carries a machine-readable ``code`` and a friendly message.
    Checks run in the order a player would want explained: the word
    must exist, must not repeat, and must start with the needed
    character.
    """
    played = (played or '').strip()
    if not played:
        return None, {
            'code': 'empty',
            'message': 'Type a word first, or tap one of the suggested words.',
        }
    by_word = {}
    for row in pool:
        by_word.setdefault((row.word or '').strip(), row)
    row = by_word.get(played)
    if row is None:
        return None, {
            'code': 'unknown_word',
            'message': f'「{played}」 is not in your vocabulary yet. '
                       'Try one of the suggested words below!',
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
    return row, None


def panda_reply(pool, chain_words, rng=None):
    """The panda's next word: a random unused pool word starting with
    the chain's last character. None when the panda has no valid word
    (the panda concedes and the student wins the chain)."""
    rng = rng or random
    if not chain_words:
        return None
    needed = chain_words[-1][-1]
    options = [
        row for row in pool
        if (row.word or '').strip().startswith(needed)
        and (row.word or '').strip() not in chain_words
    ]
    if not options:
        return None
    return rng.choice(options)
