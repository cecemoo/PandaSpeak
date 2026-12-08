"""Views for Panda Teacher virtual meetings (Cece, 2026-12-04).

Flow: a manager schedules a meeting (topic, date, start time, time
zone) from the Manager Dashboard; every student and teacher gets an
in-app Notification; students and teachers opt in (RSVP) from the
meetings page or their dashboard card; opted-in participants enter
the room page, which embeds the call through the Jitsi Meet IFrame
API (meet.jit.si — no account or keys), starts everyone muted, and
drives unmute from the page's Speak button. Panda Teacher hosts from
the page: an on-screen greeting in its speech bubble, the topic, and
a countdown that ends the session for everyone when the scheduled
minutes run out. The panda's voice is server-generated Mandarin
audio (meeting_audio.py — browser speechSynthesis mispronounced the
Chinese on devices without a Chinese voice, Cece's 2026-12-05 trial
report); speechSynthesis remains only as the fallback when audio
generation has failed.
"""
import json
import logging
import re
import uuid
from datetime import datetime, time as dt_time
from zoneinfo import ZoneInfo

import requests

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from account.views import admin_only
from course.timezone_utils import get_detected_timezone

from . import meeting_audio, meeting_reply
from . import meetings as meeting_helpers
from .ai_conversation_views import _traditional
from .models import MeetingOptIn, VirtualMeeting
from .study_buddy import ANIMAL_CHOICES, AVATAR_CHOICES
from .study_buddy_views import _picker_choices, _process_identity_upload

logger = logging.getLogger(__name__)


def _require_eligible(request):
    """Raise 404 unless the signed-in user may use meetings (keeps the
    pages invisible to accounts they are not meant for)."""
    if not meeting_helpers.meetings_eligible(request.user):
        raise Http404('Meetings are not available for this account.')


def _meeting_times(request, meeting):
    """The meeting's start in its scheduled zone and in the viewer's
    own detected zone (the tutoring-slot display pattern). Delegates
    to the shared helper so every surface formats times identically."""
    return meeting_helpers.meeting_times(request, meeting)


# ---------------------------------------------------------------------------
# Manager: schedule + inspect meetings
# ---------------------------------------------------------------------------

@user_passes_test(admin_only, login_url='my_login')
def manager_meetings(request):
    detected_name, _zone = get_detected_timezone(request)
    zones = list(meeting_helpers.COMMON_TIMEZONES)
    if detected_name and detected_name not in zones:
        zones.insert(0, detected_name)
    default_zone = detected_name or 'America/Chicago'

    if request.method == 'POST':
        topic = (request.POST.get('topic') or '').strip()
        date_raw = request.POST.get('date') or ''
        time_raw = request.POST.get('time') or ''
        zone_name = request.POST.get('timezone') or default_zone
        error = None
        starts_at = None
        if not topic:
            error = 'Please give the meeting a topic.'
        elif zone_name not in zones:
            error = 'Please choose a valid time zone.'
        else:
            try:
                day = datetime.strptime(date_raw, '%Y-%m-%d').date()
                clock = datetime.strptime(time_raw, '%H:%M').time()
                starts_at = datetime.combine(
                    day, clock, tzinfo=ZoneInfo(zone_name))
            except ValueError:
                error = 'Please pick a valid date and start time.'
        if error is None and starts_at <= timezone.now():
            error = 'The meeting start must be in the future.'
        if error:
            messages.error(request, error)
        else:
            meeting = VirtualMeeting.objects.create(
                topic=topic, starts_at=starts_at,
                duration_minutes=15, timezone_name=zone_name,
                room_name='pandaspeak-{}'.format(uuid.uuid4().hex[:24]),
                created_by=request.user)
            sent = meeting_helpers.notify_new_meeting(meeting)
            messages.success(
                request,
                'Meeting scheduled and {} students and teachers '
                'notified.'.format(sent))
            return redirect('manager_meetings')

    rows = []
    for meeting in VirtualMeeting.objects.order_by('-starts_at')[:20]:
        rows.append({
            'meeting': meeting,
            'state': meeting.state(timezone.now()),
            'times': _meeting_times(request, meeting),
            'participants': meeting_helpers.participants_for(meeting),
        })
    return render(request, 'student/manager_meetings.html', {
        'rows': rows,
        'zones': zones,
        'default_zone': default_zone,
        'today': timezone.localdate().isoformat(),
    })


