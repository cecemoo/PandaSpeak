"""Tests for Panda Teacher virtual meetings (Cece, 2026-12-04).

Covers manager scheduling + permissions, the notification fan-out,
opt-in/opt-out, room gating, teacher meeting identity settings, the
meeting timer/state logic, and the dashboard meetings strip.
"""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser, Notification
from subscription.models import Subscription

from . import meetings as meeting_helpers
from .models import (
    MeetingOptIn, StudyBuddyProfile, TeacherMeetingProfile,
    VirtualMeeting,
)


def _user(email, teacher=False, subscribed=True, staff=False):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat',
        last_name='Person')
    user.is_teacher = teacher
    user.is_staff = staff
    user.is_superuser = staff
    user.save()
    if subscribed and not teacher and not staff:
        Subscription.objects.create(
            user=user, subscription_plan='Base',
            subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _meeting(manager, starts_at=None, topic='Ordering food'):
    import uuid
    return VirtualMeeting.objects.create(
        topic=topic,
        starts_at=starts_at or (timezone.now() + timedelta(hours=3)),
        duration_minutes=15, timezone_name='America/Chicago',
        room_name='pandaspeak-{}'.format(uuid.uuid4().hex[:16]),
        created_by=manager)


class MeetingStateTests(TestCase):
    def setUp(self):
        self.manager = _user('mgr-state@example.com', staff=True,
                             subscribed=False)
        self.start = timezone.now() + timedelta(hours=2)
        self.meeting = _meeting(self.manager, starts_at=self.start)

    def test_states_follow_the_schedule(self):
        m = self.meeting
        self.assertEqual(m.state(self.start - timedelta(minutes=10)),
                         'upcoming')
        # The room opens JOIN_EARLY_MINUTES before the start.
        self.assertEqual(
            m.state(self.start - timedelta(
                minutes=VirtualMeeting.JOIN_EARLY_MINUTES)), 'open')
        self.assertEqual(m.state(self.start), 'open')
        self.assertEqual(m.state(self.start + timedelta(minutes=14)),
                         'open')
        self.assertEqual(m.state(m.ends_at), 'ended')
        self.assertTrue(m.has_ended(m.ends_at))
        self.assertFalse(m.is_open(self.start - timedelta(minutes=10)))

    def test_seconds_remaining_counts_down_to_the_end(self):
        m = self.meeting
        self.assertEqual(m.seconds_remaining(self.start), 15 * 60)
        self.assertEqual(
            m.seconds_remaining(self.start + timedelta(minutes=5)), 10 * 60)
        self.assertEqual(m.seconds_remaining(m.ends_at), 0)
        self.assertEqual(m.seconds_remaining(m.ends_at + timedelta(hours=1)), 0)


class ManagerSchedulingTests(TestCase):
    def setUp(self):
        self.manager = _user('mgr@example.com', staff=True, subscribed=False)
        self.student = _user('mgr-student@example.com')
        self.teacher = _user('mgr-teacher@example.com', teacher=True,
                             subscribed=False)
        self.url = reverse('manager_meetings')

    def _payload(self):
        start = timezone.now() + timedelta(days=2)
        return {
            'topic': 'At the restaurant',
            'date': start.strftime('%Y-%m-%d'),
            'time': '15:30',
            'timezone': 'America/Chicago',
        }

    def test_manager_schedules_and_everyone_is_notified(self):
        self.client.force_login(self.manager)
        response = self.client.post(self.url, self._payload())
        self.assertEqual(response.status_code, 302)
        meeting = VirtualMeeting.objects.get()
        self.assertEqual(meeting.topic, 'At the restaurant')
        self.assertEqual(meeting.duration_minutes, 15)
        self.assertTrue(meeting.room_name.startswith('pandaspeak-'))
        # Students AND teachers notified; the manager is not. (Scoped
        # to the meeting notification — the site also sends managers
        # unrelated subscription notifications.)
        meeting_notes = Notification.objects.filter(
            title='📅 New Panda Teacher Meeting')
        notified = set(meeting_notes.values_list('user_id', flat=True))
        self.assertIn(self.student.pk, notified)
        self.assertIn(self.teacher.pk, notified)
        self.assertNotIn(self.manager.pk, notified)
        note = meeting_notes.get(user=self.student)
        self.assertIn('At the restaurant', note.message)
        self.assertIn('America/Chicago', note.message)
        self.assertEqual(note.link, reverse('meetings_home'))

    def test_non_manager_cannot_open_scheduling(self):
        self.client.force_login(self.student)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
        response = self.client.post(self.url, self._payload())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(VirtualMeeting.objects.count(), 0)

    def test_past_meeting_is_rejected(self):
        self.client.force_login(self.manager)
        payload = self._payload()
        payload['date'] = (timezone.now() - timedelta(days=1)).strftime('%Y-%m-%d')
        self.client.post(self.url, payload)
        self.assertEqual(VirtualMeeting.objects.count(), 0)

    def test_manager_sees_opt_in_roster_and_can_cancel(self):
        meeting = _meeting(self.manager)
        MeetingOptIn.objects.create(meeting=meeting, user=self.student)
        self.client.force_login(self.manager)
        response = self.client.get(self.url)
        self.assertContains(response, 'Ordering food')
        self.assertContains(response, 'Pat Person')
        response = self.client.post(
            reverse('manager_cancel_meeting', args=[meeting.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(VirtualMeeting.objects.count(), 0)


class OptInAndRoomTests(TestCase):
    def setUp(self):
        self.manager = _user('room-mgr@example.com', staff=True,
                             subscribed=False)
        self.student = _user('room-student@example.com')
        self.other = _user('room-other@example.com')
        self.free = _user('room-free@example.com', subscribed=False)
        self.teacher = _user('room-teacher@example.com', teacher=True,
                             subscribed=False)
        self.meeting = _meeting(self.manager)
        self.home_url = reverse('meetings_home')
        self.room_url = reverse('meeting_room', args=[self.meeting.pk])

    def test_meetings_home_requires_eligibility(self):
        response = self.client.get(self.home_url)
        self.assertEqual(response.status_code, 302)  # anonymous -> login
        self.client.force_login(self.free)
        self.assertEqual(self.client.get(self.home_url).status_code, 404)
        self.client.force_login(self.student)
        response = self.client.get(self.home_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ordering food')
        self.assertContains(response, 'America/Chicago')
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.home_url).status_code, 200)

    def test_opt_in_and_out(self):
        self.client.force_login(self.student)
        url = reverse('meeting_opt_in', args=[self.meeting.pk])
        self.client.post(url)
        self.client.post(url)  # idempotent
        self.assertEqual(MeetingOptIn.objects.filter(
            meeting=self.meeting, user=self.student).count(), 1)
        self.client.post(reverse('meeting_opt_out', args=[self.meeting.pk]))
        self.assertEqual(MeetingOptIn.objects.count(), 0)

    def test_room_refuses_anonymous_and_non_opted_in(self):
        self.assertEqual(self.client.get(self.room_url).status_code, 302)
        self.client.force_login(self.other)  # subscriber, not opted in
        self.assertEqual(self.client.get(self.room_url).status_code, 404)

    def test_room_waiting_state_for_opted_in_student(self):
        MeetingOptIn.objects.create(meeting=self.meeting, user=self.student)
        self.client.force_login(self.student)
        response = self.client.get(self.room_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'getting ready')
        self.assertContains(response, 'Ordering food')

    def test_open_room_renders_jitsi_and_speak_button(self):
        live = _meeting(self.manager, starts_at=timezone.now())
        live.room_name = 'pandaspeak-liveroom'
        live.save()
        MeetingOptIn.objects.create(meeting=live, user=self.teacher)
        self.client.force_login(self.teacher)  # teachers need no subscription
        response = self.client.get(reverse('meeting_room', args=[live.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'meet.jit.si/external_api.js')
        self.assertContains(response, 'pandaspeak-liveroom')
        self.assertContains(response, 'mt-speak')
        self.assertContains(response, 'Teacher')

    def test_ended_room_shows_closing(self):
        ended = _meeting(self.manager,
                         starts_at=timezone.now() - timedelta(hours=1))
        MeetingOptIn.objects.create(meeting=ended, user=self.student)
        self.client.force_login(self.student)
        response = self.client.get(reverse('meeting_room', args=[ended.pk]))
        self.assertContains(response, 'This meeting has ended')


class IdentityTests(TestCase):
    def setUp(self):
        self.manager = _user('id-mgr@example.com', staff=True,
                             subscribed=False)
        self.student = _user('id-student@example.com')
        self.teacher = _user('id-teacher@example.com', teacher=True,
                             subscribed=False)

    def test_student_identity_respects_nickname_only(self):
        StudyBuddyProfile.objects.create(
            student=self.student, nickname='PandaPal', nickname_only=True,
            image_type='animal', image_key='fox')
        identity = meeting_helpers.participant_identity(self.student)
        self.assertEqual(identity['name'], 'PandaPal')
        self.assertEqual(identity['role'], 'Student')
        self.assertEqual(identity['image']['emoji'], '🦊')

    def test_teacher_identity_settings_save_nickname_and_picture(self):
        url = reverse('teacher_identity_settings')
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {
            'nickname': 'Laoshi Lin', 'image_choice': 'avatar:wizard'})
        self.assertEqual(response.status_code, 302)
        profile = TeacherMeetingProfile.objects.get(teacher=self.teacher)
        self.assertEqual(profile.nickname, 'Laoshi Lin')
        self.assertEqual(profile.image_type, 'avatar')
        self.assertEqual(profile.image_key, 'wizard')
        identity = meeting_helpers.participant_identity(self.teacher)
        self.assertEqual(identity['name'], 'Laoshi Lin')
        self.assertEqual(identity['role'], 'Teacher')

    def test_identity_settings_are_teachers_only(self):
        self.client.force_login(self.student)
        self.assertEqual(
            self.client.get(reverse('teacher_identity_settings')).status_code,
            404)


class DashboardStripTests(TestCase):
    def setUp(self):
        self.manager = _user('strip-mgr@example.com', staff=True,
                             subscribed=False)
        self.student = _user('strip-student@example.com')

    def test_strip_appears_with_a_meeting_and_hides_without(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'Virtual Meetings with Panda Teacher')
        _meeting(self.manager)
        response = self.client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Virtual Meetings with Panda Teacher')
        self.assertContains(response, 'Ordering food')
