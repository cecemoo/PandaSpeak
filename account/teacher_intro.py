"""Validation for the teacher self-introduction (Cece, Jan 2, 2027).

Teachers introduce themselves in Traditional Chinese at
registration: at least 300 characters, at most 1,000 (whitespace
does not count), and the text must actually be Chinese — at least
80% of the counted characters must be CJK ideographs. Whether the
Chinese is good, and truly Traditional, is the manager's call when
she reviews it; this check only enforces size and language.
"""
import re

MIN_INTRO_CHARS = 300
MAX_INTRO_CHARS = 1000

_CJK = re.compile(r'[㐀-䶿一-鿿豈-﫿]')


def validate_teacher_intro(text):
    """Return an error message, or None when the intro is acceptable."""
    chars = [c for c in (text or '') if not c.isspace()]
    count = len(chars)
    if count < MIN_INTRO_CHARS:
        return (
            f'Your introduction is {count} characters — teachers need '
            f'at least {MIN_INTRO_CHARS:,} characters in Traditional Chinese.')
    if count > MAX_INTRO_CHARS:
        return (
            f'Your introduction is {count} characters — please keep it '
            f'to at most {MAX_INTRO_CHARS:,} characters.')
    cjk = sum(1 for c in chars if _CJK.match(c))
    if cjk < count * 0.8:
        return 'Please write your introduction in Traditional Chinese.'
    return None