@user_passes_test(admin_only, login_url='my_login')
@require_POST
def manager_cancel_meeting(request, pk):
    meeting = get_object_or_404(VirtualMeeting, pk=pk)
    meeting.delete()
    messages.success(request, 'Meeting cancelled and removed.')
    return redirect('manager_meetings')


# ---------------------------------------------------------------------------
# Students & teachers: list, opt in/out, room, teacher identity
# ---------------------------------------------------------------------------

@login_required(login_url='my_login')
def meetings_home(request):
    _require_eligible(request)
    now = timezone.now()
    upcoming = [m for m in VirtualMeeting.objects.order_by('starts_at')
                if not m.has_ended(now)]
    cards = []
    for meeting in upcoming:
        cards.append({
            'meeting': meeting,
            'state': meeting.state(now),
            'times': _meeting_times(request, meeting),
            'opted_in': meeting_helpers.opted_in(meeting, request.user),
            'participants': meeting_helpers.participants_for(meeting),
        })
    identity = None
    if getattr(request.user, 'is_teacher', False):
        identity = meeting_helpers.participant_identity(request.user)
    return render(request, 'student/meetings_home.html', {
        'cards': cards,
        'is_teacher': getattr(request.user, 'is_teacher', False),
        'identity': identity,
    })


@login_required(login_url='my_login')
@require_POST
def meeting_opt_in(request, pk):
    _require_eligible(request)
    meeting = get_object_or_404(VirtualMeeting, pk=pk)
    if not meeting.has_ended(timezone.now()):
        MeetingOptIn.objects.get_or_create(meeting=meeting, user=request.user)
    return redirect(request.POST.get('next') or reverse('meetings_home'))


@login_required(login_url='my_login')
@require_POST
def meeting_opt_out(request, pk):
    _require_eligible(request)
    meeting = get_object_or_404(VirtualMeeting, pk=pk)
    MeetingOptIn.objects.filter(meeting=meeting, user=request.user).delete()
    return redirect(request.POST.get('next') or reverse('meetings_home'))


@login_required(login_url='my_login')
@never_cache
def meeting_room(request, pk):
    _require_eligible(request)
    meeting = get_object_or_404(VirtualMeeting, pk=pk)
    if not meeting_helpers.opted_in(meeting, request.user):
        # The room is for opted-in participants only.
        raise Http404('Please opt in to this meeting first.')
    now = timezone.now()
    state = meeting.state(now)
    identity = meeting_helpers.participant_identity(request.user)
    avatar_url = ''
    if identity['image'].get('kind') == 'upload':
        avatar_url = request.build_absolute_uri(identity['image']['url'])
    # Panda Teacher's voice: generated lazily on first entry (the
    # waiting page entry counts, so the clips are usually ready before
    # the room opens) and cached per meeting after that.
    audio_state = 'ready'
    if state in ('upcoming', 'open'):
        audio_state = meeting_audio.ensure_audio(meeting)
    audio_urls = {
        kind: reverse('meeting_audio_file', args=[meeting.pk, kind])
        for kind in meeting_audio.all_kinds(meeting)
    }
    # The solo conversation's server-side state (meeting_reply):
    # the room page seeds its rolling history and its sparkle
    # used-set from it, so a page reload mid-meeting continues the
    # same conversation instead of starting over.
    convo_state = meeting_reply.load_convo_state(request.session,
                                                 meeting)
    return render(request, 'student/meeting_room.html', {
        'meeting': meeting,
        'state': state,
        'times': _meeting_times(request, meeting),
        'participants': meeting_helpers.participants_for(meeting),
        'identity': identity,
        'avatar_url': avatar_url,
        'ends_at_epoch': int(meeting.ends_at.timestamp()),
        'starts_at_epoch': int(meeting.starts_at.timestamp()),
        'greeting': meeting_helpers.greeting_lines(meeting),
        'closing': meeting_helpers.closing_lines(),
        'audio_state': audio_state,
        'audio_urls': audio_urls,
        'solo_prompts': meeting_audio.solo_payload(meeting),
        'sparkle_prompts': meeting_audio.sparkle_payload(meeting),
        'convo_history': convo_state['history'],
        'sparkle_used': convo_state['sparkle'],
        'audio_status_url': reverse('meeting_audio_status',
                                    args=[meeting.pk]),
        'reply_url': reverse('meeting_solo_reply', args=[meeting.pk]),
        'beacon_url': reverse('meeting_room_beacon', args=[meeting.pk]),
    })


