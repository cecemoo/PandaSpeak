"""Tests for managing time slots on existing tutoring courses.

Covers the Manage Tutoring Classes additions: the single merged "Add Time
Slots" form (one slot; the same session on extra weekdays of the same week
when days are checked; a weekly series when a repeat-until date is set),
the standalone date-range generate endpoint, extending an existing
slot's end time, and editing an existing slot — owner-only, with overlap
protection and bookings left intact.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser

from .models import Booking, Course, TimeSlot


class ManageTimeSlotTests(TestCase):
    def setUp(self):
        self.teacher = CustomUser.objects.create_user(
            email='teacher@example.com', password='pw', first_name='Tess',
            last_name='Teacher', is_teacher=True)
        self.other_teacher = CustomUser.objects.create_user(
            email='other@example.com', password='pw', first_name='Otto',
            last_name='Other', is_teacher=True)
        self.student = CustomUser.objects.create_user(
            email='amy@example.com', password='pw', first_name='Amy',
            last_name='Chen')
        self.course = Course.objects.create(
            teacher=self.teacher, title='Private Chinese', description='d',
            price=2000, duration_minutes=60, session_type='private',
            teacher_timezone='America/Chicago')
        self.other_course = Course.objects.create(
            teacher=self.other_teacher, title='Not Yours', description='d',
            price=2000, duration_minutes=60, session_type='private',
            teacher_timezone='America/Chicago')

    def _future_local(self, days=7, hour=10, minute=0):
        base = timezone.localtime(timezone.now() + timedelta(days=days))
        return base.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def _slot(self, course=None, start=None, minutes=60, capacity=1):
        course = course or self.course
        start = start or self._future_local()
        return TimeSlot.objects.create(
            course=course, start_time=start,
            end_time=start + timedelta(minutes=minutes), capacity=capacity)

    def _form_value(self, dt):
        return dt.strftime('%Y-%m-%dT%H:%M')

    def _session_post(self, start, end=None, **extra):
        """POST data in the Add Time Slots form's shape: one session date
        plus separate start/end clock times. ``start``/``end`` are aware
        local datetimes whose date and wall times fill the three fields
        (the form interprets them in the course's zone, or in
        ``slot_timezone`` when passed via extra)."""
        end = end or start + timedelta(hours=1)
        data = {'capacity': 1,
                'session_date': start.date().isoformat(),
                'start_time': start.strftime('%H:%M'),
                'end_time': end.strftime('%H:%M')}
        data.update(extra)
        return data

    def _next_weekday(self, weekday, hour=10):
        """Aware local datetime (10:00) on the next occurrence of the given
        weekday (0=Monday), at least one day in the future."""
        today = timezone.localtime(timezone.now()).date()
        delta = (weekday - today.weekday()) % 7 or 7
        day = today + timedelta(days=delta)
        base = timezone.localtime(timezone.now())
        return base.replace(
            year=day.year, month=day.month, day=day.day,
            hour=hour, minute=0, second=0, microsecond=0)

    # --- Add a single time slot -------------------------------------------

    def test_teacher_adds_slot_to_own_course(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(start))
        self.assertEqual(response.status_code, 302)
        slot = self.course.time_slots.get()
        self.assertEqual(
            timezone.localtime(slot.start_time).strftime('%Y-%m-%dT%H:%M'),
            self._form_value(start))

    def test_add_slot_from_manage_page_redirects_back_there(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        manage_url = reverse('teacher_course_bookings')
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(start, next=manage_url))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, manage_url)

    def test_teacher_cannot_add_slot_to_another_teachers_course(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.other_course.pk]),
            self._session_post(start))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.other_course.time_slots.count(), 0)

    def test_overlapping_slot_is_rejected(self):
        existing = self._slot()
        self.client.force_login(self.teacher)
        start = timezone.localtime(existing.start_time) + timedelta(minutes=30)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(start))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'overlaps an existing time slot')
        self.assertEqual(self.course.time_slots.count(), 1)

    # --- Overlap check: exact behaviour (Cece's Dec 28 report) --------------
    # Cece entered 2026-12-28 (a Monday), 15:00-21:00 Asia/Taipei with the
    # Monday box checked and got the overlap error. These tests pin down
    # that the check compares correctly-zoned instants, uses exclusive
    # bounds, only looks at the same course, never collides the base slot
    # with itself via the Monday checkbox — and that the error now names
    # the conflicting slot in the selected time zone.

    def _cece_post(self, course):
        return self.client.post(
            reverse('course:timeslot_add', args=[course.pk]),
            {'capacity': 1,
             'session_date': '2026-12-28',
             'start_time': '15:00',
             'end_time': '21:00',
             'slot_timezone': 'Asia/Taipei',
             'extra_days': ['0']})  # Monday — Dec 28, 2026 is a Monday

    def test_cece_scenario_without_existing_slots_succeeds(self):
        self.client.force_login(self.teacher)
        response = self._cece_post(self.course)
        self.assertEqual(response.status_code, 302)
        # Exactly one slot: the checked Monday is the session's own day
        # and must not be added twice or validated against itself.
        slot = self.course.time_slots.get()
        # 15:00-21:00 in Taipei is 07:00-13:00 UTC.
        self.assertEqual(
            slot.start_time, datetime(2026, 12, 28, 7, 0, tzinfo=ZoneInfo('UTC')))
        self.assertEqual(
            slot.end_time, datetime(2026, 12, 28, 13, 0, tzinfo=ZoneInfo('UTC')))

    def test_overlap_error_names_conflicting_slot_in_selected_zone(self):
        taipei = ZoneInfo('Asia/Taipei')
        self._slot(
            start=datetime(2026, 12, 28, 19, 0, tzinfo=taipei), minutes=60)
        self.client.force_login(self.teacher)
        response = self._cece_post(self.course)
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'overlaps an existing time slot for this course '
            '(Mon, Dec 28, 2026, 7:00 PM – 8:00 PM Taipei)')
        self.assertEqual(self.course.time_slots.count(), 1)

    def test_slot_ending_exactly_at_new_start_is_not_an_overlap(self):
        taipei = ZoneInfo('Asia/Taipei')
        self._slot(
            start=datetime(2026, 12, 28, 14, 0, tzinfo=taipei), minutes=60)
        self.client.force_login(self.teacher)
        response = self._cece_post(self.course)
        self.assertEqual(response.status_code, 302)

    def test_slot_starting_exactly_at_new_end_is_not_an_overlap(self):
        taipei = ZoneInfo('Asia/Taipei')
        self._slot(
            start=datetime(2026, 12, 28, 21, 0, tzinfo=taipei), minutes=60)
        self.client.force_login(self.teacher)
        response = self._cece_post(self.course)
        self.assertEqual(response.status_code, 302)

    def test_overlap_on_another_course_does_not_block(self):
        taipei = ZoneInfo('Asia/Taipei')
        self._slot(
            course=self.other_course,
            start=datetime(2026, 12, 28, 16, 0, tzinfo=taipei), minutes=60)
        self.client.force_login(self.teacher)
        response = self._cece_post(self.course)
        self.assertEqual(response.status_code, 302)

    # --- Merged form: extra weekdays within the same week -------------------

    def test_merged_form_without_extra_fields_adds_single_slot(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(start, repeat_until='', extra_days=[]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.course.time_slots.count(), 1)

    def test_extra_days_add_same_week_sessions_in_selected_zone(self):
        self.client.force_login(self.teacher)
        taipei = ZoneInfo('Asia/Taipei')
        today_tp = timezone.now().astimezone(taipei).date()
        monday = today_tp + timedelta(days=(0 - today_tp.weekday()) % 7 or 7)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            {'capacity': 1,
             'session_date': monday.isoformat(),
             'start_time': '10:00',
             'end_time': '11:00',
             'slot_timezone': 'Asia/Taipei',
             # Monday is the session's own day — it must not be duplicated.
             'extra_days': ['0', '2', '4']})
        self.assertEqual(response.status_code, 302)
        slots = list(self.course.time_slots.order_by('start_time'))
        self.assertEqual(len(slots), 3)
        expected_dates = [
            monday, monday + timedelta(days=2), monday + timedelta(days=4)]
        for slot, expected_date in zip(slots, expected_dates):
            local = slot.start_time.astimezone(taipei)
            self.assertEqual(local.date(), expected_date)
            self.assertEqual(local.time(), time(10, 0))
            self.assertEqual(
                slot.end_time - slot.start_time, timedelta(hours=1))

    def test_extra_days_before_session_date_are_not_added(self):
        self.client.force_login(self.teacher)
        wednesday = self._next_weekday(2)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            # Monday of the same week is before the session date; Friday
            # is after it.
            self._session_post(wednesday, extra_days=['0', '4']))
        self.assertEqual(response.status_code, 302)
        dates = sorted(
            timezone.localtime(s.start_time).date()
            for s in self.course.time_slots.all())
        self.assertEqual(
            dates, [wednesday.date(), wednesday.date() + timedelta(days=2)])

    def test_overlapping_extra_day_is_skipped_and_reported(self):
        monday = self._next_weekday(0)
        self._slot(start=monday + timedelta(days=2))  # existing Wed 10:00
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(monday, extra_days=['2', '4']))
        self.assertEqual(response.status_code, 302)
        # Base Monday + Friday added; Wednesday skipped (overlap) — plus
        # the pre-existing Wednesday slot.
        self.assertEqual(self.course.time_slots.count(), 3)
        msgs = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any('2 new time slot(s) added' in m for m in msgs), msgs)
        self.assertTrue(
            any('skipped' in m and 'overlap' in m for m in msgs), msgs)

    # --- Merged form: repeat-until weekly series ----------------------------

    def test_repeat_until_alone_creates_weekly_series(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        repeat_until = start.date() + timedelta(days=14)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(start, repeat_until=repeat_until.isoformat()))
        self.assertEqual(response.status_code, 302)
        slots = list(self.course.time_slots.order_by('start_time'))
        self.assertEqual(len(slots), 3)
        expected_days = [start.date() + timedelta(days=7 * i) for i in range(3)]
        self.assertEqual(
            [timezone.localtime(s.start_time).date() for s in slots],
            expected_days)
        for slot in slots:
            self.assertEqual(
                slot.end_time - slot.start_time, timedelta(hours=1))

    def test_extra_days_with_repeat_until_creates_multiweek_pattern(self):
        self.client.force_login(self.teacher)
        monday = self._next_weekday(0)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(
                monday, extra_days=['2'],
                repeat_until=(monday.date() + timedelta(days=14)).isoformat()))
        self.assertEqual(response.status_code, 302)
        dates = sorted(
            timezone.localtime(s.start_time).date()
            for s in self.course.time_slots.all())
        base = monday.date()
        self.assertEqual(dates, [
            base, base + timedelta(days=2), base + timedelta(days=7),
            base + timedelta(days=9), base + timedelta(days=14)])

    def test_repeat_until_before_session_date_is_rejected(self):
        self.client.force_login(self.teacher)
        start = self._future_local()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(
                start,
                repeat_until=(start.date() - timedelta(days=1)).isoformat()))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'must be on or after the session date')
        self.assertEqual(self.course.time_slots.count(), 0)

    def test_merged_form_series_first_slot_overlap_is_rejected(self):
        start = self._future_local()
        self._slot(start=start)
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            self._session_post(
                start,
                repeat_until=(start.date() + timedelta(days=14)).isoformat(),
                extra_days=[str(start.weekday())]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'overlaps an existing time slot')
        self.assertEqual(self.course.time_slots.count(), 1)

    def test_merged_form_renders_weekdays_in_main_form_and_repeat_until(self):
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_add', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Time Slots')
        self.assertContains(response, 'name="extra_days"')
        self.assertContains(
            response, 'Also add this session on these days of the same week')
        self.assertContains(response, 'name="repeat_until"')
        self.assertContains(response, 'Repeat weekly until')
        # The weekday checkboxes live in the main form now — the old
        # "Repeat this session" fieldset is gone, and the days come before
        # the repeat-until field.
        self.assertNotContains(response, 'Repeat this session (optional)')
        body = response.content.decode()
        self.assertLess(
            body.index('name="extra_days"'), body.index('name="repeat_until"'))

    # --- Time zone field -----------------------------------------------------

    def test_add_slot_with_selected_timezone_stores_correct_instant(self):
        self.client.force_login(self.teacher)
        taipei = ZoneInfo('Asia/Taipei')
        day = (timezone.now() + timedelta(days=7)).astimezone(taipei).date()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            {'capacity': 1,
             'session_date': day.isoformat(),
             'start_time': '10:00',
             'end_time': '11:00',
             'slot_timezone': 'Asia/Taipei'})
        self.assertEqual(response.status_code, 302)
        slot = self.course.time_slots.get()
        expected_start = datetime.combine(day, time(10, 0), tzinfo=taipei)
        self.assertEqual(slot.start_time, expected_start)
        self.assertEqual(slot.end_time, expected_start + timedelta(hours=1))
        # The field governs the added slots only — the course keeps its zone.
        self.course.refresh_from_db()
        self.assertEqual(self.course.teacher_timezone, 'America/Chicago')

    def test_series_respects_selected_timezone(self):
        self.client.force_login(self.teacher)
        taipei = ZoneInfo('Asia/Taipei')
        day = (timezone.now() + timedelta(days=7)).astimezone(taipei).date()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            {'capacity': 1,
             'session_date': day.isoformat(),
             'start_time': '10:00',
             'end_time': '11:00',
             'slot_timezone': 'Asia/Taipei',
             'repeat_until': (day + timedelta(days=14)).isoformat()})
        self.assertEqual(response.status_code, 302)
        slots = list(self.course.time_slots.order_by('start_time'))
        self.assertEqual(len(slots), 3)
        for i, slot in enumerate(slots):
            expected = datetime.combine(
                day + timedelta(days=7 * i), time(10, 0), tzinfo=taipei)
            self.assertEqual(slot.start_time, expected)
            self.assertEqual(slot.end_time, expected + timedelta(hours=1))

    def test_merged_form_renders_timezone_and_weekday_fields(self):
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_add', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="slot_timezone"')
        self.assertContains(response, 'Time zone')
        self.assertContains(response, 'name="extra_days"')
        self.assertContains(
            response, 'also added on each checked day later in the same week')
        self.assertContains(response, 'Repeat weekly until')

    # --- Slots beyond the course's stored dates (regression) ----------------
    # The course below "ran" 60→30 days ago: its stored end_date is in the
    # past. Adding new sessions after that date is the Add Time Slots
    # form's whole purpose — the base TimeSlotForm's course-date-range
    # check must not fire in this flow (it still applies to the base form).

    def _dated_course(self):
        today = timezone.localdate()
        return Course.objects.create(
            teacher=self.teacher, title='Dated Course', description='d',
            price=2000, duration_minutes=60, session_type='private',
            teacher_timezone='America/Chicago',
            start_date=today - timedelta(days=60),
            end_date=today - timedelta(days=30))

    def test_add_single_slot_after_course_end_date_succeeds(self):
        course = self._dated_course()
        original_end_date = course.end_date
        self.client.force_login(self.teacher)
        start = self._future_local()
        self.assertGreater(start.date(), original_end_date)
        response = self.client.post(
            reverse('course:timeslot_add', args=[course.pk]),
            self._session_post(start))
        self.assertEqual(response.status_code, 302)
        slot = course.time_slots.get()
        self.assertEqual(timezone.localtime(slot.start_time), start)
        # The course record itself is left untouched: end_date drives no
        # display, booking, or "ended" logic anywhere on the site.
        course.refresh_from_db()
        self.assertEqual(course.end_date, original_end_date)

    def test_extra_days_after_course_end_date_succeed(self):
        course = self._dated_course()
        self.client.force_login(self.teacher)
        monday = self._next_weekday(0)
        self.assertGreater(monday.date(), course.end_date)
        response = self.client.post(
            reverse('course:timeslot_add', args=[course.pk]),
            self._session_post(monday, extra_days=['2', '4']))
        self.assertEqual(response.status_code, 302)
        dates = sorted(
            timezone.localtime(s.start_time).date()
            for s in course.time_slots.all())
        base = monday.date()
        self.assertEqual(
            dates, [base, base + timedelta(days=2), base + timedelta(days=4)])

    def test_repeat_until_after_course_end_date_succeeds(self):
        course = self._dated_course()
        self.client.force_login(self.teacher)
        start = self._future_local()
        self.assertGreater(start.date(), course.end_date)
        response = self.client.post(
            reverse('course:timeslot_add', args=[course.pk]),
            self._session_post(
                start,
                repeat_until=(start.date() + timedelta(days=14)).isoformat()))
        self.assertEqual(response.status_code, 302)
        slots = list(course.time_slots.order_by('start_time'))
        self.assertEqual(len(slots), 3)
        self.assertEqual(
            [timezone.localtime(s.start_time).date() for s in slots],
            [start.date() + timedelta(days=7 * i) for i in range(3)])

    def test_overlap_still_rejected_after_course_end_date(self):
        course = self._dated_course()
        existing = self._slot(course=course)
        self.client.force_login(self.teacher)
        start = timezone.localtime(existing.start_time) + timedelta(minutes=30)
        response = self.client.post(
            reverse('course:timeslot_add', args=[course.pk]),
            self._session_post(start))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'overlaps an existing time slot')
        self.assertEqual(course.time_slots.count(), 1)

    def test_base_timeslot_form_still_enforces_course_date_range(self):
        # Scoping guard: only the Add Time Slots subclass drops the
        # course-date-range check; the base form keeps it.
        from .forms import TimeSlotForm
        course = self._dated_course()
        start = self._future_local()
        form = TimeSlotForm(
            {'capacity': 1,
             'start_time': self._form_value(start),
             'end_time': self._form_value(start + timedelta(hours=1))},
            course=course)
        self.assertFalse(form.is_valid())
        self.assertIn('must be on or before', str(form.errors))

    # --- Session date + separate start/end time fields -----------------------

    def test_merged_form_renders_date_and_separate_time_fields(self):
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_add', args=[self.course.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="session_date"')
        self.assertContains(response, 'Session date')
        self.assertContains(response, 'name="start_time"')
        self.assertContains(response, 'name="end_time"')
        self.assertContains(response, 'Same day as the session date above')
        body = response.content.decode()
        self.assertLess(
            body.index('name="session_date"'), body.index('name="start_time"'))
        self.assertLess(
            body.index('name="start_time"'), body.index('name="end_time"'))

    def test_date_and_times_combine_in_selected_zone(self):
        # 07:00 in Taipei is 23:00 UTC the previous day — if the date and
        # times were combined in the wrong zone, the stored slot would
        # land on a different local date/time.
        self.client.force_login(self.teacher)
        taipei = ZoneInfo('Asia/Taipei')
        day = (timezone.now() + timedelta(days=7)).astimezone(taipei).date()
        response = self.client.post(
            reverse('course:timeslot_add', args=[self.course.pk]),
            {'capacity': 1,
             'session_date': day.isoformat(),
             'start_time': '07:00',
             'end_time': '08:30',
             'slot_timezone': 'Asia/Taipei'})
        self.assertEqual(response.status_code, 302)
        slot = self.course.time_slots.get()
        self.assertEqual(
            slot.start_time, datetime.combine(day, time(7, 0), tzinfo=taipei))
        self.assertEqual(
            slot.end_time, datetime.combine(day, time(8, 30), tzinfo=taipei))
        local = slot.start_time.astimezone(taipei)
        self.assertEqual(local.date(), day)
        self.assertEqual(local.time(), time(7, 0))

    # --- Generate slots across a date range --------------------------------

    def test_generate_more_timeslots_creates_slots(self):
        self.client.force_login(self.teacher)
        day = (timezone.localtime(timezone.now()) + timedelta(days=7)).date()
        response = self.client.post(
            reverse('course:generate_more_timeslots', args=[self.course.pk]),
            {'start_date': day.isoformat(), 'end_date': day.isoformat(),
             'available_days': [str(day.weekday())],
             'daily_start_time': '09:00', 'daily_end_time': '11:00',
             'capacity': 1})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.course.time_slots.count(), 2)

    def test_generate_more_timeslots_other_teacher_404(self):
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:generate_more_timeslots', args=[self.other_course.pk]))
        self.assertEqual(response.status_code, 404)

    # --- Extend an existing slot -------------------------------------------

    def test_extend_slot_pushes_end_time_later(self):
        slot = self._slot()
        original_start, original_end = slot.start_time, slot.end_time
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[slot.pk]),
            {'extra_minutes': 30})
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.start_time, original_start)
        self.assertEqual(slot.end_time, original_end + timedelta(minutes=30))

    def test_extend_booked_slot_keeps_booking_intact(self):
        slot = self._slot()
        booking = Booking.objects.create(
            student=self.student, timeslot=slot, status='confirmed')
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[slot.pk]),
            {'extra_minutes': 45})
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        slot.refresh_from_db()
        self.assertEqual(booking.status, 'confirmed')
        self.assertEqual(booking.timeslot_id, slot.pk)
        self.assertEqual(
            slot.end_time - slot.start_time, timedelta(minutes=105))

    def test_extend_another_teachers_slot_404(self):
        slot = self._slot(course=self.other_course)
        original_end = slot.end_time
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[slot.pk]),
            {'extra_minutes': 30})
        self.assertEqual(response.status_code, 404)
        slot.refresh_from_db()
        self.assertEqual(slot.end_time, original_end)

    def test_extend_into_next_slot_is_rejected(self):
        start = self._future_local()
        first = self._slot(start=start)
        self._slot(start=start + timedelta(hours=1))
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[first.pk]),
            {'extra_minutes': 30})
        self.assertEqual(response.status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.end_time, start + timedelta(hours=1))

    def test_extend_finished_slot_is_rejected(self):
        past_start = timezone.now() - timedelta(days=1)
        slot = self._slot(start=past_start)
        original_end = slot.end_time
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[slot.pk]),
            {'extra_minutes': 30})
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.end_time, original_end)

    def test_extend_rejects_invalid_minutes(self):
        slot = self._slot()
        original_end = slot.end_time
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_extend', args=[slot.pk]),
            {'extra_minutes': 'abc'})
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.end_time, original_end)

    # --- Edit an existing slot ----------------------------------------------

    def _edit_post(self, slot, start, end=None, **extra):
        """POST data in the Edit Time Slot form's shape: one session date
        plus separate start/end clock times. ``start``/``end`` are aware
        local datetimes whose date and wall times fill the three fields
        (interpreted in the course's zone, or in ``slot_timezone`` when
        passed via extra)."""
        end = end or start + timedelta(hours=1)
        data = {'capacity': slot.capacity,
                'session_date': start.date().isoformat(),
                'start_time': start.strftime('%H:%M'),
                'end_time': end.strftime('%H:%M')}
        data.update(extra)
        return data

    def test_edit_slot_changes_date_and_times_in_selected_zone(self):
        slot = self._slot()
        self.client.force_login(self.teacher)
        taipei = ZoneInfo('Asia/Taipei')
        day = (timezone.now() + timedelta(days=10)).astimezone(taipei).date()
        manage_url = reverse('teacher_course_bookings')
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            {'capacity': 1,
             'session_date': day.isoformat(),
             'start_time': '15:00',
             'end_time': '16:30',
             'slot_timezone': 'Asia/Taipei',
             'next': manage_url})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, manage_url)
        slot.refresh_from_db()
        self.assertEqual(
            slot.start_time, datetime.combine(day, time(15, 0), tzinfo=taipei))
        self.assertEqual(
            slot.end_time, datetime.combine(day, time(16, 30), tzinfo=taipei))
        msgs = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any('updated' in m for m in msgs), msgs)

    def test_edit_page_prefills_current_values(self):
        start = self._future_local()  # 10:00 in the course's zone, +7 days
        slot = self._slot(start=start)
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_edit', args=[slot.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Time Slot')
        self.assertContains(response, f'value="{start.date().isoformat()}"')
        self.assertContains(response, 'value="10:00"')
        self.assertContains(response, 'value="11:00"')
        self.assertContains(response, 'name="slot_timezone"')

    def test_edit_another_teachers_slot_404(self):
        slot = self._slot(course=self.other_course)
        original_start, original_end = slot.start_time, slot.end_time
        self.client.force_login(self.teacher)
        response = self.client.get(
            reverse('course:timeslot_edit', args=[slot.pk]))
        self.assertEqual(response.status_code, 404)
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, self._future_local(days=9)))
        self.assertEqual(response.status_code, 404)
        slot.refresh_from_db()
        self.assertEqual(slot.start_time, original_start)
        self.assertEqual(slot.end_time, original_end)

    def test_edit_into_another_slot_rejected_with_named_conflict(self):
        first = self._slot()  # 10:00–11:00 in the course's zone
        second = self._slot(start=self._future_local(hour=13))  # 13:00–14:00
        original_start, original_end = second.start_time, second.end_time
        self.client.force_login(self.teacher)
        # Move the second slot to 10:30 — inside the first slot.
        response = self.client.post(
            reverse('course:timeslot_edit', args=[second.pk]),
            self._edit_post(
                second,
                timezone.localtime(first.start_time) + timedelta(minutes=30)))
        self.assertEqual(response.status_code, 200)
        chicago = ZoneInfo('America/Chicago')
        local_start = first.start_time.astimezone(chicago)
        local_end = first.end_time.astimezone(chicago)
        clock = '%I:%M %p'
        expected = (
            'overlaps an existing time slot for this course '
            f"({local_start.strftime('%a, %b')} {local_start.day}, "
            f"{local_start.year}, {local_start.strftime(clock).lstrip('0')} – "
            f"{local_end.strftime(clock).lstrip('0')} Chicago)")
        self.assertContains(response, expected)
        second.refresh_from_db()
        self.assertEqual(second.start_time, original_start)
        self.assertEqual(second.end_time, original_end)

    def test_edit_with_unchanged_times_does_not_flag_self_overlap(self):
        start = self._future_local()
        slot = self._slot(start=start)
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, start))
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.start_time, start)
        self.assertEqual(slot.end_time, start + timedelta(hours=1))

    def test_edit_capacity_below_booked_count_is_rejected(self):
        group_course = Course.objects.create(
            teacher=self.teacher, title='Group Chinese', description='d',
            price=2000, duration_minutes=60, session_type='group',
            max_students=6, teacher_timezone='America/Chicago')
        slot = self._slot(course=group_course, capacity=5)
        for i in range(3):
            student = CustomUser.objects.create_user(
                email=f'groupstudent{i}@example.com', password='pw')
            Booking.objects.create(
                student=student, timeslot=slot, status='confirmed')
        self.client.force_login(self.teacher)
        start = timezone.localtime(slot.start_time)
        # Capacity 2 passes the form's group minimum but is below the 3
        # students already booked — the booked-count guard must reject it.
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, start, capacity=2))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already booked on this time slot')
        slot.refresh_from_db()
        self.assertEqual(slot.capacity, 5)
        # Capacity equal to the booked count is fine.
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, start, capacity=3))
        self.assertEqual(response.status_code, 302)
        slot.refresh_from_db()
        self.assertEqual(slot.capacity, 3)

    def test_booked_slot_edit_keeps_booking_attached(self):
        slot = self._slot()
        booking = Booking.objects.create(
            student=self.student, timeslot=slot, status='confirmed')
        self.client.force_login(self.teacher)
        # The edit page warns that a booked student will see the new time.
        response = self.client.get(
            reverse('course:timeslot_edit', args=[slot.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'booked this time slot')
        self.assertContains(response, 'will see the new time')
        new_start = self._future_local(days=8, hour=14)
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, new_start))
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        slot.refresh_from_db()
        self.assertEqual(booking.timeslot_id, slot.pk)
        self.assertEqual(booking.status, 'confirmed')
        self.assertEqual(timezone.localtime(slot.start_time), new_start)

    def test_edit_ended_slot_is_rejected(self):
        past_start = timezone.now() - timedelta(days=1)
        slot = self._slot(start=past_start)
        original_start, original_end = slot.start_time, slot.end_time
        self.client.force_login(self.teacher)
        manage_url = reverse('teacher_course_bookings')
        response = self.client.get(
            reverse('course:timeslot_edit', args=[slot.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, manage_url)
        response = self.client.post(
            reverse('course:timeslot_edit', args=[slot.pk]),
            self._edit_post(slot, self._future_local()))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, manage_url)
        msgs = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any('already ended and cannot be edited' in m for m in msgs),
            msgs)
        slot.refresh_from_db()
        self.assertEqual(slot.start_time, original_start)
        self.assertEqual(slot.end_time, original_end)

    # --- Manage Tutoring Classes page ---------------------------------------

    def test_manage_page_shows_slot_controls(self):
        slot = self._slot()
        self.client.force_login(self.teacher)
        response = self.client.get(reverse('teacher_course_bookings'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Time Slots')
        self.assertNotContains(response, 'Add Slots by Date Range')
        self.assertContains(response, 'Upcoming Time Slots')
        self.assertContains(response, 'Extend')
        self.assertContains(response, '>Edit</a>')
        self.assertContains(
            response, reverse('course:timeslot_edit', args=[slot.pk]))
