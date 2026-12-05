"""Panda Teacher ANSWERS a lone meeting participant (Cece, 2026-12-05).

The timed solo prompts (meetings.solo_prompt_lines) only talk on a
clock, and they hold back while the student is speaking — so when
Cece tested live, alone in the room, unmuted and said hello, Panda
Teacher never responded: "Panda teacher supposed to respond after
Agustin spoke." She chose the full-conversation route: in solo mode
the room page transcribes the student with the browser's speech
recognition (zh-TW) and sends each finished utterance here; this
module writes Panda Teacher's reply with the site's existing OpenAI
integration (the same key handling and Responses API as AI
Conversation Practice / the help assistant) and speaks it with the
same server TTS pipeline as the greeting (meeting_audio).

Nothing is persisted: the transcript and the reply live only in the
request, plus the reply's mp3 in the meeting's existing audio cache
directory (kind 'reply-<hex>'), served by the gated audio-file view
like every other clip. Per-user, per-meeting exchange limits (a cap
and a minimum gap) are enforced through the cache so a stuck client
cannot loop the endpoint.
"""
import json
import logging
import os
import re
import time
import uuid

import requests
from django.core.cache import cache
from django.urls import reverse

from . import meeting_audio
from . import meetings as meeting_helpers
from .ai_conversation_views import LEVEL_GUIDANCE, _api_key, _student_level, _traditional

logger = logging.getLogger(__name__)

MAX_EXCHANGES_PER_MEETING = 30
MIN_GAP_SECONDS = 3
MAX_TEXT_CHARS = 500
MAX_HISTORY_ITEMS = 6
MAX_HISTORY_CHARS = 500
_LIMIT_TTL_SECONDS = 60 * 60 * 3

_SYSTEM_PROMPT = """You are Panda Teacher (熊貓老師), the warm panda host of a PandaSpeak live voice chat room for adult learners of Chinese. Right now exactly one student is in the room with you, talking to you by voice; their messages are speech-recognition transcripts.
The learner is PandaSpeak Level {level}. {guidance}
Today's meeting topic is 「{topic}」 — tie your replies to it where natural, but always respond to what the student actually said first.
Rules:
- ALWAYS acknowledge what the student actually said: answer their greeting with a greeting, answer their question, react to their news. Never ignore their words and jump to a generic prompt.
- Reply in Traditional Chinese only in the "zh" field — short: 1 to 3 sentences, warm and encouraging, natural modern Standard Mandarin (標準國語). No BoPoMoFo, no Pinyin, no English in "zh" (it is read aloud by your voice).
- End with encouragement or ONE gentle follow-up question that keeps the student talking.
- Write every Chinese character in Traditional Chinese. Never output Simplified Chinese. Use「哪裡」not「哪兒」,「這裡」not「這兒」.
- In the "en" field give ONE short line of English: a plain gloss of your Chinese reply for the on-screen bubble.
- Output ONLY a JSON object of the form {{"zh": "...", "en": "..."}} — no markdown, no code fences, no extra text."""


# ---------------------------------------------------------------------------
# Limits (per user, per meeting; cache-backed, nothing in the DB)
# ---------------------------------------------------------------------------

def _limit_key(meeting, user):
    return 'meeting_reply:{}:{}'.format(meeting.pk, user.pk)


def _limit_state(meeting, user):
    return cache.get(_limit_key(meeting, user)) or {'count': 0, 'last': 0.0}


def limit_error(meeting, user):
    """None when another exchange is allowed, else a short reason:
    'cap' (the per-meeting exchange cap is used up) or 'gap' (the
    previous exchange finished too recently)."""
    state = _limit_state(meeting, user)
    if state['count'] >= MAX_EXCHANGES_PER_MEETING:
        return 'cap'
    if time.time() - state['last'] < MIN_GAP_SECONDS:
        return 'gap'
    return None


def record_exchange(meeting, user):
    state = _limit_state(meeting, user)
    state['count'] += 1
    state['last'] = time.time()
    cache.set(_limit_key(meeting, user), state, _LIMIT_TTL_SECONDS)


