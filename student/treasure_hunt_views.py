"""Treasure Hunt Adventure — a travelling game over six Chinese-themed
stops. Each stop has four challenges (Vocabulary Hunt, Pronunciation
Challenge, Conversation Challenge, Idiom Mystery) drawn from the level's
own learning materials where the data exists, with built-in fallback
content in treasure_hunt_data. Completing a stop earns a cultural
treasure and a clue character; all six stops open the treasure chest.

Progress is persisted per student and level in TreasureHuntProgress so a
hunt can be left and resumed. Answer keys never leave the server: the
generated challenge set for a stop lives in the session until solved.
"""
import json
import random

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from subscription.decorators import subscription_required
from teacher.models import Idiom, Vocabulary

from .bopomofo import pinyin_to_zhuyin, shift_tone
from .models import TreasureHuntProgress
from .study_buddy import (
    add_student_points, add_team_points, current_pair, display_name,
)
from .treasure_hunt_data import (
    CHEST_BONUS, CONVERSATIONS, FALLBACK_IDIOMS, FALLBACK_VOCAB, FINAL_PHRASE,
    STOPS,
)

LEVELS = {'level1': 'Level I', 'level2': 'Level II', 'level3': 'Level III'}
STOP_SLUGS = [stop['slug'] for stop in STOPS]
POINTS_FIRST_TRY = 100
POINTS_LATER_TRY = 40
CHALLENGE_TYPES = ['vocab', 'pronunciation', 'conversation', 'idiom']


def _selected_level(request):
    requested = request.GET.get('level') or (request.POST.get('level') if request.method == 'POST' else None)
    if requested in LEVELS:
        return requested
    current = getattr(request.user, 'learning_level', 'level1') or 'level1'
    return current if current in LEVELS else 'level1'


def _visible(qs, user, level):
    return qs.filter(level=level).filter(
        Q(visibility='all') | Q(visibility='groups', allowed_groups__students=user)
    ).distinct()


def _new_treasure_assignment():
    """Shuffle which treasure each stop awards in a new hunt.

    The treasure culture notes describe the artifacts themselves, so the
    first five treasures can guard any of the first five stops. The
    golden key is the exception: its note and the Temple of Heaven intro
    both frame it as the final treasure that opens the chest, so it
    always stays at the last stop. Treasures are identified by the slug
    of their home stop.
    """
    slugs = STOP_SLUGS[:-1]
    treasures = slugs[:]
    random.shuffle(treasures)
    assignment = dict(zip(slugs, treasures))
    assignment[STOP_SLUGS[-1]] = STOP_SLUGS[-1]
    return assignment


def _init_assignment(progress):
    if not progress.treasure_assignment:
        if progress.completed_stops or progress.treasures:
            # A hunt already in flight keeps its original fixed treasures.
            progress.treasure_assignment = {slug: slug for slug in STOP_SLUGS}
        else:
            progress.treasure_assignment = _new_treasure_assignment()
        progress.save(update_fields=['treasure_assignment', 'updated_at'])
    return progress


def _progress(user, level):
    progress, _created = TreasureHuntProgress.objects.get_or_create(
        student=user, level=level, mode='solo')
    return _init_assignment(progress)


def _team_progress(pair, level):
    """The shared hunt row for a buddy pair at a level (created on use)."""
    progress, _created = TreasureHuntProgress.objects.get_or_create(
        student=pair.user_a, level=level, mode='team',
        defaults={'team_pair': pair})
    if progress.team_pair_id != pair.pk:
        progress.team_pair = pair
        progress.save(update_fields=['team_pair', 'updated_at'])
    return _init_assignment(progress)


def _mode_and_pair(request, data=None):
    """Resolve the requested hunt mode for this request.

    Team mode is honoured only when the user actually has a primary
    study buddy; everyone else silently plays solo. In team mode the
    hunt is played at the pair's shared level.
    """
    requested = None
    if data is not None:
        requested = data.get('mode')
    if requested is None:
        requested = request.GET.get('mode') or (
            request.POST.get('mode') if request.method == 'POST' else None)
    if requested == 'team':
        pair = current_pair(request.user)
        if pair is not None:
            return 'team', pair
    return 'solo', None


def _hunt_progress(request, level, mode, pair):
    if mode == 'team':
        return _team_progress(pair, level)
    return _progress(request.user, level)


