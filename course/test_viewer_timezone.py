"""Viewer-local timezone display.

Slot times must render in the zone the viewer is actually in — resolved
from the browser-detected zone (the ``viewer_timezone`` cookie set by
the base template's detection script, or the ``student_timezone``
session value) — not in the course's teacher_timezone. Fallback order:
detected zone, then (on course-scoped pages) the course's zone, then
the project TIME_ZONE. Stored slot instants never change.
"""
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser

from .models import Booking, Course, TimeSlot

CHICAGO = ZoneInfo('America/Chicago')
TAIPEI = ZoneInfo('Asia/Taipei')
NEW_YORK = ZoneInfo('America/New_York')


class ViewerTimezoneDisplayTests(TestCase):
    def setUp(self):
        self.teacher = CustomUser.objects.create_user(
            email='teacher@example.com', password='pw', first_name='Tess',
            last_name='Teacher', is_teacher=True)
        self.student = CustomUser.objects.create_user(
            email='amy@example.com', password='pw', first_name='Amy',
            last_name='Chen')
        self.course = Course.objects.create(
            teacher=self.teacher, title='Private Chinese', description='d',
            price=2000, duration_minutes=60, session_type='private',
            teacher_timezone='America/Chicago')
        # A slot at Sunday 7:00 PM Chicago time, two-plus weeks out so
        # it is always in the future. In Taipei that instant is Monday
        # morning — the cross-date-line case.
        today_chicago = timezone.now().astimezone(CHICAGO).date()
        days_until_sunday = (6 - today_chicago.weekday()) % 7 + 14
        sunday = today_chicago + timedelta(days=days_until_sunday)
        self.slot_start = datetime.combine(sunday, time(19, 0), tzinfo=CHICAGO)
        self.slot = TimeSlot.objects.create(
            course=self.course, start_time=self.slot_start,
            end_time=self.slot_start + timedelta(hours=1), capacity=1)

    # --- Weekly schedule page ----------------------------------------------

    def _schedule(self, zone_name=None, use_session=False):
        if zone_name and use_session:
            session = self.client.session
            session['student_timezone'] = zone_name
            session.save()
        elif zone_name:
            self.client.cookies['viewer_timezone'] = zone_name
        # Ask for the week (Monday) containing the slot's date in the
        # zone being tested, so the slot is inside the rendered grid.
        zone = ZoneInfo(zone_name) if zone_name else CHICAGO
        local_date = self.slot_start.astimezone(zone).date()
        monday = local_date - timedelta(days=local_date.weekday())
        return self.client.get(
            reverse('course:weekly_schedule', args=[self.course.pk]),
            {'start': monday.isoformat()})

    def _schedule_cell(self, response):
        for row in response.context['hours']:
            for cell in row['cells']:
                if cell['slot'] is not None and cell['slot'].pk == self.slot.pk:
                    return row, cell
        return None, None

    def test_schedule_renders_slot_in_taipei_time_across_date_line(self):
        # The scenario itself: Sunday evening in Chicago is Monday in
        # Taipei.
        self.assertEqual(self.slot_start.weekday(), 6)
        taipei_start = self.slot_start.astimezone(TAIPEI)
        self.assertEqual(taipei_start.weekday(), 0)
        self.client.force_login(self.student)
        response = self._schedule('Asia/Taipei')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['student_timezone'], 'Asia/Taipei')
        self.assertContains(response, 'local time:</strong> Asia/Taipei')
        row, cell = self._schedule_cell(response)
        self.assertIsNotNone(cell)
        # The slot lands in the MONDAY column at the Taipei wall time.
        self.assertEqual(cell['date'], taipei_start.date())
        self.assertEqual(cell['date'].weekday(), 0)
        self.assertEqual(cell['local_start'], taipei_start)
        self.assertEqual(row['hour'], taipei_start.hour)

    def test_schedule_renders_slot_in_new_york_time(self):
        self.client.force_login(self.student)
        response = self._schedule('America/New_York')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['student_timezone'], 'America/New_York')
        self.assertContains(response, 'local time:</strong> America/New_York')
        row, cell = self._schedule_cell(response)
        self.assertIsNotNone(cell)
        expected = self.slot_start.astimezone(NEW_YORK)
        self.assertEqual(cell['local_start'], expected)
        self.assertEqual(cell['date'], expected.date())
        self.assertEqual(row['hour'], expected.hour)

    def test_schedule_uses_session_zone_when_no_cookie(self):
        self.client.force_login(self.student)
        response = self._schedule('Asia/Taipei', use_session=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['student_timezone'], 'Asia/Taipei')
        _row, cell = self._schedule_cell(response)
        self.assertIsNotNone(cell)
        self.assertEqual(
            cell['local_start'], self.slot_start.astimezone(TAIPEI))

    def test_schedule_falls_back_to_course_zone_without_detection(self):
        self.client.force_login(self.student)
        response = self._schedule()
        self.assertEqual(response.status_code, 200)
        # Course-scoped page: no detected zone -> the course's zone.
        self.assertEqual(
            response.context['student_timezone'], 'America/Chicago')
        self.assertContains(response, 'local time:</strong> America/Chicago')
        row, cell = self._schedule_cell(response)
        self.assertIsNotNone(cell)
        # Sunday column, 7 PM — the Chicago wall time.
        self.assertEqual(cell['date'], self.slot_start.date())
        self.assertEqual(cell['date'].weekday(), 6)
        self.assertEqual(cell['local_start'], self.slot_start)
        self.assertEqual(row['hour'], 19)

    # --- Manage Tutoring Classes page ----------------------------------------

    def _manage_course(self, response):
        for course in response.context['courses']:
            if course.pk == self.course.pk:
                return course
        self.fail('course not in Manage page context')

    def test_manage_page_lists_slots_in_taipei_time(self):
        self.client.force_login(self.teacher)
        self.client.cookies['viewer_timezone'] = 'Asia/Taipei'
        response = self.client.get(reverse('teacher_course_bookings'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '(Asia/Taipei)')
        course = self._manage_course(response)
        self.assertEqual(course.timezone_name, 'Asia/Taipei')
        slot = course.upcoming_slots[0]
        self.assertEqual(slot.pk, self.slot.pk)
        self.assertEqual(
            slot.local_start, self.slot_start.astimezone(TAIPEI))
        self.assertEqual(
            slot.local_end,
            (self.slot_start + timedelta(hours=1)).astimezone(TAIPEI))

    def test_manage_page_lists_slots_in_new_york_time(self):
        self.client.force_login(self.teacher)
        self.client.cookies['viewer_timezone'] = 'America/New_York'
        response = self.client.get(reverse('teacher_course_bookings'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '(America/New_York)')
        course = self._manage_course(response)
        self.assertEqual(course.timezone_name, 'America/New_York')
        slot = course.upcoming_slots[0]
        self.assertEqual(
            slot.local_start, self.slot_start.astimezone(NEW_YORK))

    def test_manage_page_falls_back_to_course_zone_without_detection(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse('teacher_course_bookings'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '(America/Chicago)')
        course = self._manage_course(response)
        self.assertEqual(course.timezone_name, 'America/Chicago')
        slot = course.upcoming_slots[0]
        self.assertEqual(slot.local_start, self.slot_start)

    # --- Student "my bookings" page ------------------------------------------

    def test_my_bookings_renders_slot_time_in_viewer_zone(self):
        Booking.objects.create(
            student=self.student, timeslot=self.slot, status='confirmed')
        self.client.force_login(self.student)
        self.client.cookies['viewer_timezone'] = 'Asia/Taipei'
        response = self.client.get(reverse('course:my_bookings'))
        self.assertEqual(response.status_code, 200)
        taipei_start = self.slot_start.astimezone(TAIPEI)
        # booking_card.html renders "M d, Y · g:i A" via the date
        # filter, which uses the activated (viewer) zone.
        self.assertContains(
            response, taipei_start.strftime('%b %d, %Y'))
        self.assertContains(
            response,
            taipei_start.strftime('%I:%M %p').lstrip('0'))

    # --- Add / Edit form Time zone defaults -----------------------------------

    def test_add_form_timezone_defaults_to_viewer_zone(self):
        self.client.force_login(self.teacher)
        self.client.cookies['viewer_timezone'] = 'Asia/Taipei'
        response = self.client.get(
            reverse('course:timeslot_add', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['form'].fields['slot_timezone'].initial,
            'Asia/Taipei')

    def test_add_form_timezone_defaults_to_course_zone_without_detection(self):
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_add', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['form'].fields['slot_timezone'].initial,
            'America/Chicago')

    def test_edit_form_prefills_slot_values_in_viewer_zone(self):
        self.client.force_login(self.teacher)
        self.client.cookies['viewer_timezone'] = 'Asia/Taipei'
        response = self.client.get(
            reverse('course:timeslot_edit', args=[self.slot.pk]))
        self.assertEqual(response.status_code, 200)
        taipei_start = self.slot_start.astimezone(TAIPEI)
        taipei_end = (self.slot_start + timedelta(hours=1)).astimezone(TAIPEI)
        self.assertContains(
            response, f'value="{taipei_start.date().isoformat()}"')
        self.assertContains(
            response, f'value="{taipei_start.strftime("%H:%M")}"')
        self.assertContains(
            response, f'value="{taipei_end.strftime("%H:%M")}"')
        self.assertEqual(
            response.context['form'].fields['slot_timezone'].initial,
            'Asia/Taipei')

    # --- Robustness -------------------------------------------------------------

    def test_invalid_cookie_zone_never_breaks_pages(self):
        self.client.force_login(self.student)
        self.client.cookies['viewer_timezone'] = 'Not/AZone'
        response = self._schedule()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['student_timezone'], 'America/Chicago')
        self.client.force_login(self.teacher)
        response = self.client.get(reverse('teacher_course_bookings'))
        self.assertEqual(response.status_code, 200)


class TimezoneSelfCorrectionTests(TestCase):
    """The detected zone must follow the viewer when they travel: a
    ``viewer_timezone`` cookie written in one city is replaced as soon
    as the browser reports another zone, the fresh cookie outranks a
    stale session value, and the set-timezone endpoint re-stamps the
    cookie from the server side so the correction sticks."""

    def setUp(self):
        self.teacher = CustomUser.objects.create_user(
            email='tess@example.com', password='<redacted>', first_name='Tess',
            last_name='Teacher', is_teacher=True)
        self.student = CustomUser.objects.create_user(
            email='bob@example.com', password='<redacted>', first_name='Bob',
            last_name='Chen')
        self.course = Course.objects.create(
            teacher=self.teacher, title='Private Chinese', description='d',
            price=2000, duration_minutes=60, session_type='private',
            teacher_timezone='America/Chicago')
        today_chicago = timezone.now().astimezone(CHICAGO).date()
        days_until_sunday = (6 - today_chicago.weekday()) % 7 + 14
        sunday = today_chicago + timedelta(days=days_until_sunday)
        self.slot_start = datetime.combine(sunday, time(19, 0), tzinfo=CHICAGO)
        self.slot = TimeSlot.objects.create(
            course=self.course, start_time=self.slot_start,
            end_time=self.slot_start + timedelta(hours=1), capacity=1)

    def test_get_viewer_timezone_prefers_changed_cookie_to_stale_session(self):
        from django.test import RequestFactory

        from .timezone_utils import get_viewer_timezone

        request = RequestFactory().get('/')
        # Cookie already corrected to the travel destination; the
        # session still holds the zone from home.
        request.COOKIES['viewer_timezone'] = 'Asia/Taipei'
        request.session = {'student_timezone': 'America/Chicago'}
        name, zone = get_viewer_timezone(request)
        self.assertEqual(name, 'Asia/Taipei')
        self.assertEqual(zone, TAIPEI)

    def test_schedule_uses_changed_cookie_over_stale_session(self):
        self.client.force_login(self.student)
        session = self.client.session
        session['student_timezone'] = 'America/Chicago'
        session.save()
        self.client.cookies['viewer_timezone'] = 'Asia/Taipei'
        taipei_start = self.slot_start.astimezone(TAIPEI)
        monday = taipei_start.date() - timedelta(
            days=taipei_start.date().weekday())
        response = self.client.get(
            reverse('course:weekly_schedule', args=[self.course.pk]),
            {'start': monday.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['student_timezone'], 'Asia/Taipei')
        self.assertContains(response, 'local time:</strong> Asia/Taipei')

    def test_set_timezone_endpoint_sets_session_and_cookie(self):
        self.client.force_login(self.student)
        response = self.client.post(
            reverse('course:set_student_timezone'),
            data=json.dumps({'timezone': 'Asia/Taipei'}),
            content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.session['student_timezone'], 'Asia/Taipei')
        cookie = response.cookies['viewer_timezone']
        self.assertEqual(cookie.value, 'Asia/Taipei')
        self.assertEqual(cookie['path'], '/')
        # And the stamped cookie is honoured on the next request.
        response = self.client.get(
            reverse('course:weekly_schedule', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['student_timezone'], 'Asia/Taipei')

    def test_detector_snippet_ships_self_correction_logic(self):
        # The base template (which every page extends) must carry the
        # update-on-change detector: per-transition reload guard, and
        # no trace of the old zone-keyed guard.
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'pandaspeak_tz_reload_guard')
        self.assertContains(response, 'Intl.DateTimeFormat')
        self.assertNotContains(response, 'pandaspeak_tz_reloaded')
