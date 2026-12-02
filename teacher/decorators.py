from django.shortcuts import redirect
from functools import wraps
from subscription.models import Subscription
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.utils import timezone
from django.conf import settings



def subscription_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('my_login')

        # Staff and superusers need unrestricted access to manage and test PandaSpeak.
        if request.user.is_staff or request.user.is_superuser:
            return view_func(request, *args, **kwargs)

        if not Subscription.objects.filter(user=request.user, is_active=True).exists():
            return redirect('subscription_plans')

        return view_func(request, *args, **kwargs)
    return wrapper



def add_teacher_local_times(bookings, viewer_name=None, viewer_tz=None):

    # When the caller resolved the viewer's browser-detected zone, every
    # booking is shown in that zone (and labelled with it); otherwise
    # each booking falls back to its own course's teacher_timezone.

    for booking in bookings:

        if viewer_tz is not None:

            timezone_name = viewer_name

            display_tz = viewer_tz

        else:

            timezone_name = (

                booking.timeslot.course.teacher_timezone

                or settings.TIME_ZONE

            )

            try:

                display_tz = ZoneInfo(timezone_name)

            except ZoneInfoNotFoundError:

                display_tz = ZoneInfo(settings.TIME_ZONE)

                timezone_name = settings.TIME_ZONE

        booking.teacher_local_start = timezone.localtime(

            booking.timeslot.start_time,

            display_tz,

        )

        booking.teacher_local_end = timezone.localtime(

            booking.timeslot.end_time,

            display_tz,

        )

        booking.teacher_timezone_name = timezone_name

    return bookings