def _record_weekly_points(progress, earner, points):
    """Feed the weekly aggregates behind the buddy goal and rankings."""
    if points <= 0:
        return
    if progress.mode == 'team' and progress.team_pair_id:
        add_team_points(progress.team_pair, points)
    else:
        add_student_points(earner, points)


def _treasure_for(progress, slug):
    """The treasure dict the given stop awards in this player's hunt."""
    home = (progress.treasure_assignment or {}).get(slug, slug)
    return STOPS[_stop_index(home)]['treasure']


def _stop_index(slug):
    return STOP_SLUGS.index(slug) if slug in STOP_SLUGS else -1


def _stop_reachable(progress, slug):
    idx = _stop_index(slug)
    if idx < 0:
        return False
    done = set(progress.completed_stops or [])
    return all(STOP_SLUGS[i] in done for i in range(idx))


# ---------------------------------------------------------------------------
# Challenge builders. Each returns (public_payload, answer_index).
# ---------------------------------------------------------------------------

def _pick_target(pool, avoid):
    """Pick a pool item, preferring one whose id is not in ``avoid``.

    Falls back to the whole pool when every item was already served, so
    a hunt is always fully playable even with a tiny pool.
    """
    fresh = [p for p in pool if p['id'] not in avoid]
    return random.choice(fresh) if fresh else random.choice(pool)


def _fresh_first(items, avoid):
    """Shuffle items, keeping ones outside ``avoid`` ahead of the rest."""
    fresh = [p for p in items if p['id'] not in avoid]
    stale = [p for p in items if p['id'] in avoid]
    random.shuffle(fresh)
    random.shuffle(stale)
    return fresh + stale


def _vocab_pool(user, level):
    pool = []
    for v in _visible(Vocabulary.objects.exclude(word=''), user, level):
        meaning = (v.english_translation or v.meaning or '').strip()
        if meaning:
            pool.append({'id': f'vocab:{v.pk}', 'chars': v.word,
                         'bopomofo': pinyin_to_zhuyin(v.pinyin or ''),
                         'pinyin': v.pinyin or '', 'english': meaning,
                         'audio_url': v.audio_file.url if v.audio_file else ''})
    if len({p['english'] for p in pool}) >= 4:
        return pool
    return [dict(item, id=f"vocab:fb:{item['chars']}")
            for item in FALLBACK_VOCAB[level]]


def _build_vocab(user, level, avoid):
    pool = _vocab_pool(user, level)
    target = _pick_target(pool, avoid)
    others = _fresh_first(
        [p for p in pool if p['english'] != target['english']], avoid)
    distractors, seen = [], set()
    for other in others:
        if other['chars'] not in seen:
            seen.add(other['chars'])
            distractors.append(other)
        if len(distractors) == 3:
            break
    choices = [{'chars': c['chars'], 'bopomofo': c['bopomofo'], 'pinyin': c['pinyin']}
               for c in [target] + distractors]
    order = list(range(len(choices)))
    random.shuffle(order)
    shuffled = [choices[i] for i in order]
    payload = {'type': 'vocab', 'title': '🗺️ Vocabulary Hunt',
               'prompt': f"Which word means “{target['english']}”?",
               'audio_url': target.get('audio_url', ''), 'choices': shuffled}
    return payload, order.index(0), None, target['id']


def _build_pronunciation(user, level, avoid):
    pool = [p for p in _vocab_pool(user, level) if p['pinyin']]
    target = _pick_target(pool, avoid)
    variants, seen = [], {target['pinyin']}
    for _ in range(12):
        shifted = shift_tone(target['pinyin'])
        if shifted and shifted not in seen:
            seen.add(shifted)
            variants.append(shifted)
        if len(variants) == 3:
            break
    for other in random.sample(pool, min(len(pool), 6)):
        if len(variants) >= 3:
            break
        if other['pinyin'] not in seen:
            seen.add(other['pinyin'])
            variants.append(other['pinyin'])
    choices = [{'pinyin': p, 'bopomofo': pinyin_to_zhuyin(p)}
               for p in [target['pinyin']] + variants[:3]]
    order = list(range(len(choices)))
    random.shuffle(order)
    shuffled = [choices[i] for i in order]
    payload = {'type': 'pronunciation', 'title': '🔊 Pronunciation Challenge',
               'prompt': 'Choose the correct pronunciation for this word:',
               'word': {'chars': target['chars'], 'english': target['english']},
               'audio_url': target.get('audio_url', ''), 'choices': shuffled}
    return payload, order.index(0), None, target['id']