def _require_room_member(request, pk):
    _require_eligible(request)
    meeting = get_object_or_404(VirtualMeeting, pk=pk)
    if not meeting_helpers.opted_in(meeting, request.user):
        raise Http404('Please opt in to this meeting first.')
    return meeting


@login_required(login_url='my_login')
def meeting_audio_status(request, pk):
    """Poll target while Panda Teacher's voice clips generate."""
    meeting = _require_room_member(request, pk)
    return JsonResponse({'state': meeting_audio.ensure_audio(meeting)})


@login_required(login_url='my_login')
@require_POST
def meeting_solo_reply(request, pk):
    """Panda Teacher answers what a lone participant just said.

    The room page records the student while they are Live (a
    separate getUserMedia + MediaRecorder stream — the browser's
    Web Speech API could not share the microphone with the Jitsi
    call, which is why the first build never answered) and POSTs
    each finished utterance here as a multipart audio upload; the
    server transcribes it (meeting_reply.transcribe_audio) and the
    reply comes back as JSON — what the student said, the reply in
    Traditional Chinese, a one-line English gloss, and the URL of
    Panda Teacher's spoken answer ('' when the voice could not be
    generated; the bubble then shows the text silently). A clip
    that holds no words (silence, or the stock credits phrases
    transcription models hallucinate over silence) gets a 204: the
    panda stays quiet and no exchange is counted. The original
    JSON {'text', 'history'} shape is still accepted.

    Same gating as the room and the audio views — signed in,
    meeting-eligible, opted in — plus the meeting must be live, and
    the per-meeting exchange cap / gap in meeting_reply apply.
    The audio itself is never stored; only the reply's mp3 lands
    in the meeting's audio cache. The conversation's TEXT (the
    history, the questions asked, the sparkle prompts used) is
    kept in the user's own session — meeting_reply's conversation
    state — so the panda remembers the whole meeting, reloads
    included, and never asks the same question twice."""
    meeting = _require_room_member(request, pk)
    if meeting.state(timezone.now()) != 'open':
        return JsonResponse(
            {'error': 'This meeting is not live right now.'}, status=400)
    reason = meeting_reply.limit_error(meeting, request.user)
    if reason == 'cap':
        return JsonResponse(
            {'error': 'Panda Teacher has chatted a lot in this '
                      'meeting — time to practise with the group!'},
            status=429)
    if reason == 'gap':
        return JsonResponse(
            {'error': 'One moment — Panda Teacher is still answering.'},
            status=429)
    upload = request.FILES.get('audio')
    if upload is not None:
        return _solo_reply_from_audio(request, meeting, upload)
    try:
        body = json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid request.'}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({'error': 'Invalid request.'}, status=400)
    text = _traditional(str(body.get('text', '')).strip())
    text = text[:meeting_reply.MAX_TEXT_CHARS]
    if not text:
        return JsonResponse(
            {'error': 'Panda Teacher did not hear anything to answer.'},
            status=400)
    state = meeting_reply.load_convo_state(request.session, meeting)
    history = meeting_reply.merge_history(state, body.get('history'))
    try:
        result = meeting_reply.make_reply(
            meeting, request.user, text, history, asked=state['asked'])
    except (requests.RequestException, RuntimeError, ValueError):
        logger.warning(
            'Meeting %s reply failed for user %s',
            meeting.pk, request.user.pk, exc_info=True)
        return JsonResponse(
            {'error': 'Panda Teacher could not answer just now — '
                      'please try again in a moment.'}, status=503)
    if result.get('fallback'):
        # Generation failed and the panda answered with the
        # spoken say-it-again fallback (meeting #18): keep the
        # student's words on the record WITHOUT storing the
        # fallback as an exchange, so the thread survives.
        meeting_reply.record_unanswered_turn(state, text)
    else:
        meeting_reply.record_turn(state, text, result['zh'])
    meeting_reply.save_convo_state(request.session, meeting, state)
    meeting_reply.record_exchange(meeting, request.user)
    return JsonResponse(result)


