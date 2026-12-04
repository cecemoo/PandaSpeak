"""Helpers for displaying slot times in the VIEWER's time zone.

Detection: a script in the base template reads the browser's zone via
``Intl.DateTimeFormat().resolvedOptions().timeZone`` and stores it in a
``viewer_timezone`` cookie (and, through the set_student_timezone
endpoint, in the session as ``student_timezone``). The script re-checks
on every page load and overwrites a stale cookie when the browser's
current zone differs — and the endpoint re-stamps the cookie from the
server side — so the detected zone follows the viewer when they
travel. These helpers resolve, per request, the zone a page should
render slot times in:

1. the detected zone (cookie first, then session);
2. for course-scoped pages, the course's ``teacher_timezone``;
3. the project ``TIME_ZONE``.

There is no per-user timezone field on CustomUser, so no stored user
zone sits between steps 1 and 2. Display only — the stored TimeSlot
instants never change.
"""
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings


def _valid_zone(name):
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        return None


def get_detected_timezone(request):
    """(name, ZoneInfo) of the browser-detected zone, or (None, None)
    when the request carries no usable detection value."""
    for candidate in (
        request.COOKIES.get('viewer_timezone'),
        request.session.get('student_timezone'),
    ):
        zone = _valid_zone(candidate)
        if zone is not None:
            return candidate, zone
    return None, None


def get_viewer_timezone(request, course=None):
    """(name, ZoneInfo) of the zone slot times should be displayed in
    for this viewer, following the fallback order in the module
    docstring. Never raises."""
    name, zone = get_detected_timezone(request)
    if zone is not None:
        return name, zone
    if course is not None:
        zone = _valid_zone(getattr(course, 'teacher_timezone', None))
        if zone is not None:
            return course.teacher_timezone, zone
    return settings.TIME_ZONE, ZoneInfo(settings.TIME_ZONE)
