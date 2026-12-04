"""Views for the Panda AI Teacher video class page.

The page lets a student choose a level, a content type (words /
sentences / expressions) and a topic; with no choices it serves the
system-generated class of the day. Generation happens in a background
thread on first request — the page shows a "preparing" state and polls
the status endpoint until the cached video is ready.

Stuck-proofing (2026-12-04 fix): a record may never sit in
'generating' forever. Generation itself is time-bounded (see
ai_teacher.GENERATION_DEADLINE_SECONDS); if a record has nevertheless
been 'generating' for over STALE_GENERATION (its thread died with a
recycled worker, or was abandoned), the page AND status flows reclaim
it and retry — at most MAX_ATTEMPTS automatic attempts in total. Past
the cap the record becomes 'error' and the page shows the recorded
state with a "Try again" button (which resets the attempt counter)
instead of an endless spinner.
"""
import os
import threading
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q
from django.db import IntegrityError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import ai_teacher
from .models import AITeacherClass, AITeacherCompletion, AITeacherLearnedItem

def _is_privileged(user):
    """Privileged users may see the recorded generation error and
    preflight diagnostics; students never do. The site's manager check
    is staff/superuser (see account.views.admin_only); teachers are a
    separate role in this codebase (the ``is_teacher`` flag, not
    necessarily staff), so they are included explicitly."""
    return bool(user.is_staff or user.is_superuser
                or getattr(user, 'is_teacher', False))


STALE_GENERATION = timedelta(minutes=3)
MAX_ATTEMPTS = ai_teacher.MAX_GENERATION_ATTEMPTS
TIMEOUT_ERROR_MESSAGE = (
    'Video generation timed out: the preparing step stalled and was '
    'stopped after several minutes.'
)


def start_generation(record):
    """Claim the record and kick off background generation, unless a
    fresh attempt is already running or the automatic-attempt cap has
    been reached.

    Also the stale-recovery path: a 'generating' record older than
    STALE_GENERATION is orphaned (its thread is gone or abandoned), so
    it is reclaimed for one more attempt — or, when the cap is already
    reached, converted to 'error' so the student sees the failure state
    and a Try again button instead of an endless spinner.
    """
    now = timezone.now()
    stale_cutoff = now - STALE_GENERATION
    if record.status == 'error' and record.attempts >= MAX_ATTEMPTS:
        # Already in its final failed state — possibly since before
        # the failure-report email existed, or its send failed earlier.
        # Make sure the diagnostics email has gone out; notify_failure
        # claims the record's timestamp atomically, so this is a cheap
        # no-op once the email has been sent.
        ai_teacher.notify_failure_async(record.pk)
    if record.status == 'generating' and record.updated_at <= stale_cutoff:
        converted = (
            AITeacherClass.objects
            .filter(pk=record.pk, status='generating',
                    attempts__gte=MAX_ATTEMPTS, updated_at__lte=stale_cutoff)
            .update(status='error', error_message=TIMEOUT_ERROR_MESSAGE,
                    updated_at=now)
        )
        if converted:
            record.refresh_from_db()
            # This conversion IS the final failure for the record:
            # route the diagnostics to the support inbox.
            ai_teacher.notify_failure_async(record.pk)
            return
    claimable = (
        Q(status='pending') |
        Q(status='error', attempts__lt=MAX_ATTEMPTS) |
        Q(status='generating', updated_at__lt=stale_cutoff,
          attempts__lt=MAX_ATTEMPTS)
    )
    claimed = (
        AITeacherClass.objects
        .filter(pk=record.pk)
        .filter(claimable)
        .update(status='generating', error_message='', updated_at=now,
                attempts=F('attempts') + 1)
    )
    if claimed:
        record.refresh_from_db()
        threading.Thread(
            target=ai_teacher.run_generation,
            args=(record.pk, record.attempts), daemon=True,
        ).start()