def _solo_reply_from_audio(request, meeting, upload):
    """The spoken path of meeting_solo_reply: one recorded
    utterance (multipart field 'audio', optional 'history' JSON
    string) -> transcription -> reply. A silent clip is a 204, not
    an error, and spends none of the exchange budget."""
    if upload.size > meeting_reply.MAX_AUDIO_BYTES:
        return JsonResponse(
            {'error': 'That was a long one — Panda Teacher can only '
                      'listen to shorter turns.'}, status=400)
    extension = meeting_reply.audio_extension(
        upload.name, upload.content_type)
    if extension is None:
        return JsonResponse(
            {'error': 'Panda Teacher could not read that recording.'},
            status=400)
    history = None
    raw_history = request.POST.get('history')
    if raw_history:
        try:
            history = json.loads(raw_history)
        except json.JSONDecodeError:
            history = None
    state = meeting_reply.load_convo_state(request.session, meeting)
    history = meeting_reply.merge_history(state, history)
    try:
        result = meeting_reply.make_reply_from_audio(
            meeting, request.user, upload.read(),
            'utterance.{}'.format(extension), history,
            asked=state['asked'])
    except (requests.RequestException, RuntimeError, ValueError):
        logger.warning(
            'Meeting %s spoken reply failed for user %s',
            meeting.pk, request.user.pk, exc_info=True)
        return JsonResponse(
            {'error': 'Panda Teacher could not answer just now — '
                      'please try again in a moment.'}, status=503)
    if result is None:
        return HttpResponse(status=204)
    if result.get('fallback'):
        # Generation failed and the panda answered with the
        # spoken say-it-again fallback (meeting #18): keep the
        # student's transcribed words on the record WITHOUT
        # storing the fallback as an exchange, so the next reply
        # can pick the thread back up.
        meeting_reply.record_unanswered_turn(
            state, result.get('student_text'))
    else:
        meeting_reply.record_turn(state, result.get('student_text'),
                                  result['zh'])
    meeting_reply.save_convo_state(request.session, meeting, state)
    meeting_reply.record_exchange(meeting, request.user)
    return JsonResponse(result)


# Room-page state beacons: the solo conversation's start path lives
# entirely in the room page (mic permission, capture, the clip POST),
# and its first two builds failed Cece's live tests silently — the
# page knew where it stopped and told nobody. The room now POSTs its
# state transitions here and they land in the server log with the
# meeting and user ids, so after a live test the log says exactly
# where her room stopped: solo_engaged, capture_started,
# capture_error:<name>, clip_sent, reply_status:<code>.
_BEACON_EVENT_RE = re.compile(r'^[a-z0-9_]+(:[A-Za-z0-9_.\-]+)?$')


