"""Viewer-timezone regression tests for Panda Teacher meetings.

Cece, Dec 4, 2026 (in Taipei): the meetings page showed her
"Your time: Fri, Dec 4, 2026, 8:00 PM (America/Chicago)", and the
manager list / dashboard strip paired times converted into the
viewer's zone with the SCHEDULED zone's label. These tests pin the
fixed behaviour: every surface formats the scheduled line in the
scheduled zone and the "your time" line in the viewer's detected
zone (the shared viewer_timezone cookie mechanism), and every
meeting page carries the base template's timezone detector.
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
START = datetime(2026, 12, 5, 10, 0, tzinfo=ZoneInfo('Asia/Taipei'))
SCHEDULED_LINE = 'Sat, Dec 5, 2026, 10:00 AM (Asia/Taipei)'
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

    def test_your_time_matches_a_taipei_cookie(self):
        self.client.force_login(self.student)
        self._set_zone('Asia/Taipei')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Scheduled time: <strong>{}</strong>'
                            .format(SCHEDULED_LINE))
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))

    def test_your_time_converts_to_the_viewers_zone(self):
        self.client.force_login(self.student)
        self._set_zone('America/New_York')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(NEW_YORK_LINE))
        # The scheduled line never moves.
        self.assertContains(response, 'Scheduled time: <strong>{}</strong>'
                            .format(SCHEDULED_LINE))

    def test_teacher_on_meetings_page_gets_the_same_fix(self):
        # Cece's report: a teacher account in Taipei saw Chicago too.
        self.client.force_login(self.teacher)
        self._set_zone('Asia/Taipei')
        response = self.client.get(self.home_url)
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))

    # -- meeting room / waiting page ----------------------------------------

    def test_room_waiting_page_uses_the_viewer_zone(self):
        MeetingOptIn.objects.create(meeting=self.meeting, user=self.student)
        self.client.force_login(self.student)
        self._set_zone('Asia/Taipei')
        response = self.client.get(
            reverse('meeting_room', args=[self.meeting.pk]))
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(TAIPEI_LINE))
        self.assertContains(response, 'Intl.DateTimeFormat')

    # -- manager list + scheduling form --------------------------------------

    def test_manager_list_labels_both_zones_correctly(self):
        self.client.force_login(self.manager)
        self._set_zone('America/Chicago')
        response = self.client.get(reverse('manager_meetings'))
        # Scheduled line is the meeting's own zone wall time...
        self.assertContains(response, 'Scheduled time: <strong>{}</strong>'
                            .format(SCHEDULED_LINE))
        # ...and the viewer's line is the conversion, in their zone.
        self.assertContains(response, 'Your time: <strong>{}</strong>'
                            .format(CHICAGO_LINE))
        # The old bug: a Chicago-converted time labelled as Taipei.
        self.assertNotContains(response, '8:00 p.m. (Asia/Taipei)')

    def test_manager_form_defaults_to_the_detected_zone(self):
        self.client.force_login(self.manager)
        self._set_zone('Asia/Taipei')
        response = self.client.get(reverse('manager_meetings'))
        self.assertContains(response, '<option value="Asia/Taipei" selected>')
        self.assertContains(response, 'Intl.DateTimeFormat')

    # -- dashboards -----------------------------------------------------------

    def test_student_dashboard_strip_labels_both_zones(self):
        self.client.force_login(self.student)
        self._set_zone('America/Chicago')
        response = self.client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Virtual Meetings with Panda Teacher')
        self.assertContains(response, SCHEDULED_LINE)
        self.assertContains(response, 'Your time: {}'.format(CHICAGO_LINE))

    def test_teacher_dashboard_card_shows_next_meeting_in_viewer_zone(self):
        self.client.force_login(self.teacher)
        self._set_zone('Asia/Taipei')
        response = self.client.get(reverse('teacher_dashboard'))
        self.assertContains(response, 'Virtual Meetings')
        self.assertContains(response, 'Next meeting:')
        self.assertContains(response, 'Introduce yourself')
        self.assertContains(response, SCHEDULED_LINE)
        self.assertContains(response, 'Your time: {}'.format(TAIPEI_LINE))
        self.assertContains(response, 'Intl.DateTimeFormat')