def _resolve_selection(request):
    """Work out the (level, content_type, topic) for this page load.

    Explicit choices win; missing pieces fall back to the
    system-generated default class. Returns (selection, topics) where
    selection is None when no class can be built at all.
    """
    user = request.user
    today = timezone.localdate()
    params = request.GET
    level = params.get('level')
    content_type = params.get('type')
    topic_key = params.get('topic')

    if level not in ai_teacher.LEVEL_VALUES or content_type not in ai_teacher.TYPE_VALUES:
        default = ai_teacher.default_selection(user, today)
        if default is None:
            return None, []
        if level not in ai_teacher.LEVEL_VALUES:
            level = default['level']
        if content_type not in ai_teacher.TYPE_VALUES:
            content_type = default['content_type']
        topics = ai_teacher.topic_options(user, level, content_type)
        if not topics:
            return None, []
        topic = default['topic'] if (
            default['level'] == level and default['content_type'] == content_type
        ) else topics[today.toordinal() % len(topics)]
        return {'level': level, 'content_type': content_type, 'topic': topic,
                'is_default': True}, topics

    topics = ai_teacher.topic_options(user, level, content_type)
    if not topics:
        return None, topics
    topic = next((t for t in topics if t['key'] == topic_key), None)
    is_default = False
    if topic is None:
        default = ai_teacher.default_selection(user, today)
        if (default and default['level'] == level
                and default['content_type'] == content_type):
            topic = default['topic']
            is_default = True
        else:
            topic = topics[today.toordinal() % len(topics)]
    return {'level': level, 'content_type': content_type, 'topic': topic,
            'is_default': is_default}, topics


@login_required(login_url='my_login')
@require_GET
def ai_teacher_page(request):
    today = timezone.localdate()
    selection, topics = _resolve_selection(request)
    context = {
        'levels': ai_teacher.LEVELS,
        'content_types': ai_teacher.CONTENT_TYPES,
        'topics': topics,
        'today': today,
        'selection': selection,
        'record': None,
        'just_learned': request.GET.get('learned') == '1',
    }
    if selection is None:
        # No class can be built. When the student has marked items
        # learned before, the honest reason is that everything
        # available is already learned — the template says so.
        context['all_learned'] = AITeacherLearnedItem.objects.filter(
            student=request.user).exists()
        return render(request, 'student/ai_teacher.html', context)

    topic = selection['topic']
    items = ai_teacher.select_items(
        request.user, selection['level'], selection['content_type'],
        topic['category_id'], topic['subcategory'], today)
    if not items:
        # The topic exists (it passed the topic_options size check)
        # but every visible item in it is marked learned by this
        # student: show the "learned everything in this topic" state
        # instead of silently repeating content.
        context['topic_exhausted'] = True
        return render(request, 'student/ai_teacher.html', context)

    cache_key = ai_teacher.make_cache_key(
        request.user, today, selection['level'], selection['content_type'],
        topic, items)
    try:
        record, _created = AITeacherClass.objects.get_or_create(
            cache_key=cache_key,
            defaults={
                'class_date': today,
                'level': selection['level'],
                'content_type': selection['content_type'],
                'category_id': topic['category_id'],
                'category_name': topic['category_name'],
                'subcategory': topic['subcategory'],
                'topic_label': topic['label'],
                'snapshot': ai_teacher.build_snapshot(
                    items, selection['content_type'], topic, today),
            },
        )
    except IntegrityError:
        record = AITeacherClass.objects.get(cache_key=cache_key)
    if record.status != 'ready':
        start_generation(record)
        record.refresh_from_db()
    context['record'] = record
    if record.status == 'error' and _is_privileged(request.user):
        context['staff_error'] = record.error_message
        context['staff_preflight'] = record.preflight_info
    context['items'] = record.snapshot.get('items', [])
    context['quiz'] = record.snapshot.get('quiz', [])
    context['video_url'] = (
        reverse('ai_teacher_video', args=[record.pk]) if record.status == 'ready' else '')
    context['status_url'] = reverse('ai_teacher_status', args=[record.pk])
    return render(request, 'student/ai_teacher.html', context)