@login_required(login_url='my_login')
@require_POST
def meeting_room_beacon(request, pk):
    """Log one room-page state transition (see above). Same gating
    as the room itself — signed in, meeting-eligible, opted in. The
    event string is whitelisted to a plain token (optionally with a
    ':detail' suffix, e.g. an error name or an HTTP status) so the
    log line can never be spoofed into carrying page content."""
    meeting = _require_room_member(request, pk)
    event = (request.POST.get('event') or '')[:80]
    if _BEACON_EVENT_RE.match(event):
        # WARNING, deliberately: the project configures no LOGGING,
        # so under Django's defaults an INFO record from this
        # module never reaches the server log — and reaching the
        # log is the entire point. The codebase's other meeting
        # diagnostics (TTS and reply failures) use WARNING for the
        # same reason.
        logger.warning(
            'meeting room beacon meeting=%s user=%s event=%s',
            meeting.pk, request.user.pk, event)
        if event.startswith('sparkle_prompt:'):
            # A sparkle prompt played: remember it in the
            # conversation state, so the no-repeat guarantee for
            # sparkle prompts is server-side too and a page reload
            # cannot deal the same prompt again (Cece, 2026-12-06).
            state = meeting_reply.load_convo_state(request.session,
                                                   meeting)
            meeting_reply.record_sparkle(
                state, event.split(':', 1)[1])
            meeting_reply.save_convo_state(request.session, meeting,
                                           state)
    return HttpResponse(status=204)


@login_required(login_url='my_login')
def meeting_audio_file(request, pk, kind):
    """Serve one cached voice clip (greeting/closing and the
    solo-companion prompts, zh/en)."""
    meeting = _require_room_member(request, pk)
    if not meeting_audio.is_valid_kind(meeting, kind):
        raise Http404('Unknown audio clip.')
    path = meeting_audio.audio_path(meeting, kind)
    if not meeting_audio.audio_file_exists(meeting, kind):
        raise Http404('That clip is not ready yet.')
    return FileResponse(open(path, 'rb'), content_type='audio/mpeg')


@login_required(login_url='my_login')
def teacher_identity_settings(request):
    if not getattr(request.user, 'is_teacher', False):
        raise Http404('Teacher identity settings are for teachers.')
    # A blocked (deactivated) teacher keeps no meeting identity: the
    # identity only exists to appear in meeting rooms they may not use.
    _require_eligible(request)
    profile = meeting_helpers.get_or_create_teacher_profile(request.user)
    if request.method == 'POST':
        nickname = (request.POST.get('nickname') or '').strip()
        if len(nickname) > 30:
            messages.error(request, 'Please keep your nickname to 30 characters or fewer.')
            return redirect('teacher_identity_settings')
        processed_upload = None
        uploaded = request.FILES.get('image_file')
        if uploaded:
            processed_upload, error = _process_identity_upload(uploaded)
            if error:
                messages.error(request, error)
                return redirect('teacher_identity_settings')
        choice = (request.POST.get('image_choice') or '').strip()
        choice_type = choice_key = None
        if processed_upload is None and choice:
            if choice == 'default':
                choice_type, choice_key = 'animal', 'panda'
            elif choice.startswith('avatar:') or choice.startswith('animal:'):
                choice_type, _, choice_key = choice.partition(':')
                choices = AVATAR_CHOICES if choice_type == 'avatar' else ANIMAL_CHOICES
                if choice_key not in choices:
                    messages.error(request, 'That picture choice is not available.')
                    return redirect('teacher_identity_settings')
            else:
                messages.error(request, 'That picture choice is not available.')
                return redirect('teacher_identity_settings')
        profile.nickname = nickname
        if processed_upload is not None:
            if profile.image_upload:
                profile.image_upload.delete(save=False)
            profile.image_upload = processed_upload
            profile.image_type = 'upload'
        elif choice_type is not None:
            if choice == 'default' and profile.image_upload:
                profile.image_upload.delete(save=False)
                profile.image_upload = None
            profile.image_type = choice_type
            profile.image_key = choice_key
        profile.save()
        messages.success(request, 'Your meeting identity is saved.')
        return redirect('teacher_identity_settings')
    return render(request, 'student/teacher_identity.html', {
        'profile': profile,
        'identity': meeting_helpers.participant_identity(request.user),
        'avatar_choices': _picker_choices(AVATAR_CHOICES, profile, 'avatar'),
        'animal_choices': _picker_choices(ANIMAL_CHOICES, profile, 'animal'),
    })
