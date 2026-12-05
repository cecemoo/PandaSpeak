"""Panda Teacher ANSWERS a lone meeting participant (Cece, 2026-12-05).

The timed solo prompts (meetings.solo_prompt_lines) only talk on a
clock, and they hold back while the student is speaking — so when
Cece tested live, alone in the room, unmuted and said hello, Panda
Teacher never responded: "Panda teacher supposed to respond after
Agustin spoke." She chose the full-conversation route: in solo mode
the room page records the student while they are Live and sends
each finished utterance here as an audio clip; this module
transcribes it on the server (OpenAI transcription API), writes
Panda Teacher's reply with the site's existing OpenAI integration
(the same key handling and Responses API as AI Conversation
Practice / the help assistant) and speaks it with the same server
TTS pipeline as the greeting (meeting_audio).

Why server transcription: the first build transcribed in the
browser with webkitSpeechRecognition, and it failed Cece's live
test a second time (2026-12-05, 7:30 PM meeting — lone student
Live, spoke, bubble never left the greeting). The room JS relied on
Chrome's speech service capturing a microphone the Jitsi iframe
already held via WebRTC; the resulting audio-capture / no-speech /
network errors were swallowed by an onerror handler that only
treated permission errors as fatal, and nothing in the page showed
whether the panda was listening at all. The capture-and-send
design (separate getUserMedia + MediaRecorder in the page, server
transcription here) shares the mic the way WebRTC expects, and
every failure is logged server-side so the next one is diagnosable.

Nothing is persisted: the audio, the transcript and the reply live
only in the request, plus the reply's mp3 in the meeting's existing
audio cache directory (kind 'reply-<hex>'), served by the gated
audio-file view like every other clip. Per-user, per-meeting
exchange limits (a cap and a minimum gap) are enforced through the
cache so a stuck client cannot loop the endpoint.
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

_SYSTEM_PROMPT = """You are Panda Teacher (熊貓老師), the warm panda host of a PandaSpeak live voice chat room for adult learners of Chinese. Right now exactly one student is in the room with you, talking to you by voice; their messages are transcripts of their speech.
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


# ---------------------------------------------------------------------------
# Transcription (the student's recorded voice -> text, server-side)
#
# The room page records the lone participant with a separate
# getUserMedia + MediaRecorder stream (the Web Speech API could not
# share the microphone with the Jitsi call — see the module
# docstring) and uploads each utterance; OpenAI's transcription API
# turns it into text here. Everything is logged (never the words
# themselves) so a silent room is diagnosable from the server logs.
# ---------------------------------------------------------------------------

MAX_AUDIO_BYTES = 10 * 1024 * 1024
_AUDIO_EXTENSIONS = {
    'audio/webm': 'webm',
    'audio/mp4': 'mp4',
    'audio/mpeg': 'mp3',
    'audio/ogg': 'ogg',
    'audio/wav': 'wav',
    'audio/x-wav': 'wav',
    'audio/flac': 'flac',
}

# Whisper-family models answer pure silence with stock phrases
# (subtitle credits, closing lines) instead of an empty transcript.
# A transcript that is nothing but one of these is room noise, not
# a student speaking: the panda stays quiet rather than answering
# nobody. Matched after punctuation is stripped. Credits markers
# count at any length; the closing-line phrases only count when
# they are (nearly) the whole transcript, so a real sentence that
# merely mentions subtitles is still answered.
_SILENCE_CREDIT_MARKERS = (
    '字幕由', '字幕提供', '翻譯字幕', 'amara', 'sous-titres',
    # Instruction-tuned transcription models can also "answer"
    # over silence with a cooperative sentence about the (former)
    # transcription prompt instead of transcribing; these phrases
    # only ever come from that echo, never from a student.
    '錄音或說話內容', '逐字記錄', '用繁體中文記錄',
)
_SILENCE_STOCK_PHRASES = (
    '字幕', '謝謝收看', '謝謝觀看', '感謝收看', '謝謝大家收看',
    '感謝大家收看', '謝謝你的收看', '謝謝您的收看', '請訂閱',
    '版權所有', '未完待續', '下集見',
)
_PUNCT_RE = re.compile(r'[\s。．.!！?？,，、；;：:…·~～\-—_「」『』（）()【】\[\]♪♫"\']+')


