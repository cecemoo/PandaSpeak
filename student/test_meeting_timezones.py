"""Viewer-timezone regression tests for Panda Teacher meetings.

Cece, Dec 4, 2026 (in Taipei): the meetings page showed her
"Your time: Fri, Dec 4, 2026, 8:00 PM (America/Chicago)", and the
manager list / dashboard strip paired times converted into the
viewer's zone with the SCHEDULED zone's label. The first fix showed
two correctly labelled lines everywhere; Cece then asked for the
scheduled-time line to be removed entirely — "Just show user's
local time." These tests pin the current behaviour: every surface
shows ONE time, the meeting start in the viewer's detected zone
(the shared viewer_timezone cookie mechanism), the scheduled-zone
rendering appears nowhere, and every meeting page carries the base
template's timezone detector.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from subscription.models import Subscription

from .models import MeetingOptIn, VirtualMeeting

# The trial meeting Cece scheduled: Sat Dec 5, 2026, 10:00 AM Taipei.
# SCHEDULED_RENDERING is how the start reads in its scheduled zone —
# after the Dec 4 change it must never be displayed as a second line;
# it only legitimately appears when it IS the viewer's own zone
# rendering (the Taipei-cookie case, where the two strings coincide).
START = datetime(2026, 12, 5, 10, 0, tzinfo=ZoneInfo('Asia/Taipei'))
SCHEDULED_RENDERING = 'Sat, Dec 5, 2026, 10:00 AM (Asia/Taipei)'
TAIPEI_LINE = 'Sat, Dec 5, 2026, 10:00 AM (Asia/Taipei)'
CHICAGO_LINE = 'Fri, Dec 4, 2026, 8:00 PM (America/Chicago)'
NEW_YORK_LINE = 'Fri, Dec 4, 2026, 9:00 PM (America/New_York)'


def _user(email, teacher=False, staff=False, subscribed=True):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat',
        last_name='Person')
    user.is_teacher = teacher
    if staff:
        user.is_staff = True
        user.is_superuser = True
    user.save()
    if subscribed and not teacher and not staff:
        Subscription.objects.create(
            user=user, subscription_plan='Base',
            subscription_cost=Decimal('15.00'), is_active=True)
    return user


class MeetingTimezoneTests(TestCase):
    def setUp(self):
        self.manager = _user('tz-mgr@example.com', staff=True,
                             subscribed=False)
        self.student = _user('tz-student@example.com')
        self.teacher = _user('tz-teacher@example.com', teacher=True,
                             subscribed=False)
        self.meeting = VirtualMeeting.objects.create(
            topic='Introduce yourself', starts_at=START,
            duration_minutes=15, timezone_name='Asia/Taipei',
            room_name='pandaspeak-{}'.format(uuid.uuid4().hex[:16]),
            created_by=self.manager)
        self.home_url = reverse('meetings_home')

    def _set_zone(self, name):
        if name is None:
            self.client.cookies.pop('viewer_timezone', None)
        else:
            self.client.cookies.load({'viewer_timezone': name})

    # -- meetings list page -------------------------------------------------

    def test_first_hit_without_cookie_sets_up_detection(self):
        self.client.force_login(self.student)
        response = self.client.get(self.home_url)
        # The base template's browser detector is on the page, so the
        # browser stores its real zone in the viewer_timezone cookie
        # and the page re-renders in it.
        self.assertContains(response, 'Intl.DateTimeFormat')
        self.assertContains(response, 'viewer_timezone')
        # Until detection lands, the fallback is the project zone.
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(CHICAGO_LINE))
        self.assertNotContains(response, 'Scheduled time')

    def test_your_time_matches_a_taipei_cookie(self):
        self.client.force_login(self.student)
        self._set_zone('Asia/Taipei')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))
        self.assertNotContains(response, 'Scheduled time')
        # Only ONE time is shown: the start renders exactly once,
        # in the viewer's zone (previously it appeared twice — the
        # scheduled line plus the viewer line).
        self.assertEqual(
            response.content.decode().count(TAIPEI_LINE), 1)

    def test_your_time_converts_to_the_viewers_zone(self):
        self.client.force_login(self.student)
        self._set_zone('America/New_York')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(NEW_YORK_LINE))
        # No scheduled line, and the scheduled-zone rendering of the
        # start appears nowhere on the page.
        self.assertNotContains(response, 'Scheduled time')
        self.assertNotContains(response, SCHEDULED_RENDERING)

    def test_teacher_on_meetings_page_gets_the_same_fix(self):
        # Cece's report: a teacher account in Taipei saw Chicago too.
        self.client.force_login(self.teacher)
        self._set_zone('Asia/Taipei')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))
        self.assertNotContains(response, 'Scheduled time')

    # -- meeting room / waiting page ----------------------------------------

    def test_room_waiting_page_uses_the_viewer_zone(self):
        MeetingOptIn.objects.create(meeting=self.meeting, user=self.student)
        self.client.force_login(self.student)
        self._set_zone('Asia/Taipei')
        response = self.client.get(
            reverse('meeting_room', args=[self.meeting.pk]))
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))
        self.assertNotContains(response, 'Scheduled time')
        self.assertContains(response, 'Intl.DateTimeFormat')

    # -- manager list + scheduling form --------------------------------------

    def test_manager_list_shows_only_the_viewer_time(self):
        self.client.force_login(self.manager)
        self._set_zone('America/Chicago')
        response = self.client.get(reverse('manager_meetings'))
        # The single time shown is the conversion, in the viewer's zone.
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(CHICAGO_LINE))
        # No scheduled line, and the scheduled-zone rendering of the
        # start appears nowhere on the page.
        self.assertNotContains(response, 'Scheduled time')
        self.assertNotContains(response, SCHEDULED_RENDERING)
        # The old bug: a Chicago-converted time labelled as Taipei.
        self.assertNotContains(response, '8:00 p.m. (Asia/Taipei)')

    def test_manager_form_defaults_to_the_detected_zone(self):
        self.client.force_login(self.manager)
        self._set_zone('Asia/Taipei')
        response = self.client.get(reverse('manager_meetings'))
        self.assertContains(response, '<option value="Asia/Taipei" selected>')
        self.assertContains(response, 'Intl.DateTimeFormat')

    # -- dashboards -----------------------------------------------------------

    def test_student_dashboard_strip_shows_only_the_viewer_time(self):
        self.client.force_login(self.student)
        self._set_zone('America/Chicago')
        response = self.client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Virtual Meetings with Panda Teacher')
        self.assertContains(response, 'Your time: {}'.format(CHICAGO_LINE))
        # The scheduled-zone rendering is not shown on the strip.
        self.assertNotContains(response, SCHEDULED_RENDERING)

    def test_teacher_dashboard_card_shows_next_meeting_in_viewer_zone(self):
        self.client.force_login(self.teacher)
        self._set_zone('Asia/Taipei')
        response = self.client.get(reverse('teacher_dashboard'))
        self.assertContains(response, 'Virtual Meetings')
        self.assertContains(response, 'Next meeting:')
        self.assertContains(response, 'Introduce yourself')
        self.assertContains(response, 'Your time: {}'.format(TAIPEI_LINE))
        # Only ONE time is shown on the card: the start renders
        # exactly once, in the viewer's zone.
        self.assertEqual(
            response.content.decode().count(TAIPEI_LINE), 1)
        self.assertContains(response, 'Intl.DateTimeFormat')
