"""Views for the Panda AI Teacher video class page.

The page lets a student choose a level, a content type (words /
sentences / expressions) and a topic; with no choices it serves the
system-generated class of the day. Generation happens in a background
thread on first request — the page shows a "preparing" state and polls
the status endpoint until the cached video is ready.
"""
import os
import threading
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.db import IntegrityError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import ai_teacher
from .models import AITeacherClass

STALE_GENERATION = timedelta(minutes=10)


def start_generation(record):
    """Claim the record and kick off background generation, unless a
    fresh attempt is already running."""
    now = timezone.now()
    claimable = (
        Q(status__in=['pending', 'error']) |
        Q(status='generating', updated_at__lt=now - STALE_GENERATION)
    )
    claimed = (
        AITeacherClass.objects
        .filter(pk=record.pk)
        .filter(claimable)
        .update(status='generating', error_message='', updated_at=now)
    )
    if claimed:
        record.status = 'generating'
        threading.Thread(
            target=ai_teacher.run_generation, args=(record.pk,), daemon=True,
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
    }
    if selection is None:
        return render(request, 'student/ai_teacher.html', context)

    topic = selection['topic']
    items = ai_teacher.select_items(
        request.user, selection['level'], selection['content_type'],
        topic['category_id'], topic['subcategory'], today)
    if not items:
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
    data = {'status': record.status}
    if record.status == 'ready':
        data['video_url'] = reverse('ai_teacher_video', args=[record.pk])
        data['duration'] = record.duration_seconds
    if record.status == 'error':
        data['message'] = 'The teacher could not prepare this class. Please try again in a little while.'
    return JsonResponse(data)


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
