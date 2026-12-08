"""Word Chain 接龍遊戲 — page and JSON play endpoints.

The page is login + active base subscription gated (the URLconf wraps
these views in subscription_required, like Word Drop). Play is
stateless: the client sends the current chain with each move and the
server re-validates the whole chain before answering, then persists
only the student's best chain length (WordChainRecord).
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

    row, error = wc.validate_play(pool, chain_words, played)
    if error is not None:
        return JsonResponse({
            'status': 'rejected',
            'code': error['code'],
            'message': error['message'],
            'needed_char': error.get('needed') or chain_words[-1][-1],
            'candidates': wc.candidates(pool, chain_words[-1][-1], set(chain_words)),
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
    final_words = new_chain_words + [(panda.word or '').strip()]
    _save_best(record, len(final_words))
    return JsonResponse(_payload(record, chain_rows, 'playing', {
        'candidates': wc.candidates(pool, final_words[-1][-1], set(final_words)),
    }))
