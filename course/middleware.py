from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.utils import timezone


class StudentTimezoneMiddleware:
    """Activate the viewer's own time zone for each request, so slot
    times render in the zone the viewer is actually in.

    Resolution order: the ``viewer_timezone`` cookie (set by the
    browser-detection script in the base template from
    Intl.DateTimeFormat), then the ``student_timezone`` session value
    (stored by the set_student_timezone endpoint from the same
    detection). With neither present, no zone is activated and Django
    falls back to the project TIME_ZONE. Invalid values are ignored —
    a page never fails over timezone detection."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        activated = False
        for candidate in (
            request.COOKIES.get("viewer_timezone"),
            request.session.get("student_timezone"),
        ):
            if candidate:
                try:
                    timezone.activate(ZoneInfo(candidate))
                    activated = True
                    break
                except (ZoneInfoNotFoundError, TypeError, ValueError):
                    continue
        if not activated:
            timezone.deactivate()
        try:
            return self.get_response(request)
        finally:
            # The activation is per-request only: clear it so the zone
            # never leaks into whatever runs next in this process.
            timezone.deactivate()
