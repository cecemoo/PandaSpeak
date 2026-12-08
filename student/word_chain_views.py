"""Word Chain 接龍遊戲 — page and JSON play endpoints.

The page is login + active base subscription gated (the URLconf wraps
these views in subscription_required, like Word Drop). Play is
stateless: the client sends the current chain with each move and the
server re-validates the whole chain before answering, then persists
only the student's best chain length (WordChainRecord).

A round whose next character has no continuation anywhere in the full
pool ends with status 'dead_end' (the panda takes the round; it is
never a student win) — detected both when the turn passes to the
student and when a play is attempted in that state.
"""
import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from . import word_chain as wc
from .models import WordChainRecord


def _record(user):
    record, _created = WordChainRecord.objects.get_or_create(student=user)
    return record


def _save_best(record, chain_length, won=False):
    changed = False
    if chain_length > record.best_chain_length:
        record.best_chain_length = chain_length
        changed = True
    if won:
        record.games_won += 1
        changed = True
    if changed:
        record.save()


def _payload(record, chain_rows, status, extra=None):
    chain = [wc.serialize(row) for row in chain_rows]
    payload = {
        'status': status,
        'chain': chain,
        'score': len(chain),
        'best': record.best_chain_length,
    }
    if chain:
        needed = chain[-1]['word'][-1]
        payload['needed_char'] = needed
    if extra:
        payload.update(extra)
    return payload


def _dead_end_payload(record, chain_rows, needed, panda_word=None):
    """The round is a dead end: no unused word in the full pool starts
    with ``needed``, so the student has no legal move. Per Cece's
    ruling the game ends the round here — the panda's word stands,
    the student loses the round (never recorded as a win), and a new
    game is offered — instead of trapping the player in a rejection
    loop pointing at suggestions that do not exist."""
    if panda_word:
        message = (
            f'🐼 My word is 「{panda_word}」 — and no word that starts '
            f'with 「{needed}」 is left, so this round is over and the '
            'panda takes it. Want to play a new game?')
    else:
        message = (
            f'🐼 No word that starts with 「{needed}」 is left, so this '
            'round is over and the panda takes it. '
            'Want to play a new game?')
    return _payload(record, chain_rows, 'dead_end', {'message': message})


@login_required
def word_chain(request):
    record = _record(request.user)
    return render(request, 'student/word_chain.html', {
        'best_chain_length': record.best_chain_length,
        'games_played': record.games_played,
        'games_won': record.games_won,
        'level_label': wc.LEVELS[wc.student_level(request.user)],
    })


@login_required
@require_POST
def word_chain_new(request):
    pool = wc.load_pool(request.user)
    opening = wc.choose_opening(pool)
    if opening is None:
        return JsonResponse(
            {'error': 'Not enough words are available at your level to start a chain yet.'},
            status=404)
    record = _record(request.user)
    record.games_played += 1
    record.save(update_fields=['games_played', 'updated_at'])
    chain = [opening]
    _save_best(record, len(chain))
    return JsonResponse(_payload(record, chain, 'playing', {
        'candidates': wc.candidates(pool, opening.word.strip()[-1], {opening.word.strip()}),
    }))


@login_required
@require_POST
def word_chain_play(request):
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Bad request.'}, status=400)
    chain_words = data.get('chain') or []
    if not isinstance(chain_words, list) or not chain_words:
        return JsonResponse({'error': 'Start a new game first.'}, status=400)
    chain_words = [str(word).strip() for word in chain_words]
    played = str(data.get('word') or '').strip()

    pool = wc.load_pool(request.user)

    chain_error = wc.validate_chain(pool, chain_words)
    if chain_error is not None:
        return JsonResponse(
            {'error': 'That chain does not look right — please start a new game.'},
            status=400)

    # A play attempted when the chain is already a dead end (a stale
    # page, or a round the client has not been told ended): end the
    # round cleanly instead of rejecting whatever was typed.
    needed_now = chain_words[-1][-1]
    if not wc.has_continuation(pool, needed_now, set(chain_words)):
        record = _record(request.user)
        _save_best(record, len(chain_words))
        chain_rows = [wc.resolve(pool, word) for word in chain_words]
        return JsonResponse(
            _dead_end_payload(record, chain_rows, needed_now))

    row, error = wc.validate_play(pool, chain_words, played)
    if error is not None:
        offered = wc.candidates(pool, chain_words[-1][-1], set(chain_words))
        message = error['message']
        if not offered:
            # Never point the player at suggestions that do not exist.
            message = message.replace(
                ' Try one of the suggested words below!', '')
        return JsonResponse({
            'status': 'rejected',
            'code': error['code'],
            'message': message,
            'needed_char': error.get('needed') or chain_words[-1][-1],
            'candidates': offered,
        }, status=200)

    # The accepted word in its stored form (a Simplified play comes
    # back from validation as its Traditional entry).
    played = (row.word or '').strip()
    record = _record(request.user)
    chain_rows = [wc.resolve(pool, word) for word in chain_words] + [row]
    new_chain_words = chain_words + [played]
    _save_best(record, len(new_chain_words))

    panda = wc.panda_reply(pool, new_chain_words)
    if panda is None:
        _save_best(record, len(new_chain_words), won=True)
        return JsonResponse(_payload(record, chain_rows, 'student_wins', {
            'message': '🐼 The panda has no word that starts with '
                       f'「{played[-1]}」 — you win this chain!',
        }))
    chain_rows.append(panda)
    panda_word = (panda.word or '').strip()
    final_words = new_chain_words + [panda_word]
    _save_best(record, len(final_words))
    # The turn passes to the student: if the panda's word leaves a
    # character no unused word in the full pool starts with, the round
    # is a dead end — end it now, with the announcement, rather than
    # handing over a turn that cannot be played.
    needed = final_words[-1][-1]
    if not wc.has_continuation(pool, needed, set(final_words)):
        return JsonResponse(_dead_end_payload(
            record, chain_rows, needed, panda_word=panda_word))
    return JsonResponse(_payload(record, chain_rows, 'playing', {
        'candidates': wc.candidates(pool, needed, set(final_words)),
    }))
