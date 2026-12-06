"""Server-generated Mandarin voice for Panda Teacher meeting hosting.

Cece's live-trial report (2026-12-05): "the panda teacher Chinese
part didn't speak right." The room page was speaking through the
browser's speechSynthesis: it asked for lang zh-TW but only used a
Chinese voice when the device happened to have one installed AND the
voice list had already loaded (getVoices() is empty on first call on
many browsers). On devices without a Chinese voice the characters
were read by the default English voice — garbage pronunciation.

Fix: the panda's lines are narrated on the server with the same TTS
pipeline as the Panda Teacher video classes (OpenAI TTS primary —
its Mandarin instructions — with edge-tts as fallback, all under
hard timeouts), generated once per meeting, cached on disk under
MEDIA_ROOT/meeting_audio/<meeting-id>/, and played by the room page.
Generation is lazy: the first room entry starts it in a background
thread and the page shows a short "warming up her voice" state; every
later entry finds the clips ready. If generation fails, the page
falls back to speechSynthesis with an explicitly chosen Chinese
voice (see meeting_room.html).

The spoken script is exactly what the speech bubble shows:
meetings.greeting_lines() already reduces the topic to its Chinese
title for both, because topics are written for display with
BoPoMoFo / Pinyin / English glosses that no voice can read aloud.
"""
import logging
import os
import re
import threading
import time

import requests
from django.conf import settings

from . import meetings as meeting_helpers
from .ai_teacher import (
    EDGE_TTS_LINE_TIMEOUT,
    EDGE_TTS_TOTAL_TIMEOUT,
    OPENAI_TTS_LINE_TIMEOUT,
    _edge_tts_setup,
    _proxy_from_env,
    _run_with_timeout,
)
from .models import VirtualMeeting

logger = logging.getLogger(__name__)

AUDIO_KINDS = ('greeting-zh', 'greeting-en', 'closing-zh', 'closing-en')
GENERATING_FRESH_SECONDS = 180
FAILED_FRESH_SECONDS = 600


# ---------------------------------------------------------------------------
# Solo-companion clips: Panda Teacher keeps a lone participant company
# (Cece, 2026-12-05). The prompts themselves live in
# meetings.solo_prompt_lines(); here they get clip kinds of the form
# 'solo-<index>-<lang>', generated and cached exactly like the
# greeting/closing clips, in the same per-meeting directory.
# ---------------------------------------------------------------------------

def solo_kind(index, lang):
    return 'solo-{}-{}'.format(index, lang)


def solo_kinds(meeting):
    prompts = meeting_helpers.solo_prompt_lines(meeting)
    return [solo_kind(i, lang)
            for i in range(len(prompts)) for lang in ('zh', 'en')]


def all_kinds(meeting):
    """Every clip kind the room may ask for: the four host clips,
    the solo-companion set and the sparkle set."""
    return (list(AUDIO_KINDS) + solo_kinds(meeting)
            + sparkle_kinds(meeting))


# Solo-conversation reply clips (meeting_reply.py): Panda Teacher's
# spoken answers to a lone participant are generated per exchange,
# so their kinds cannot be enumerated ahead of time. The strict
# shape (the prefix plus 16 hex chars, exactly what the reply flow
# mints) keeps the audio-file view safe against path tricks while
# letting it serve them from the same per-meeting directory.
REPLY_KIND_RE = re.compile(r'^reply-[0-9a-f]{16}$')


def is_valid_kind(meeting, kind):
    if kind in all_kinds(meeting):
        return True
    return bool(REPLY_KIND_RE.match(kind or ''))


def solo_payload(meeting):
    """The solo prompts as the room page consumes them: bubble text
    plus the clip kinds to play for each line."""
    return [
        {'zh': prompt['zh'], 'en': prompt['en'],
         'zh_kind': solo_kind(i, 'zh'), 'en_kind': solo_kind(i, 'en')}
        for i, prompt in enumerate(
            meeting_helpers.solo_prompt_lines(meeting))]


# ---------------------------------------------------------------------------
# Sparkle clips: the lively nudges for a solo conversation that has
# already started (meetings.sparkle_prompt_lines). Same treatment as
# the solo-companion set — kinds 'sparkle-<index>-<lang>', generated
# and cached in the same per-meeting directory, best-effort.
# ---------------------------------------------------------------------------

def sparkle_kind(index, lang):
    return 'sparkle-{}-{}'.format(index, lang)


def sparkle_kinds(meeting):
    prompts = meeting_helpers.sparkle_prompt_lines(meeting)
    return [sparkle_kind(i, lang)
            for i in range(len(prompts)) for lang in ('zh', 'en')]


def sparkle_payload(meeting):
    """The sparkle prompts as the room page consumes them: bubble
    text plus the clip kinds to play for each line."""
    return [
        {'zh': prompt['zh'], 'en': prompt['en'],
         'zh_kind': sparkle_kind(i, 'zh'),
         'en_kind': sparkle_kind(i, 'en')}
        for i, prompt in enumerate(
            meeting_helpers.sparkle_prompt_lines(meeting))]