def audio_extension(filename, content_type):
    """A safe file extension for an uploaded utterance, or None
    when the type is not an audio type we can hand to the API."""
    name = (filename or '').rsplit('.', 1)
    if len(name) == 2 and name[1].lower() in (
            'webm', 'mp4', 'm4a', 'mp3', 'ogg', 'oga', 'wav', 'flac'):
        return name[1].lower()
    base_type = (content_type or '').split(';')[0].strip().lower()
    return _AUDIO_EXTENSIONS.get(base_type)


def is_silence_transcript(text):
    """True when a transcript holds no student words: empty, only
    punctuation, or one of the stock phrases transcription models
    hallucinate over silence."""
    cleaned = _PUNCT_RE.sub('', (text or '')).lower()
    if not cleaned:
        return True
    if any(marker in cleaned for marker in _SILENCE_CREDIT_MARKERS):
        return True
    for phrase in _SILENCE_STOCK_PHRASES:
        if cleaned == phrase:
            return True
        # The stock phrase plus a few polite characters around it
        # is still the stock phrase; a longer real sentence that
        # merely contains it is not.
        if len(cleaned) <= len(phrase) + 6 and (
                cleaned.startswith(phrase)
                or cleaned.endswith(phrase)):
            return True
    return False


def _transcription_models():
    primary = (os.getenv('OPENAI_TRANSCRIPTION_MODEL')
               or 'gpt-4o-mini-transcribe')
    models = [primary]
    if primary != 'whisper-1':
        models.append('whisper-1')
    return models


def transcribe_audio(audio_bytes, filename):
    """One utterance's audio -> the student's words in Traditional
    Chinese ('' when the clip holds nothing intelligible). Raises
    RuntimeError / requests.RequestException when the service
    cannot answer; the caller logs and reports a clean error."""
    last_error = None
    for model in _transcription_models():
        try:
            # No prompt: an instruction-style prompt makes
            # instruction-tuned transcription models ANSWER it over
            # silent audio ("Sure, send me the recording…") instead
            # of returning an empty transcript — observed live in
            # the EC2 end-to-end check, 2026-12-05. The language
            # hint is enough; _traditional() handles the script.
            response = requests.post(
                'https://api.openai.com/v1/audio/transcriptions',
                headers={'Authorization': 'Bearer {}'.format(_api_key())},
                files={'file': (filename, audio_bytes)},
                data={'model': model, 'language': 'zh',
                      'response_format': 'json'},
                timeout=60)
            if response.status_code == 400 and model != 'whisper-1':
                # The account may not have this model: fall through
                # to whisper-1 instead of failing the exchange.
                logger.warning(
                    'Transcription model %s rejected (HTTP 400); '
                    'falling back to whisper-1', model)
                last_error = RuntimeError(
                    'Transcription model {} rejected'.format(model))
                continue
            response.raise_for_status()
            text = response.json().get('text', '')
            return _traditional(str(text).strip())
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            logger.warning(
                'Transcription with model %s failed: %s', model, exc)
    raise RuntimeError(
        'Transcription failed with every model') from last_error


def make_reply_from_audio(meeting, user, audio_bytes, filename, history):
    """The full spoken exchange: transcribe the student's clip,
    then answer it. Returns the make_reply() dict plus
    'student_text' — or None when the clip held no words worth
    answering (silence / hallucinated credits), in which case the
    panda stays quiet and no exchange is counted by the caller."""
    text = transcribe_audio(audio_bytes, filename)
    if is_silence_transcript(text):
        logger.info(
            'Meeting %s reply: silent clip from user %s '
            '(transcript held no student words)', meeting.pk, user.pk)
        return None
    result = make_reply(meeting, user, text[:MAX_TEXT_CHARS], history)
    result['student_text'] = text[:MAX_TEXT_CHARS]
    return result