def _idiom_pool(user, level):
    pool = []
    for i in _visible(Idiom.objects.exclude(idiom=''), user, level):
        meaning = (i.english_translation or i.meaning or '').strip()
        if not meaning:
            continue
        story = ''
        if i.example_sentence:
            story = i.example_sentence.replace(i.idiom, '＿＿＿＿')
            if story == i.example_sentence:
                story = ''
        pool.append({'id': f'idiom:{i.pk}', 'chars': i.idiom,
                     'bopomofo': pinyin_to_zhuyin(i.pinyin or ''),
                     'pinyin': i.pinyin or '', 'meaning': meaning, 'story': story})
    if len(pool) >= 4:
        return pool
    return [dict(item, id=f"idiom:fb:{item['chars']}")
            for item in FALLBACK_IDIOMS[level]]


def _build_idiom(user, level, avoid):
    pool = _idiom_pool(user, level)
    target = _pick_target(pool, avoid)
    others = _fresh_first(
        [p for p in pool if p['chars'] != target['chars']], avoid)
    choices = [{'chars': c['chars']} for c in [target] + others[:3]]
    order = list(range(len(choices)))
    random.shuffle(order)
    shuffled = [choices[i] for i in order]
    payload = {'type': 'idiom', 'title': '🔍 Idiom Mystery',
               'story': target.get('story', ''),
               'clue': target['meaning'],
               'prompt': 'Which Chinese expression fits this mystery?',
               'choices': shuffled}
    reveal = {'chars': target['chars'], 'bopomofo': target['bopomofo'],
              'pinyin': target['pinyin'], 'meaning': target['meaning']}
    return payload, order.index(0), reveal, target['id']


def _build_conversation(level, stop_slug, avoid, served_ids):
    convs = CONVERSATIONS[level]
    ids = [f'conv:{i}' for i in range(len(convs))]
    fresh = [i for i, cid in enumerate(ids) if cid not in avoid]
    if fresh:
        idx = random.choice(fresh)
    elif len(convs) > 1:
        # Both dialogues were served before: at least alternate away
        # from the one served most recently in this hunt.
        recent = served_ids[-1] if served_ids else None
        idx = random.choice([i for i, cid in enumerate(ids) if cid != recent]
                            or list(range(len(convs))))
    else:
        idx = 0
    conv = convs[idx]
    distractors = list(conv['distractors'])
    random.shuffle(distractors)
    choices = [conv['answer']] + distractors
    order = list(range(len(choices)))
    random.shuffle(order)
    shuffled = [{'chars': c['chars'], 'bopomofo': c['bopomofo'], 'pinyin': c['pinyin']}
                for c in (choices[i] for i in order)]
    payload = {'type': 'conversation', 'title': '💬 Conversation Challenge',
               'setting': conv['setting'], 'lines': conv['lines'],
               'prompt': 'Choose the best response to continue the conversation:',
               'choices': shuffled}
    return payload, order.index(0), {'english': conv['answer']['english']}, ids[idx]


def _build_challenge(ctype, user, level, slug, avoid, served_ids):
    """Build one challenge; returns (payload, answer, reveal, served_id).

    ``avoid`` holds identifiers served in the previous hunt plus this
    hunt so far; builders prefer items outside it so a restarted hunt
    deals fresh questions, falling back to the full pool when needed.
    """
    if ctype == 'vocab':
        return _build_vocab(user, level, avoid)
    if ctype == 'pronunciation':
        return _build_pronunciation(user, level, avoid)
    if ctype == 'idiom':
        return _build_idiom(user, level, avoid)
    return _build_conversation(level, slug, avoid, served_ids)


def _session_key(level, slug, mode='solo'):
    if mode == 'team':
        return f'treasure_hunt:team:{level}:{slug}'
    return f'treasure_hunt:{level}:{slug}'


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