_locks = {}
_locks_guard = threading.Lock()

MANDARIN_INSTRUCTIONS = (
    'Read the supplied Chinese text verbatim in Standard Mandarin '
    'Chinese (Putonghua / 標準國語) pronunciation, in a warm, friendly '
    'teaching voice. The language is Mandarin Chinese, not Cantonese. '
    'Do not translate, paraphrase, add, omit, or explain any words.'
)
ENGLISH_INSTRUCTIONS = (
    'Read the supplied English text verbatim in a warm, friendly '
    'teaching voice. Do not add, omit, translate, or explain any words.'
)
EDGE_VOICES = {'zh': 'zh-TW-HsiaoChenNeural', 'en': 'en-US-JennyNeural'}


def audio_dir(meeting):
    return os.path.join(
        str(settings.MEDIA_ROOT), 'meeting_audio', str(meeting.pk))


def audio_path(meeting, kind):
    return os.path.join(audio_dir(meeting), '{}.mp3'.format(kind))


def _marker_path(meeting, name):
    return os.path.join(audio_dir(meeting), name)


def _marker_fresh(meeting, name, fresh_seconds):
    try:
        return time.time() - os.path.getmtime(
            _marker_path(meeting, name)) < fresh_seconds
    except OSError:
        return False


def audio_file_exists(meeting, kind):
    path = audio_path(meeting, kind)
    return os.path.isfile(path) and os.path.getsize(path) > 0


def audio_ready(meeting):
    return all(
        os.path.isfile(audio_path(meeting, kind))
        and os.path.getsize(audio_path(meeting, kind)) > 0
        for kind in AUDIO_KINDS)


def solo_audio_ready(meeting):
    return all(
        os.path.isfile(audio_path(meeting, kind))
        and os.path.getsize(audio_path(meeting, kind)) > 0
        for kind in solo_kinds(meeting))


def sparkle_audio_ready(meeting):
    return all(
        os.path.isfile(audio_path(meeting, kind))
        and os.path.getsize(audio_path(meeting, kind)) > 0
        for kind in sparkle_kinds(meeting))


def audio_state(meeting):
    """'ready' | 'failed' | 'pending' for the room page."""
    if audio_ready(meeting):
        return 'ready'
    if _marker_fresh(meeting, '.failed', FAILED_FRESH_SECONDS):
        return 'failed'
    return 'pending'


def _lock_for(meeting_id):
    with _locks_guard:
        return _locks.setdefault(meeting_id, threading.Lock())


# ---------------------------------------------------------------------------
# Synthesis (mirrors ai_teacher.synthesize_lines' backend order/timeouts)
# ---------------------------------------------------------------------------

def _openai_say(text, lang, out_path):
    key = os.environ.get('OPENAI_API_KEY', '')
    if not key:
        raise RuntimeError('OPENAI_API_KEY is not configured')
    model = os.environ.get('OPENAI_AI_TTS_MODEL', 'gpt-4o-mini-tts')
    instructions = (MANDARIN_INSTRUCTIONS if lang == 'zh'
                    else ENGLISH_INSTRUCTIONS)
    resp = requests.post(
        'https://api.openai.com/v1/audio/speech',
        headers={'Authorization': 'Bearer {}'.format(key),
                 'Content-Type': 'application/json'},
        json={'model': model, 'voice': 'coral', 'input': text,
              'instructions': instructions, 'response_format': 'mp3'},
        timeout=OPENAI_TTS_LINE_TIMEOUT)
    if resp.status_code != 200:
        detail = resp.content.decode('utf-8', 'replace').strip()[:300]
        raise RuntimeError('OpenAI TTS HTTP {}: {}'.format(
            resp.status_code, detail or resp.reason))
    with open(out_path, 'wb') as fh:
        fh.write(resp.content)


async def _edge_say_async(text, lang, out_path):
    import asyncio

    import edge_tts
    _edge_tts_setup()
    comm = edge_tts.Communicate(
        text, EDGE_VOICES[lang], proxy=_proxy_from_env(),
        connect_timeout=15, receive_timeout=30)
    await asyncio.wait_for(comm.save(out_path), timeout=EDGE_TTS_LINE_TIMEOUT)


def _edge_say(text, lang, out_path):
    import asyncio
    _run_with_timeout(
        lambda: asyncio.run(_edge_say_async(text, lang, out_path)),
        EDGE_TTS_TOTAL_TIMEOUT, 'edge-tts')


def synthesize_speech(text, lang, out_path):
    """Narrate one line to ``out_path`` (mp3). OpenAI TTS first when
    configured, edge-tts otherwise; the other backend is the fallback.
    Raises RuntimeError when every backend fails."""
    if os.environ.get('OPENAI_API_KEY'):
        backends = [('openai', _openai_say), ('edge-tts', _edge_say)]
    else:
        backends = [('edge-tts', _edge_say), ('openai', _openai_say)]
    errors = []
    for name, backend in backends:
        try:
            backend(text, lang, out_path)
            if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                return
            raise RuntimeError('{} produced no audio'.format(name))
        except Exception as exc:
            logger.warning('Meeting TTS backend %s failed: %s', name, exc)
            errors.append('{}: {}'.format(name, exc))
    raise RuntimeError(
        'All TTS backends failed ({})'.format('; '.join(errors)))


