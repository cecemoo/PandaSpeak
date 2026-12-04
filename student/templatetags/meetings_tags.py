"""Dashboard strip for Panda Teacher virtual meetings.

Shows the soonest live/upcoming meetings (with the viewer's opt-in
state) under the student dashboard's top section. Renders nothing
when no meeting is coming up, so the dashboard stays clean.
"""
from django import template
from django.utils import timezone

from student import meetings as meeting_helpers
from student.models import VirtualMeeting

register = template.Library()


@register.inclusion_tag('student/_meetings_strip.html', takes_context=True)
def meetings_strip(context):
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not meeting_helpers.meetings_eligible(user):
        return {'rows': []}
    now = timezone.now()
    rows = []
    for meeting in VirtualMeeting.objects.order_by('starts_at'):
        if meeting.has_ended(now):
            continue
        rows.append({
            'meeting': meeting,
            'state': meeting.state(now),
            'opted_in': meeting_helpers.opted_in(meeting, user),
        })
        if len(rows) >= 2:
            break
    return {'rows': rows}