@login_required
@subscription_required
def treasure_hunt(request):
    current_level = getattr(request.user, 'learning_level', 'level1') or 'level1'
    if current_level not in LEVELS:
        current_level = 'level1'
    mode, pair = _mode_and_pair(request)
    context = {
        'hunt_level': current_level,
        'hunt_level_label': LEVELS[current_level],
        'hunt_levels': LEVELS,
        'hunt_mode': mode,
        'has_buddy': pair is not None or current_pair(request.user) is not None,
    }
    pair = pair or current_pair(request.user)
    if pair is not None:
        context['buddy_name'] = display_name(pair.other(request.user))
        context['pair_level'] = pair.level
        context['pair_level_label'] = LEVELS[pair.level]
    if mode == 'team' and pair is not None:
        context['hunt_level'] = pair.level
        context['hunt_level_label'] = LEVELS[pair.level]
    return render(request, 'student/treasure_hunt.html', context)


def _state_payload(user, level, mode='solo', pair=None):
    progress = _team_progress(pair, level) if mode == 'team' else _progress(user, level)
    done = list(progress.completed_stops or [])
    stops = []
    for idx, stop in enumerate(STOPS):
        status = 'completed' if stop['slug'] in done else (
            'current' if all(STOP_SLUGS[i] in done for i in range(idx)) else 'locked')
        stops.append({
            'slug': stop['slug'], 'icon': stop['icon'], 'name': stop['name'],
            'region': stop['region'], 'intro': stop['intro'], 'status': status,
            'treasure': {'icon': _treasure_for(progress, stop['slug'])['icon'],
                         'name': _treasure_for(progress, stop['slug'])['name'],
                         'culture_note': _treasure_for(progress, stop['slug'])['culture_note']}
            if status == 'completed' else None,
            'clue': stop['clue'] if status == 'completed' else None,
        })
    payload = {
        'level': level, 'level_label': LEVELS[level], 'stops': stops,
        'mode': mode,
        'score': progress.total_score,
        'treasures_collected': len(progress.treasures or []),
        'chest_unlocked': progress.chest_unlocked,
        'final_phrase': FINAL_PHRASE if progress.chest_unlocked else None,
        'chest_bonus': CHEST_BONUS,
    }
    if mode == 'team' and pair is not None:
        payload['buddy_name'] = display_name(pair.other(user))
    return payload


@login_required
@subscription_required
@require_GET
def treasure_hunt_state(request):
    mode, pair = _mode_and_pair(request)
    level = pair.level if mode == 'team' else _selected_level(request)
    return JsonResponse(_state_payload(request.user, level, mode, pair))


@login_required
@subscription_required
@require_GET
def treasure_hunt_challenges(request):
    mode, pair = _mode_and_pair(request)
    level = pair.level if mode == 'team' else _selected_level(request)
    slug = request.GET.get('stop', '')
    idx = _stop_index(slug)
    if idx < 0:
        return JsonResponse({'error': 'Unknown stop.'}, status=404)
    progress = _hunt_progress(request, level, mode, pair)
    if slug in (progress.completed_stops or []):
        return JsonResponse({'completed': True, 'stop': slug})
    if not _stop_reachable(progress, slug):
        return JsonResponse({'error': 'Finish the earlier stops first.'}, status=403)
    served = progress.served_items or {}
    last_served = progress.last_served_items or {}
    challenges, answers = [], {}
    for ctype in CHALLENGE_TYPES:
        avoid = set(last_served.get(ctype, [])) | set(served.get(ctype, []))
        payload, answer, reveal, served_id = _build_challenge(
            ctype, request.user, level, slug, avoid, served.get(ctype, []))
        cid = f'{slug}-{ctype}'
        payload['id'] = cid
        challenges.append(payload)
        answers[cid] = {'answer': answer, 'tries': 0, 'solved': False,
                        'type': ctype, 'reveal': reveal}
        if served_id and served_id not in served.setdefault(ctype, []):
            served[ctype].append(served_id)
    progress.served_items = served
    progress.save(update_fields=['served_items', 'updated_at'])
    request.session[_session_key(level, slug, mode)] = answers
    stop = STOPS[idx]
    return JsonResponse({
        'stop': slug, 'stop_name': stop['name'], 'intro': stop['intro'],
        'challenges': challenges,
    })