# ---------------------------------------------------------------------------
# Reply generation (the site's OpenAI integration, one round trip)
# ---------------------------------------------------------------------------

def sanitize_history(raw):
    """The client's rolling history -> safe Responses-API messages."""
    safe = []
    if isinstance(raw, list):
        for item in raw[-MAX_HISTORY_ITEMS:]:
            if not isinstance(item, dict):
                continue
            role = item.get('role')
            content = str(item.get('content', '')).strip()
            if role in ('user', 'assistant') and content:
                safe.append({'role': role,
                             'content': _traditional(content)
                             [:MAX_HISTORY_CHARS]})
    return safe


def _system_prompt(meeting, user):
    level = _student_level(user)
    return _SYSTEM_PROMPT.format(
        level=level, guidance=LEVEL_GUIDANCE[level],
        topic=meeting_helpers.spoken_topic(meeting.topic))


def _extract_reply(text):
    """Pull the {'zh': ..., 'en': ...} object out of the model text."""
    cleaned = (text or '').strip()
    if cleaned.startswith('```'):
        cleaned = re.sub(r'^```[a-zA-Z]*\s*', '', cleaned)
        cleaned = re.sub(r'\s*```$', '', cleaned)
    start, end = cleaned.find('{'), cleaned.rfind('}')
    if start >= 0 and end > start:
        cleaned = cleaned[start:end + 1]
    data = json.loads(cleaned)
    zh = _traditional(str(data.get('zh', '')).strip())
    en = str(data.get('en', '')).strip()
    if not zh:
        raise RuntimeError('The AI service returned an empty reply.')
    return zh, en


def generate_reply_text(meeting, user, text, history):
    """One OpenAI round trip -> (zh, en). Raises RuntimeError /
    requests.RequestException when the service cannot answer."""
    model = (os.getenv('OPENAI_MEETING_REPLY_MODEL')
             or os.getenv('OPENAI_AI_CONVERSATION_MODEL', 'gpt-5.6-luna'))
    messages = sanitize_history(history)
    messages.append({'role': 'user', 'content': text})
    payload = {
        'model': model,
        'input': [{'role': 'system',
                   'content': _system_prompt(meeting, user)}] + messages,
        'max_output_tokens': 300,
    }
    response = requests.post(
        'https://api.openai.com/v1/responses',
        headers={'Authorization': 'Bearer {}'.format(_api_key()),
                 'Content-Type': 'application/json'},
        json=payload, timeout=30)
    response.raise_for_status()
    data = response.json()
    text_out = data.get('output_text', '').strip()
    if not text_out:
        parts = []
        for item in data.get('output', []):
            for content in item.get('content', []):
                if (content.get('type') == 'output_text'
                        and content.get('text')):
                    parts.append(content['text'])
        text_out = '\n'.join(parts).strip()
    if not text_out:
        raise RuntimeError('The AI service returned an empty response.')
    return _extract_reply(text_out)


def make_reply(meeting, user, text, history):
    """The full exchange: reply text + Panda Teacher's voice clip.

    Returns {'zh', 'en', 'audio_url'}. The voice is best-effort —
    if TTS fails the text still goes back (audio_url '') and the
    bubble shows it silently; the room never errors over a voice
    failure."""
    zh, en = generate_reply_text(meeting, user, text, history)
    audio_url = ''
    kind = 'reply-{}'.format(uuid.uuid4().hex[:16])
    try:
        os.makedirs(meeting_audio.audio_dir(meeting), exist_ok=True)
        path = meeting_audio.audio_path(meeting, kind)
        tmp_path = '{}.tmp-{}'.format(path, uuid.uuid4().hex[:8])
        meeting_audio.synthesize_speech(zh, 'zh', tmp_path)
        os.replace(tmp_path, path)
        audio_url = reverse('meeting_audio_file', args=[meeting.pk, kind])
    except Exception:
        logger.warning(
            'Meeting %s reply voice could not be generated',
            meeting.pk, exc_info=True)
    return {'zh': zh, 'en': en, 'audio_url': audio_url}
