"""Dashboard strip for Panda Teacher virtual meetings.

Shows the soonest live/upcoming meetings (with the viewer's opt-in
state) under the student dashboard's top section. Renders nothing
when no meeting is coming up, so the dashboard stays clean.

Times come from ``student.meetings.meeting_times`` — only the
viewer's own-zone line is displayed (the shared viewer-timezone
mechanism); the scheduled-zone line is not shown (Cece, Dec 4, 2026).
"""
from django import template
from django.utils import timezone

from student import meetings as meeting_helpers
from student.models import VirtualMeeting

register = template.Library()


def _upcoming_meetings():
    now = timezone.now()
    for meeting in VirtualMeeting.objects.order_by('starts_at'):
        if not meeting.has_ended(now):
            yield meeting, now


@register.inclusion_tag('student/_meetings_strip.html', takes_context=True)
def meetings_strip(context):
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not meeting_helpers.meetings_eligible(user):
        return {'rows': []}
    rows = []
    for meeting, now in _upcoming_meetings():
        rows.append({
            'meeting': meeting,
            'state': meeting.state(now),
            'times': meeting_helpers.meeting_times(request, meeting),
            'opted_in': meeting_helpers.opted_in(meeting, user),
        })
        if len(rows) >= 2:
            break
    return {'rows': rows}


@register.inclusion_tag(
    'student/_next_meeting_times.html', takes_context=True)
def next_meeting_times(context):
    """The soonest upcoming meeting's times for the teacher
    dashboard's Virtual Meetings card. Renders nothing when the
    viewer is not meeting-eligible or no meeting is coming up."""
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not meeting_helpers.meetings_eligible(user):
        return {'row': None}
    for meeting, now in _upcoming_meetings():
        return {'row': {
            'meeting': meeting,
            'state': meeting.state(now),
            'times': meeting_helpers.meeting_times(request, meeting),
            'opted_in': meeting_helpers.opted_in(meeting, user),
        }}
    return {'row': None}