@login_required
@subscription_required
@require_POST
def treasure_hunt_answer(request):
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Bad request.'}, status=400)
    mode, pair = _mode_and_pair(request, data)
    if mode == 'team':
        level = pair.level
    else:
        level = data.get('level') if data.get('level') in LEVELS else _selected_level(request)
    slug = data.get('stop', '')
    cid = data.get('challenge_id', '')
    choice = data.get('choice')
    key = _session_key(level, slug, mode)
    answers = request.session.get(key)
    if not answers or cid not in answers:
        return JsonResponse({'error': 'This challenge set has expired — reload the stop.'}, status=409)
    entry = answers[cid]
    if entry['solved']:
        return JsonResponse({'correct': True, 'already_solved': True})
    if choice != entry['answer']:
        entry['tries'] += 1
        request.session[key] = answers
        request.session.modified = True
        return JsonResponse({'correct': False, 'tries': entry['tries']})
    entry['solved'] = True
    request.session[key] = answers
    request.session.modified = True

    progress = _hunt_progress(request, level, mode, pair)
    solved_map = progress.solved_challenges or {}
    paid_types = solved_map.get(slug, [])
    points = 0
    if entry['type'] not in paid_types:
        points = POINTS_FIRST_TRY if entry['tries'] == 0 else POINTS_LATER_TRY
        paid_types.append(entry['type'])
        solved_map[slug] = paid_types
        progress.solved_challenges = solved_map
        progress.total_score += points
        progress.save(update_fields=['solved_challenges', 'total_score', 'updated_at'])
        _record_weekly_points(progress, request.user, points)

    if mode == 'team':
        # Shared hunt: a challenge type solved by either buddy counts
        # for the team, so completion is judged on the shared record.
        solved_count = len(solved_map.get(slug, []))
    else:
        solved_count = sum(1 for e in answers.values() if e['solved'])
    result = {'correct': True, 'points': points, 'score': progress.total_score,
              'reveal': entry.get('reveal'),
              'solved_count': solved_count}
    if result['solved_count'] == len(CHALLENGE_TYPES):
        stop = STOPS[_stop_index(slug)]
        done = list(progress.completed_stops or [])
        if slug not in done:
            done.append(slug)
            progress.completed_stops = done
        treasures = list(progress.treasures or [])
        if slug not in treasures:
            treasures.append(slug)
            progress.treasures = treasures
        result['stop_completed'] = True
        treasure = _treasure_for(progress, slug)
        result['treasure'] = {'icon': treasure['icon'], 'name': treasure['name'],
                              'culture_note': treasure['culture_note']}
        result['clue'] = stop['clue']
        if all(s in done for s in STOP_SLUGS) and not progress.chest_unlocked:
            progress.chest_unlocked = True
            progress.chest_unlocked_at = timezone.now()
            progress.total_score += CHEST_BONUS
            _record_weekly_points(progress, request.user, CHEST_BONUS)
            result['chest_unlocked'] = True
            result['chest_bonus'] = CHEST_BONUS
            result['final_phrase'] = FINAL_PHRASE
        progress.save(update_fields=['completed_stops', 'treasures', 'chest_unlocked',
                                     'chest_unlocked_at', 'total_score', 'updated_at'])
        result['score'] = progress.total_score
        del request.session[key]
    return JsonResponse(result)


@login_required
@subscription_required
@require_POST
def treasure_hunt_reset(request):
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        data = {}
    mode, pair = _mode_and_pair(request, data)
    if mode == 'team':
        level = pair.level
    else:
        level = data.get('level') if data.get('level') in LEVELS else _selected_level(request)
    progress = _hunt_progress(request, level, mode, pair)
    # Restart in place: the hunt just played becomes the "last hunt", so
    # the next hunt's generation can avoid its questions, and the
    # treasures are shuffled to new stops for the new hunt.
    progress.last_served_items = progress.served_items or {}
    progress.served_items = {}
    progress.completed_stops = []
    progress.treasures = []
    progress.solved_challenges = {}
    progress.total_score = 0
    progress.chest_unlocked = False
    progress.chest_unlocked_at = None
    progress.treasure_assignment = _new_treasure_assignment()
    progress.save()
    for slug in STOP_SLUGS:
        request.session.pop(_session_key(level, slug, mode), None)
    return JsonResponse(_state_payload(request.user, level, mode, pair))