@login_required(login_url='my_login')
@require_GET
def ai_teacher_status(request, pk):
    record = get_object_or_404(AITeacherClass, pk=pk)
    if record.status != 'ready':
        # Polling drives recovery too: a stale 'generating' record is
        # reclaimed/retried (or converted to 'error' past the attempt
        # cap) here, not only on a full page load.
        start_generation(record)
        record.refresh_from_db()
    data = {'status': record.status}
    if record.status == 'ready':
        data['video_url'] = reverse('ai_teacher_video', args=[record.pk])
        data['duration'] = record.duration_seconds
    if record.status == 'error':
        data['message'] = 'The teacher could not prepare this class. Please try again in a little while.'
        if _is_privileged(request.user):
            data['error_detail'] = record.error_message
            data['preflight'] = record.preflight_info
    return JsonResponse(data)


@login_required(login_url='my_login')
@require_POST
def ai_teacher_retry(request, pk):
    """Manual "Try again": reset the attempt counter and regenerate."""
    record = get_object_or_404(AITeacherClass, pk=pk)
    if record.status != 'ready':
        AITeacherClass.objects.filter(pk=record.pk).update(
            status='pending', attempts=0, error_message='',
            updated_at=timezone.now())
        record.refresh_from_db()
        start_generation(record)
    topic = ai_teacher.topic_key(record.category_id, record.subcategory)
    url = '{}?level={}&type={}&topic={}'.format(
        reverse('ai_teacher'), record.level, record.content_type, topic)
    return redirect(url)


@login_required(login_url='my_login')
@require_POST
def ai_teacher_complete(request, pk):
    """Record that this student finished a ready class.

    The page pings here when the video ends or when the end-of-class
    quiz has been fully answered. Idempotent: one completion row per
    student and class, so repeat pings are harmless. Feeds the Weekly
    Adventure "Watch a Panda Teacher class" mission.
    """
    record = get_object_or_404(AITeacherClass, pk=pk, status='ready')
    _completion, created = AITeacherCompletion.objects.get_or_create(
        student=request.user, class_record=record)
    return JsonResponse({'ok': True, 'recorded': created})


@login_required(login_url='my_login')
@require_POST
def ai_teacher_mark_learned(request, pk):
    """The "I've got this — don't repeat this content" button.

    Marks every item taught in this ready class as learned for this
    student (idempotent) and records the class as completed — saying
    "I've got this" is the strongest finish signal there is. Redirects
    back to the same level / type / topic, where item selection now
    excludes the learned items, so the student lands on their next
    class with new content (or the "learned everything in this topic"
    note when the topic is exhausted).
    """
    record = get_object_or_404(AITeacherClass, pk=pk, status='ready')
    for item in (record.snapshot or {}).get('items', []):
        if item.get('id') is not None:
            AITeacherLearnedItem.objects.get_or_create(
                student=request.user, item_type=record.content_type,
                item_id=item['id'])
    AITeacherCompletion.objects.get_or_create(
        student=request.user, class_record=record)
    topic = ai_teacher.topic_key(record.category_id, record.subcategory)
    url = '{}?level={}&type={}&topic={}&learned=1'.format(
        reverse('ai_teacher'), record.level, record.content_type, topic)
    return redirect(url)


@login_required(login_url='my_login')
@require_GET
def ai_teacher_video(request, pk):
    record = get_object_or_404(AITeacherClass, pk=pk, status='ready')
    path = os.path.join(settings.MEDIA_ROOT, record.video_path)
    if not record.video_path or not os.path.exists(path):
        raise Http404('Video not available')
    response = FileResponse(open(path, 'rb'), content_type='video/mp4')
    response['Content-Disposition'] = 'inline; filename="panda-teacher-class.mp4"'
    return response