# ---------------------------------------------------------------------------
# Generation (lazy, cached, once per meeting)
# ---------------------------------------------------------------------------

def _lines_for(meeting):
    greeting = meeting_helpers.greeting_lines(meeting)
    closing = meeting_helpers.closing_lines()
    return {
        'greeting-zh': (greeting['zh'], 'zh'),
        'greeting-en': (greeting['en'], 'en'),
        'closing-zh': (closing['zh'], 'zh'),
        'closing-en': (closing['en'], 'en'),
    }


def _solo_lines_for(meeting):
    lines = {}
    for i, prompt in enumerate(meeting_helpers.solo_prompt_lines(meeting)):
        lines[solo_kind(i, 'zh')] = (prompt['zh'], 'zh')
        lines[solo_kind(i, 'en')] = (prompt['en'], 'en')
    return lines


def _sparkle_lines_for(meeting):
    lines = {}
    for i, prompt in enumerate(
            meeting_helpers.sparkle_prompt_lines(meeting)):
        lines[sparkle_kind(i, 'zh')] = (prompt['zh'], 'zh')
        lines[sparkle_kind(i, 'en')] = (prompt['en'], 'en')
    return lines


def _write_clip(meeting, kind, text, lang):
    path = audio_path(meeting, kind)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return
    tmp_path = '{}.tmp-{}'.format(path, threading.get_ident())
    synthesize_speech(text, lang, tmp_path)
    os.replace(tmp_path, path)


def generate_audio_files(meeting):
    """Generate (or top up) the meeting's clips synchronously: the
    four host clips first, then the solo-companion and sparkle
    sets. Writes via temp files + rename so a clip is never served
    half-written. Raises if a host clip cannot be produced; solo
    and sparkle clips are best-effort (a missing one just means
    that prompt shows as bubble text without audio) so a failure
    there never marks the meeting's voice as failed."""
    os.makedirs(audio_dir(meeting), exist_ok=True)
    for kind, (text, lang) in _lines_for(meeting).items():
        _write_clip(meeting, kind, text, lang)
    for kind, (text, lang) in _solo_lines_for(meeting).items():
        try:
            _write_clip(meeting, kind, text, lang)
        except Exception:
            logger.warning(
                'Meeting %s solo clip %s could not be generated',
                meeting.pk, kind, exc_info=True)
    for kind, (text, lang) in _sparkle_lines_for(meeting).items():
        try:
            _write_clip(meeting, kind, text, lang)
        except Exception:
            logger.warning(
                'Meeting %s sparkle clip %s could not be generated',
                meeting.pk, kind, exc_info=True)


def _generate_in_background(meeting_id):
    try:
        meeting = VirtualMeeting.objects.get(pk=meeting_id)
        generate_audio_files(meeting)
        for name in ('.generating', '.failed'):
            try:
                os.remove(_marker_path(meeting, name))
            except OSError:
                pass
    except Exception:
        logger.exception('Meeting %s voice generation failed', meeting_id)
        try:
            meeting = VirtualMeeting.objects.get(pk=meeting_id)
            os.makedirs(audio_dir(meeting), exist_ok=True)
            with open(_marker_path(meeting, '.failed'), 'w') as fh:
                fh.write(str(time.time()))
            try:
                os.remove(_marker_path(meeting, '.generating'))
            except OSError:
                pass
        except Exception:
            pass


def ensure_audio(meeting):
    """Kick off generation if needed; returns the current state.
    Safe to call on every room view and status poll.

    The returned state tracks the four host clips (they gate the
    Join button). The solo-companion and sparkle clips ride along
    in the same background pass; if the host clips are ready but
    some of those clips are missing, a top-up pass is kicked off
    while the state still reports 'ready'."""
    state = audio_state(meeting)
    if state == 'failed':
        return state
    if (state == 'ready' and solo_audio_ready(meeting)
            and sparkle_audio_ready(meeting)):
        return 'ready'
    if _marker_fresh(meeting, '.generating', GENERATING_FRESH_SECONDS):
        return state
    lock = _lock_for(meeting.pk)
    if not lock.acquire(blocking=False):
        return state
    try:
        # Re-check inside the lock: another thread may have finished.
        if (audio_ready(meeting) and solo_audio_ready(meeting)
                and sparkle_audio_ready(meeting)):
            return 'ready'
        os.makedirs(audio_dir(meeting), exist_ok=True)
        with open(_marker_path(meeting, '.generating'), 'w') as fh:
            fh.write(str(time.time()))
        thread = threading.Thread(
            target=_generate_in_background, args=(meeting.pk,),
            daemon=True)
        thread.start()
        return state
    finally:
        lock.release()
