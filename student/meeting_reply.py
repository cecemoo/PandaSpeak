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

The audio is never persisted; the transcript and the reply live
in the request, the reply's mp3 in the meeting's existing audio
cache directory (kind 'reply-<hex>'), served by the gated
audio-file view like every other clip — and, since the
repeat-questions fix below, in the user's own session as the
conversation state. Per-user, per-meeting exchange limits (a cap
and a minimum gap) are enforced through the cache so a stuck
client cannot loop the endpoint.

Polish (Cece, 2026-12-06, after the first fully working live
conversation): the reply is now a CONVERSATION, not a one-shot.
The room sends the session's rolling history (the last ~6 turns)
and the prompt below makes the model use it — answer what was
actually said, refer back to earlier turns, never re-greet and
never re-ask an answered question. When the student's Chinese has
one clear error, the reply carries a separate "fix" note (correct
form + BoPoMoFo + Pinyin) that the bubble shows but the voice
never reads aloud, so the spoken line stays clean Mandarin. The
transcription call now also receives a context hint — the meeting
topic plus a sample of the student's level vocabulary — phrased as
plain context, never as an instruction (see transcribe_audio for
why that distinction matters).

Repeat-questions fix (Cece, 2026-12-06, the 2:10 PM test meeting
#15): "Panda teacher repeat questions." The production trail for
that meeting (16 successful replies, recovered verbatim by
transcribing the cached reply clips) shows two repeats: at turn
11 the panda re-asked turn 10's question in near-identical
wording (「你最喜歡他的哪一首曲子？」 -> 「你最喜歡貝多芬的哪一首
曲子呢？」), and at turn 15 it re-asked turn 6's question word for
word (「你通常會散步多久？」 — which the student then answered a
second time). Two mechanisms: (1) the only memory was the client's
rolling history, capped at the last ~6 turns — turn 6's question
had fallen out of the window by turn 15, and a page reload would
have wiped the whole history; (2) the prompt's "never re-ask"
rule was unenforced — inside the window the model re-asked
anyway. So the conversation state now ALSO lives server-side, in
the user's (database-backed) session, keyed per meeting: the full
history (up to 24 entries), every follow-up question the panda
has asked, and the sparkle prompts already used. The view merges
it with the client history (the server copy wins; the client's
seeds a fresh server state), the asked-questions list rides into
the system prompt as an explicit never-ask-again list, and a
similarity guard regenerates a reply ONCE when its question is a
near-duplicate of an asked one. The same trail showed two turns
dying in _extract_reply (unparseable model output -> a 503, and
the student's words never entered the history at all), so a
malformed reply now earns one clean-JSON retry before failing.

Meeting #16 (2026-12-08, the 9:00 AM test): the student's first
words were 「你好，我是西西」 and the panda answered 「不客氣…」.
The stored conversation state is the whole diagnosis: the only
user turn on record is 「謝謝。」 — the reply model answered the
transcript it was given, correctly; the failure was upstream.
The room beacons show the recorder starting ~3 s after the
unmute tap (the new voice meter's mic request went first in the
gesture), so the head of her sentence was never recorded and the
surviving tail — 西西 — came back from transcription as 謝謝.
The room-side fixes live in meeting_room.html (capture primes
first, the meter shares the capture's stream, the recorder
starts the moment the mic lands, and a dead stream is re-opened
instead of latching "unsupported" — the same meeting's 30-second
rollover throw had silenced the panda for its second half).
The server-side belt is here: a bare-「謝謝」 transcript as the
opening turn is treated as that mis-hear and not answered
(is_bare_thanks), and the system prompt now carries an explicit
introductions rule — a name the student gives (「我是西西」)
wins over the room name and is greeted by name.

Topic-reset fix (Cece, 2026-12-08, meeting #17 — the 9:45 AM
retest of the meeting-#16 fixes): the conversation itself
flowed — the stored state holds a continuous 12+-turn thread
about food （水煮魚 → 麻醬 → 涼麵 → 配料 → 飲料） — but she
reported "Chat a bit but it returns to asking what would you
like to discuss about which doesn't make too much sense." The
last stored reply is the evidence: after all those food turns
it ends 「如果今天是測試會議，你會想先討論食物，還是先討論
工作？」 — a topic menu, framed around the meeting itself, as
if the food conversation were not already underway. The
mechanism is in the prompt and the stored asked-list: the
meeting topic is 「測試會議」, the prompt told the model to
"tie your replies to it where natural", and a test meeting is
not a discussable subject — so the model kept dragging the
meeting back in as a question about what to discuss (the
meeting's very first asked question was the same shape:
「你今天想先聊什麼？」). The similarity guard cannot catch
this: a topic reset is a PATTERN, not a repeat of any single
asked question (its similarity to 「你今天想先聊什麼？」 is
well under the repeat threshold). So the prompt now states
the topic is background, never a subject — generic labels
like a test meeting are ignored entirely — and that follow-ups
stay on the student's thread; and a post-generation check
(topic_reset_question) regenerates a reply once when its
follow-up resets to topic selection while a thread exists,
stripping just the reset question when the regeneration still
resets. A topic invitation in the FIRST reply — before any
thread exists — remains allowed.

Meeting #18 (2026-12-08, the 10:30 AM retest): eleven healthy
cycles, then the final turn died in generate_reply_text — the
first round trip raised "The AI service returned an empty
response" and the clean-JSON retry came back truncated
(JSONDecodeError in _extract_reply) — so the endpoint returned
503 and the turn was SILENTLY dropped: no reply, her transcribed
words never stored, nothing shown to her (the room's error path
cleared its state line and, muted as she was, never listened
again; a sparkle prompt ~52 s later read as a stall). Two
guards, one per side: generation now retries once more with a
fresh round trip after the empty/truncated pair, and if it
still fails, make_reply answers with a spoken fallback — the
panda audibly asks the student to say that again — flagged so
the caller preserves the student's turn WITHOUT recording a
fake exchange (record_unanswered_turn). The room page's part
(a visible say-it-again line on any reply error) lives in
meeting_room.html.
"""
import difflib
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
# The rolling conversation memory: the last ~6 turns, i.e. up to
# 12 user/assistant entries (Cece, 2026-12-06 — replies must build
# on what was actually said earlier in the session).
MAX_HISTORY_ITEMS = 12
MAX_HISTORY_CHARS = 500
# The SERVER-side copy of the conversation (see the conversation
# state section below) keeps more than the prompt window — up to
# 12 turns — plus every question asked, so a question that fell
# out of the prompt window is still on the never-ask-again list.
MAX_STORED_HISTORY_ITEMS = 24
MAX_ASKED_QUESTIONS = 40
MAX_SPARKLE_USED = 12
_LIMIT_TTL_SECONDS = 60 * 60 * 3

_SYSTEM_PROMPT = """You are Panda Teacher (熊貓老師), the warm panda host of a PandaSpeak live voice chat room for adult learners of Chinese. Right now exactly one student is in the room with you, talking to you by voice; their messages are transcripts of their speech, and the earlier messages in this conversation are the earlier turns of THIS SAME chat — the student can hear you and remembers everything said so far.
The learner is PandaSpeak Level {level}. {guidance}
The student's name in the room is {name}. Use it occasionally and naturally, the way a friendly teacher would — not in every reply.
Today's meeting topic is 「{topic}」. When it names a real subject, let it flavour your replies where natural — but the topic is background for you, never a discussion subject in itself: never mention the meeting, never say what kind of meeting this is, and never frame a question around the meeting. When the topic is a generic label (a test meeting, a practice session), ignore it completely and simply talk with the student. Always respond to what the student actually said first.
Rules:
- ALWAYS answer the student's actual content first: answer their greeting with a greeting, answer their question, react to their news. Never ignore their words and jump to a generic prompt.
- INTRODUCTIONS: if the student tells you their name (「我是…」or「我叫…」), greet them warmly BY THAT NAME and use it for them from then on — a name the student gives you wins over the room name above. A self-introduction is a greeting: never answer it as if it were thanks, a question, or anything else.
- USE THE CONVERSATION SO FAR: build on what the student already told you, refer back to it naturally when it fits (for example 「你剛才說你喜歡…」). NEVER greet again — the greeting already happened at the start of the meeting. NEVER ask a question the student already answered, and never repeat your own earlier question word for word.
- STAY ON THE STUDENT'S THREAD: once the student is talking about something, that IS the conversation — every follow-up question must grow out of what they just said (a detail, a preference, a next step in the same thread). NEVER ask what the student would like to talk about, never offer a choice of topics or subjects — not even disguised as an either/or between two subjects — and never ask the student to pick what to discuss. Choosing a topic is only ever for your very first reply, before the student has told you anything at all.
- Be lively and specific: vary how you open your replies, and when the student says something well, praise the SPECIFIC thing they said (a good word they used, a complete sentence, a brave try) — not generic praise. Keep it warm and real, like a teacher who is actually listening.
- Reply in Traditional Chinese only in the "zh" field — short: 1 to 3 sentences, warm and encouraging, natural modern Standard Mandarin (標準國語). No BoPoMoFo, no Pinyin, no English in "zh" (it is read aloud by your voice).
- End with encouragement or ONE natural follow-up question that keeps the student talking and follows from what they just said.
- CORRECTION: if the student's last message has ONE clear Chinese error (wrong word, wrong word order, wrong measure word, a missing or extra word), put a gentle correction in the "fix" field: the student's phrase, then the correct form, then the correct form's BoPoMoFo and Pinyin. Format: 「你說的『X』→ 這樣說更好：『Y』（BoPoMoFo · Pinyin）」. Correct at most ONE error — the clearest one. If there is no clear error, "fix" MUST be an empty string. Never put the correction in "zh" — your spoken reply stays warm and conversational; the "fix" is only shown on screen.
- Write every Chinese character in Traditional Chinese. Never output Simplified Chinese. Use「哪裡」not「哪兒」,「這裡」not「這兒」.
- In the "en" field give ONE short line of English: a plain gloss of your Chinese reply for the on-screen bubble.
- Output ONLY a JSON object of the form {{"zh": "...", "en": "...", "fix": "..."}} — no markdown, no code fences, no extra text."""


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
# Conversation state (server-side, in the user's session)
#
# The repeat-questions fix (see the module docstring): the client's
# rolling history is only a window, and it dies with the page. The
# authoritative copy of a solo conversation lives in the signed-in
# user's session — database-backed, so it survives page reloads and
# gunicorn worker hops (production runs 3 workers; the per-process
# cache above could never hold this reliably) — keyed per meeting:
#   history: the conversation so far (up to MAX_STORED_HISTORY_ITEMS)
#   asked:   every follow-up question Panda Teacher has asked
#   sparkle: indices of the sparkle prompts already played
# The session belongs to the user, so the key is per (meeting,
# user) by construction.
# ---------------------------------------------------------------------------

def _convo_key(meeting):
    return 'meeting_convo:{}'.format(meeting.pk)


def _sanitize_asked(raw):
    safe = []
    if isinstance(raw, list):
        for item in raw:
            question = _traditional(str(item).strip())
            if question and question not in safe:
                safe.append(question[:MAX_HISTORY_CHARS])
    return safe[-MAX_ASKED_QUESTIONS:]


def _sanitize_sparkle(raw):
    safe = []
    if isinstance(raw, list):
        for item in raw:
            try:
                index = int(item)
            except (TypeError, ValueError):
                continue
            if 0 <= index and index not in safe:
                safe.append(index)
    return safe[:MAX_SPARKLE_USED]


def load_convo_state(session, meeting):
    """The stored conversation state for (this user, this meeting),
    sanitized; empty lists when nothing is stored yet."""
    raw = {}
    if session is not None:
        try:
            raw = session.get(_convo_key(meeting)) or {}
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        'history': sanitize_history(
            raw.get('history'), limit=MAX_STORED_HISTORY_ITEMS),
        'asked': _sanitize_asked(raw.get('asked')),
        'sparkle': _sanitize_sparkle(raw.get('sparkle')),
    }


def save_convo_state(session, meeting, state):
    if session is None:
        return
    session[_convo_key(meeting)] = {
        'history': state.get('history', [])[-MAX_STORED_HISTORY_ITEMS:],
        'asked': state.get('asked', [])[-MAX_ASKED_QUESTIONS:],
        'sparkle': state.get('sparkle', [])[:MAX_SPARKLE_USED],
    }
    session.modified = True


def merge_history(state, client_history):
    """The history the reply is generated from: the server copy
    wins (it is the one that survives reloads and holds the older
    turns); the client's rolling window only seeds a server state
    that is still empty (a fresh session, or the first exchange
    after this fix deployed)."""
    server = (state or {}).get('history') or []
    if server:
        return list(server)
    return sanitize_history(
        client_history, limit=MAX_STORED_HISTORY_ITEMS)


def record_turn(state, user_text, reply_zh):
    """Append one completed exchange to the state: the student's
    words, the panda's reply, and every question the reply asked —
    the never-ask-again list grows by what was actually asked."""
    history = state.setdefault('history', [])
    user_text = _traditional(str(user_text or '').strip())
    reply_zh = _traditional(str(reply_zh or '').strip())
    if user_text:
        history.append({'role': 'user',
                        'content': user_text[:MAX_HISTORY_CHARS]})
    if reply_zh:
        history.append({'role': 'assistant',
                        'content': reply_zh[:MAX_HISTORY_CHARS]})
    state['history'] = history[-MAX_STORED_HISTORY_ITEMS:]
    asked = state.setdefault('asked', [])
    for question in extract_questions(reply_zh):
        if question not in asked:
            asked.append(question)
    state['asked'] = asked[-MAX_ASKED_QUESTIONS:]
    return state


def record_unanswered_turn(state, user_text):
    """Preserve ONLY the student's words from a turn the panda
    could not answer (the meeting-#18 spoken fallback — see
    make_reply): the history keeps the student's turn, marked as
    unanswered by the absence of an assistant entry after it, so
    the next successful reply's prompt still holds what they
    said and can pick the thread back up. The fallback line
    itself never enters the record as a fake exchange, and the
    asked list is untouched — nothing was asked."""
    history = state.setdefault('history', [])
    user_text = _traditional(str(user_text or '').strip())
    if user_text:
        entry = {'role': 'user',
                 'content': user_text[:MAX_HISTORY_CHARS]}
        if not history or history[-1] != entry:
            history.append(entry)
    state['history'] = history[-MAX_STORED_HISTORY_ITEMS:]
    return state


def record_sparkle(state, index):
    """Mark one sparkle prompt as played for (this user, this
    meeting) — server-side, so a page reload cannot deal it again."""
    try:
        index = int(index)
    except (TypeError, ValueError):
        return state
    used = state.setdefault('sparkle', [])
    if 0 <= index and index not in used:
        used.append(index)
    state['sparkle'] = used[:MAX_SPARKLE_USED]
    return state


# ---------------------------------------------------------------------------
# The questions Panda Teacher asks — extraction and repeat detection
# ---------------------------------------------------------------------------

_SENTENCE_RE = re.compile(r'[^。！？!?；;…\n]+[。！？!?；;…]?')

# A new follow-up counts as a repeat of an asked one at or above
# this similarity. Calibrated on meeting #15's real lines: the
# verbatim re-ask scores 1.0, the near-verbatim one ~0.80, and a
# reworded one (「你通常散步會走多久？」 for 「你通常會散步多久？」)
# ~0.82 — while fresh questions that merely share the
# conversation's scaffolding (「你通常會散步多久？」 vs
# 「你通常在哪裡散步？」) score ~0.63 and stay allowed. The
# threshold leans toward catching repeats: a false positive costs
# one regeneration and a different follow-up, a false negative is
# the defect itself.
REPEAT_SIMILARITY_THRESHOLD = 0.65


def extract_questions(zh):
    """The questions inside one panda reply: the sentences that
    end with a question mark. (The prompt has the panda end each
    reply with ONE follow-up question; anything it asks, wherever
    it sits in the reply, is what must never be asked again.)"""
    questions = []
    for match in _SENTENCE_RE.finditer(zh or ''):
        sentence = match.group(0).strip()
        if sentence.endswith(('？', '?')) and len(sentence) >= 3:
            questions.append(_traditional(sentence))
    return questions


def _normalize_question(text):
    return re.sub(r'[\s。．.!！?？,，、；;：:…·~～\-—_「」『』（）()\[\]"\'’‘“”]+',
                  '', (text or '')).lower()


def question_similarity(a, b):
    """0..1 similarity between two questions, wording-insensitive:
    identical after punctuation is stripped scores 1.0, one
    containing the other 0.9, otherwise a character-sequence
    ratio."""
    na, nb = _normalize_question(a), _normalize_question(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.9
    return difflib.SequenceMatcher(None, na, nb).ratio()


def repeated_question(zh, asked):
    """The already-asked question that the reply ``zh`` repeats,
    or None. Every question in the new reply is compared against
    the whole asked list."""
    if not asked:
        return None
    for question in extract_questions(zh):
        for old in asked:
            if question_similarity(question, old) \
                    >= REPEAT_SIMILARITY_THRESHOLD:
                return old
    return None


# ---------------------------------------------------------------------------
# Topic-reset detection (meeting #17 — see the module docstring)
#
# A different failure from a repeat: the follow-up abandons the
# thread the student is already in and resets to choosing a
# topic ("what would you like to discuss", "shall we talk about
# X or Y first", anything framed around the meeting itself). No
# single asked question is similar enough for the guard above to
# catch it, so it is detected as a PATTERN — and only policed
# once a thread exists: in the first reply, before the student
# has said anything substantive, inviting a topic is the
# natural opener and stays allowed.
# ---------------------------------------------------------------------------

_BARE_GREETINGS = frozenset({
    '你好', '您好', '嗨', '哈囉', '哈啰', '早安', '午安', '晚安',
    'hello', 'hi', 'hey',
})

_TOPIC_RESET_RES = (
    # Asking the student to choose what to talk about:
    # 你想聊什麼 / 你會想討論什麼話題 / 你打算談哪個主題…
    re.compile(r'(想|要|希望|打算|會想).{0,6}(聊|談|討論|講)'
               r'(什麼|哪個|哪一個|什麼話題|什麼主題)'),
    # …or the bare talk-verb + 什麼 shape: 聊什麼、討論什麼.
    re.compile(r'(聊|談|討論|講)什麼'),
    # A "first" topic choice: 先討論X還是先討論Y / 你想先聊…
    re.compile(r'(先|想先|要先).{0,4}(討論|聊|談|講)'),
    # Any 什麼話題 / 什麼主題 phrasing.
    re.compile(r'什麼(話題|主題)'),
    # Offering to abandon this thread for another topic.
    re.compile(r'(換|改)(個|一個)?(話題|主題)'),
)


def _is_substantive(text):
    """A student turn that says something (a statement, an
    introduction, a preference) — as opposed to a bare greeting
    or a word or two of acknowledgement."""
    cleaned = _PUNCT_RE.sub('', (text or '')).lower()
    return len(cleaned) >= 5 and cleaned not in _BARE_GREETINGS


def thread_established(history, text=''):
    """True when the conversation already has a thread of its
    own: at least one earlier exchange is on record AND the
    student has said something substantive, in an earlier turn
    or in the current one. Before that, a topic invitation is
    still the natural opener."""
    user_turns = [item.get('content', '') for item in (history or [])
                  if isinstance(item, dict)
                  and item.get('role') == 'user']
    if not user_turns:
        return False
    if len(user_turns) >= 2:
        return True
    return _is_substantive(user_turns[0]) or _is_substantive(text)


def is_topic_reset_question(question):
    """True when one follow-up question resets to choosing a
    topic (or frames itself around the meeting) instead of
    continuing the student's thread. Preference either/ors
    INSIDE the thread (「加小黃瓜，還是加雞絲？」) match none of
    these — the reset's alternatives are subjects to discuss,
    or the question is about the meeting itself."""
    q = _traditional(str(question or ''))
    if '測試會議' in q:
        return True
    # The meeting as the question's subject is meta in this
    # room: Panda Teacher hosts the meeting, it never interviews
    # the student about it.
    if '會議' in q and re.search(r'(討論|聊|談|講|想|先)', q):
        return True
    return any(pattern.search(q) for pattern in _TOPIC_RESET_RES)


def topic_reset_question(zh, history, text=''):
    """The reply's topic-reset follow-up question, or None —
    and only when a thread already exists (see
    thread_established)."""
    if not thread_established(history, text):
        return None
    for question in extract_questions(zh):
        if is_topic_reset_question(question):
            return question
    return None


def _strip_topic_reset_questions(zh):
    """The reply with its topic-reset questions removed, keeping
    the reaction that preceded them. '' when nothing else is
    left."""
    kept = []
    for match in _SENTENCE_RE.finditer(zh or ''):
        sentence = match.group(0).strip()
        if not sentence:
            continue
        if sentence.endswith(('？', '?')) \
                and is_topic_reset_question(sentence):
            continue
        kept.append(sentence)
    cleaned = ''.join(kept).strip()
    if cleaned and cleaned[-1] in '；;':
        cleaned = cleaned[:-1] + '。'
    return cleaned


# ---------------------------------------------------------------------------
# Reply generation (the site's OpenAI integration, one round trip)
# ---------------------------------------------------------------------------

def sanitize_history(raw, limit=MAX_HISTORY_ITEMS):
    """The client's rolling history -> safe Responses-API messages."""
    safe = []
    if isinstance(raw, list):
        for item in raw[-limit:]:
            if not isinstance(item, dict):
                continue
            role = item.get('role')
            content = str(item.get('content', '')).strip()
            if role in ('user', 'assistant') and content:
                safe.append({'role': role,
                             'content': _traditional(content)
                             [:MAX_HISTORY_CHARS]})
    return safe


_ASKED_BLOCK = """

QUESTIONS YOU HAVE ALREADY ASKED THIS STUDENT in this conversation — never ask any of them again, in any wording, and never ask for the same information twice (if the student already told you how long their walk is, do not ask how long they walk again):
{asked}
If the follow-up you were about to ask repeats one of these, pick a NEW angle instead: a different detail of what the student just said, or a fresh small topic."""


def _system_prompt(meeting, user, asked=None):
    level = _student_level(user)
    # The name the room shows for this user (their Study Buddy
    # nickname when they use one): the panda addresses the student
    # the way the room does.
    try:
        name = meeting_helpers.participant_identity(user)['name']
    except Exception:
        name = ''
    prompt = _SYSTEM_PROMPT.format(
        level=level, guidance=LEVEL_GUIDANCE[level],
        name=name or '同學',
        topic=meeting_helpers.spoken_topic(meeting.topic))
    if asked:
        prompt += _ASKED_BLOCK.format(asked='\n'.join(
            '- 「{}」'.format(question) for question in asked))
    return prompt


def _extract_reply(text):
    """Pull the {'zh': ..., 'en': ..., 'fix': ...} object out of
    the model text. 'fix' is optional (older replies and models
    that find no error omit it) and defaults to ''."""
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
    fix = _traditional(str(data.get('fix', '') or '').strip())
    if not zh:
        raise RuntimeError('The AI service returned an empty reply.')
    return zh, en, fix[:300]


def _reply_round_trip(meeting, user, text, history, asked,
                      extra_instruction=''):
    """One OpenAI round trip -> (zh, en, fix). Raises RuntimeError /
    ValueError / requests.RequestException when the service cannot
    answer or its answer cannot be parsed."""
    model = (os.getenv('OPENAI_MEETING_REPLY_MODEL')
             or os.getenv('OPENAI_AI_CONVERSATION_MODEL', 'gpt-5.6-luna'))
    messages = sanitize_history(history)
    messages.append({'role': 'user', 'content': text})
    input_items = [{'role': 'system',
                    'content': _system_prompt(meeting, user, asked)}]
    input_items += messages
    if extra_instruction:
        input_items.append({'role': 'system',
                            'content': extra_instruction})
    payload = {
        'model': model,
        'input': input_items,
        'max_output_tokens': 450,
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


_JSON_RETRY_INSTRUCTION = (
    'IMPORTANT: your previous answer could not be read. Reply with '
    'ONLY the JSON object {"zh": "...", "en": "...", "fix": "..."} '
    '— no other text, no markdown, no code fences.')

_REPEAT_RETRY_INSTRUCTION = (
    'IMPORTANT: your previous draft asked 「{question}」 — a question '
    'you already asked this student earlier in this conversation '
    '(see the already-asked list). Write your reply again: still '
    'answer what the student just said, but end with a DIFFERENT, '
    'new follow-up question about a detail they have not been '
    'asked about yet.')

_RESET_RETRY_INSTRUCTION = (
    'IMPORTANT: your previous draft asked 「{question}」 — but the '
    'student is already in the middle of a conversation about '
    'what they just told you. Never ask what they would like to '
    'discuss, never offer a choice of topics, and never mention '
    'the meeting itself. Write your reply again: still answer '
    'what the student just said, but end with a follow-up '
    'question that continues THAT thread — a detail of what '
    'they just said.')


def generate_reply_text(meeting, user, text, history, asked=None):
    """The reply for one student turn -> (zh, en, fix).

    Raises (requests.RequestException, RuntimeError, ValueError)
    when generation fails outright; make_reply turns that into
    the spoken fallback, so a raise from here never reaches the
    student as a silent 503 again.

    Retries guard the conversation's continuity: generation
    itself is attempted up to three times (below), an unparseable
    model answer is re-asked with a JSON-only instruction
    (meeting #15 lost two whole turns to 503s this way — the
    student's words never even entered the history), a reply
    whose follow-up question repeats an already-asked one is
    regenerated once with the repeat named (the similarity guard
    above — the prompt instruction alone did not stop the
    repeats), and a reply whose follow-up resets to choosing a
    topic while a thread is underway is regenerated once with
    the reset named (meeting #17 — the pattern guard above). A
    retry that fails or still repeats leaves the original answer
    in place; a retry that still resets loses just its reset
    question, keeping the reaction that preceded it."""
    asked = asked or []
    zh = en = fix = None
    last_error = None
    # Up to three generation attempts: the plain round trip, the
    # clean-JSON retry (ValueError: the answer was not the JSON
    # object — the meeting-#15 failure; RuntimeError: it parsed
    # but held no reply), and one more FRESH round trip —
    # meeting #18 chained the two failure shapes back to back
    # (an empty response, then a truncated one), so the pair of
    # guards alone still lost the turn. A network failure gets
    # the same retries: a dropped connection is no more the
    # student's fault than a truncated answer.
    for instruction in ('', _JSON_RETRY_INSTRUCTION,
                        _JSON_RETRY_INSTRUCTION):
        try:
            zh, en, fix = _reply_round_trip(
                meeting, user, text, history, asked,
                extra_instruction=instruction)
            break
        except (requests.RequestException, RuntimeError,
                ValueError) as exc:
            last_error = exc
            logger.warning(
                'Meeting %s reply generation attempt failed: %s',
                meeting.pk, exc)
    if zh is None:
        raise RuntimeError(
            'Reply generation failed after retries') from last_error
    repeat = repeated_question(zh, asked)
    if repeat:
        logger.warning(
            'Meeting %s reply repeated an earlier question; '
            'regenerating once', meeting.pk)
        try:
            zh2, en2, fix2 = _reply_round_trip(
                meeting, user, text, history, asked,
                extra_instruction=_REPEAT_RETRY_INSTRUCTION.format(
                    question=repeat))
        except (requests.RequestException, RuntimeError, ValueError):
            logger.warning(
                'Meeting %s repeat regeneration failed; keeping '
                'the original reply', meeting.pk, exc_info=True)
        else:
            if not repeated_question(zh2, asked):
                zh, en, fix = zh2, en2, fix2
    reset = topic_reset_question(zh, history, text)
    if reset:
        logger.warning(
            'Meeting %s reply reset to a topic question; '
            'regenerating once', meeting.pk)
        zh2 = None
        try:
            zh2, en2, fix2 = _reply_round_trip(
                meeting, user, text, history, asked,
                extra_instruction=_RESET_RETRY_INSTRUCTION.format(
                    question=reset))
        except (requests.RequestException, RuntimeError, ValueError):
            logger.warning(
                'Meeting %s topic-reset regeneration failed; '
                'stripping the reset question instead',
                meeting.pk, exc_info=True)
        if zh2 is not None \
                and not topic_reset_question(zh2, history, text):
            zh, en, fix = zh2, en2, fix2
        else:
            # The regeneration still reset (or never arrived):
            # keep whichever reply survives with its reset
            # question stripped — the reaction stands, the
            # topic menu goes.
            for candidate, cand_en, cand_fix in (
                    (zh2, en2, fix2) if zh2 is not None
                    else (None, '', ''),
                    (zh, en, fix)):
                if not candidate:
                    continue
                stripped = _strip_topic_reset_questions(candidate)
                if stripped:
                    zh, en, fix = stripped, cand_en, cand_fix
                    break
    return zh, en, fix


# The spoken fallback (meeting #18 — see the module docstring):
# when reply generation fails outright, the panda still answers,
# with a set line asking the student to say that again, instead
# of the endpoint erroring and the turn vanishing. The line goes
# through the normal TTS pipeline in make_reply and is flagged
# 'fallback' in the result, so the caller preserves the
# student's turn WITHOUT recording a fake exchange
# (record_unanswered_turn).
FALLBACK_ZH = '不好意思，我剛才沒有聽清楚，可以請你再說一次嗎？'
FALLBACK_EN = ("Sorry — I didn't catch that just now. "
               "Could you say it once more?")


def make_reply(meeting, user, text, history, asked=None):
    """The full exchange: reply text + Panda Teacher's voice clip.

    Returns {'zh', 'en', 'fix', 'audio_url'} — plus 'fallback':
    True when generation failed outright and the reply is the
    spoken say-it-again fallback instead of a generated answer.
    'fix' is the optional one-error correction note for the
    bubble (never spoken). The voice is best-effort — if TTS
    fails the text still goes back (audio_url '') and the bubble
    shows it silently; the room never errors over a voice
    failure."""
    fallback = False
    try:
        zh, en, fix = generate_reply_text(meeting, user, text, history,
                                          asked=asked)
    except (requests.RequestException, RuntimeError, ValueError):
        logger.warning(
            'Meeting %s reply generation failed after retries; '
            'answering with the spoken fallback',
            meeting.pk, exc_info=True)
        zh, en, fix = FALLBACK_ZH, FALLBACK_EN, ''
        fallback = True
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
    result = {'zh': zh, 'en': en, 'fix': fix, 'audio_url': audio_url}
    if fallback:
        result['fallback'] = True
    return result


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


def is_silence_transcript(text, hint=''):
    """True when a transcript holds no student words: empty, only
    punctuation, one of the stock phrases transcription models
    hallucinate over silence — or an echo of the context hint
    itself. The hint echo is real (verified on EC2, 2026-12-06):
    over pure silence the model handed the hint's topic sentence
    straight back, verbatim, twice in a row. A transcript that is
    a verbatim piece of the hint (4+ cleaned characters — long
    enough that a student cannot have produced it by answering
    with a word or two) is the model talking to itself, not a
    student speaking."""
    cleaned = _PUNCT_RE.sub('', (text or '')).lower()
    if not cleaned:
        return True
    if hint:
        cleaned_hint = _PUNCT_RE.sub('', hint).lower()
        if len(cleaned) >= 4 and cleaned in cleaned_hint:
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


def is_bare_thanks(text):
    """True when a transcript is nothing but 「謝謝」 (plus
    punctuation): the whole content is the single word "thanks".

    As the FIRST turn of a conversation this is not credible as
    something the student said — Panda Teacher has done nothing
    yet to be thanked for. It is the signature of a mis-hear:
    meeting #16 (2026-12-08) stored exactly 「謝謝。」 as the
    transcript of the student's opening 「你好，我是西西」, when
    the room's recorder started ~3 seconds late and only the
    tail of her sentence was ever recorded — 西西 (xīxī) heard
    as 謝謝 (xièxie) — and the reply model, quite correctly for
    the words it was given, answered "you're welcome" to her
    self-introduction. Mid-conversation a bare 「謝謝」 is real
    speech and is answered normally; the opener case is filtered
    in make_reply_from_audio, alongside the silence filter."""
    return _PUNCT_RE.sub('', (text or '')) == '謝謝'


def _transcription_models():
    primary = (os.getenv('OPENAI_TRANSCRIPTION_MODEL')
               or 'gpt-4o-mini-transcribe')
    models = [primary]
    if primary != 'whisper-1':
        models.append('whisper-1')
    return models


def _transcription_hint(meeting, user):
    """Context for the transcription model: today's topic plus a
    small sample of the student's own level vocabulary, so names
    and lesson words are recognised instead of guessed. Phrased as
    plain declarative context — a topic line and a word list —
    NEVER as an instruction: instruction-tuned transcription
    models ANSWER instruction-style prompts over silent audio
    (observed live 2026-12-05; see transcribe_audio), while a
    Whisper-style context list is the hint format these models
    expect. Best-effort: any failure just means no hint."""
    parts = []
    try:
        topic = meeting_helpers.spoken_topic(meeting.topic)
        if topic:
            parts.append('今天的主題是「{}」。'.format(topic))
    except Exception:
        pass
    try:
        from teacher.models import Vocabulary
        level = int(_student_level(user))
        keys = ['level{}'.format(i) for i in range(1, level + 1)]
        keys.append('all')
        words = list(
            Vocabulary.objects.filter(level__in=keys)
            .exclude(word='').order_by('?')
            .values_list('word', flat=True)[:14])
        if words:
            parts.append('學生可能說到的詞：{}。'.format('、'.join(words)))
    except Exception:
        pass
    return ''.join(parts)[:800]


def transcribe_audio(audio_bytes, filename, hint=''):
    """One utterance's audio -> the student's words in Traditional
    Chinese ('' when the clip holds nothing intelligible). Raises
    RuntimeError / requests.RequestException when the service
    cannot answer; the caller logs and reports a clean error.

    ``hint`` (see _transcription_hint) rides along as the models'
    prompt field where they support one — context, not commands:
    an instruction-style prompt makes instruction-tuned models
    ANSWER it over silent audio ("Sure, send me the recording…")
    instead of returning an empty transcript — observed live in
    the EC2 end-to-end check, 2026-12-05. A declarative context
    hint has a subtler failure of its own, also observed live
    (2026-12-06): over pure silence the model echoes the hint's
    topic sentence back verbatim. is_silence_transcript therefore
    treats a verbatim piece of the hint as silence too — see its
    docstring."""
    last_error = None
    for model in _transcription_models():
        try:
            data = {'model': model, 'language': 'zh',
                    'response_format': 'json'}
            if hint:
                data['prompt'] = hint
            response = requests.post(
                'https://api.openai.com/v1/audio/transcriptions',
                headers={'Authorization': 'Bearer {}'.format(_api_key())},
                files={'file': (filename, audio_bytes)},
                data=data,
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


def make_reply_from_audio(meeting, user, audio_bytes, filename, history,
                          asked=None):
    """The full spoken exchange: transcribe the student's clip,
    then answer it. Returns the make_reply() dict plus
    'student_text' — or None when the clip held no words worth
    answering (silence / hallucinated credits), in which case the
    panda stays quiet and no exchange is counted by the caller."""
    hint = _transcription_hint(meeting, user)
    text = transcribe_audio(audio_bytes, filename, hint=hint)
    if is_silence_transcript(text, hint):
        logger.info(
            'Meeting %s reply: silent clip from user %s '
            '(transcript held no student words)', meeting.pk, user.pk)
        return None
    if not history and is_bare_thanks(text):
        # An opener that transcribes as a bare 「謝謝」 is the
        # meeting-#16 mis-hear (see is_bare_thanks): stay quiet —
        # a 204, no exchange spent — rather than answering a
        # self-introduction with "you're welcome". With the room
        # capture fixed the student's real words arrive whole on
        # the next turn and are answered then.
        logger.info(
            'Meeting %s reply: bare-thanks opener from user %s '
            'treated as a mis-hear; staying quiet',
            meeting.pk, user.pk)
        return None
    result = make_reply(meeting, user, text[:MAX_TEXT_CHARS], history,
                        asked=asked)
    result['student_text'] = text[:MAX_TEXT_CHARS]
    return result
