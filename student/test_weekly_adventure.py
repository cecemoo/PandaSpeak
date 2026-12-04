"""Tests for the Weekly Adventure missions added in Dec 2026.

Covers the four new missions (Panda Teacher, Treasure Hunt, Famous
Spots & Food, Study Buddy), the two new completion endpoints that feed
them, the mission counter totals per level, and the balanced
top-section dashboard markup (missions card + collection panel in the
left column, the four info cards on the right).
"""
import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser
from subscription.models import Subscription

from .models import (
    AITeacherClass, AITeacherCompletion, BuddyInvitation, BuddyPair,
    FamousSpotQuizCompletion, StudyBuddyProfile, WeeklyStudentPoints,
    WeeklyTeamPoints,
)
from .study_buddy import current_iso_week


def _user(email, level='level1', subscribed=True):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Sam',
        last_name='Student')
    user.learning_level = level
    user.save()
    if subscribed:
        Subscription.objects.create(
            user=user, subscription_plan='Base',
            subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _dashboard(testcase, user):
    testcase.client.force_login(user)
    response = testcase.client.get(reverse('student_dashboard'))
    testcase.assertEqual(response.status_code, 200)
    return response.content.decode()


class DashboardMissionListTests(TestCase):
    def test_level1_sees_nine_missions_including_new_features(self):
        user = _user('l1@example.com', level='level1')
        html = _dashboard(self, user)
        for label in ('Watch a Panda Teacher class', 'Play Treasure Hunt',
                      'Explore a Famous Spot', 'Find a Study Buddy'):
            self.assertIn(label, html)
        self.assertIn('0 / 9', html)
        # Culture/history missions stay level-gated.
        self.assertNotIn('Explore Chinese culture', html)

    def test_level2_sees_eleven_missions(self):
        user = _user('l2@example.com', level='level2')
        html = _dashboard(self, user)
        self.assertIn('0 / 11', html)
        self.assertIn('Explore Chinese culture', html)
        self.assertIn('Watch a Panda Teacher class', html)

    def test_top_section_markup_is_balanced_left_and_right(self):
        user = _user('layout@example.com')
        html = _dashboard(self, user)
        # Left column wraps the missions card and the collection panel;
        # it must open before the right-hand card grid, and Weekly
        # Adventure still comes first. (Match the body markup, not the
        # CSS rules that share the class names.)
        self.assertIn('<div class="top-dashboard-left">', html)
        self.assertIn('<div class="weekly-collection"', html)
        self.assertLess(html.index('<div class="top-dashboard-left">'),
                        html.index('<div class="top-dashboard-right">'))
        self.assertLess(html.index('My Weekly Adventure'),
                        html.index('Learning Progress'))
        self.assertLess(html.index('My Weekly Adventure'),
                        html.index('<div class="top-dashboard-right">'))


class PandaTeacherMissionTests(TestCase):
    def setUp(self):
        self.user = _user('teacher-mission@example.com')
        self.record = AITeacherClass.objects.create(
            cache_key='weekly-adventure-test-class', class_date=timezone.localdate(),
            level='level1', content_type='words', topic_label='Greetings',
            status='ready', snapshot={})
        self.url = reverse('ai_teacher_complete', args=[self.record.pk])

    def test_completion_endpoint_records_once_and_counts(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['recorded'])
        self.assertEqual(
            AITeacherCompletion.objects.filter(
                student=self.user, class_record=self.record).count(), 1)
        # Idempotent: a second ping (video end + quiz finish) is a no-op.
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['recorded'])
        self.assertEqual(AITeacherCompletion.objects.count(), 1)
        self.assertIn('1 / 9', _dashboard(self, self.user))

    def test_completion_endpoint_requires_login(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
        self.assertEqual(AITeacherCompletion.objects.count(), 0)

    def test_completion_endpoint_requires_subscription(self):
        free_user = _user('free@example.com', subscribed=False)
        self.client.force_login(free_user)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response.url)
        self.assertEqual(AITeacherCompletion.objects.count(), 0)

    def test_completion_endpoint_rejects_get_and_unready_class(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.record.status = 'generating'
        self.record.save()
        self.assertEqual(self.client.post(self.url).status_code, 404)


class FamousSpotMissionTests(TestCase):
    def setUp(self):
        self.user = _user('spots-mission@example.com')
        self.url = reverse('famous_places_complete')

    def _post(self, payload):
        return self.client.post(
            self.url, data=json.dumps(payload),
            content_type='application/json')

    def test_completion_records_once_and_counts(self):
        self.client.force_login(self.user)
        response = self._post({'slug': 'beijing'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['recorded'])
        response = self._post({'slug': 'beijing'})
        self.assertFalse(response.json()['recorded'])
        self.assertEqual(
            FamousSpotQuizCompletion.objects.filter(student=self.user).count(), 1)
        self.assertIn('1 / 9', _dashboard(self, self.user))

    def test_unknown_spot_and_bad_json_rejected(self):
        self.client.force_login(self.user)
        self.assertEqual(self._post({'slug': 'not-a-spot'}).status_code, 404)
        response = self.client.post(
            self.url, data='{oops', content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FamousSpotQuizCompletion.objects.count(), 0)

    def test_completion_requires_login_and_subscription(self):
        self.assertEqual(self._post({'slug': 'beijing'}).status_code, 302)
        free_user = _user('spots-free@example.com', subscribed=False)
        self.client.force_login(free_user)
        response = self._post({'slug': 'beijing'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response.url)


class TreasureHuntMissionTests(TestCase):
    def test_solo_points_this_week_complete_the_mission(self):
        user = _user('hunt-solo@example.com')
        year, week = current_iso_week()
        WeeklyStudentPoints.objects.create(
            student=user, iso_year=year, iso_week=week, points=120)
        self.assertIn('1 / 9', _dashboard(self, user))

    def test_points_from_an_earlier_week_do_not_count(self):
        user = _user('hunt-old@example.com')
        last_week = timezone.localdate() - timedelta(days=7)
        iso = last_week.isocalendar()
        WeeklyStudentPoints.objects.create(
            student=user, iso_year=iso[0], iso_week=iso[1], points=120)
        self.assertIn('0 / 9', _dashboard(self, user))

    def test_team_points_this_week_complete_the_mission(self):
        user = _user('hunt-team-a@example.com')
        buddy = _user('hunt-team-b@example.com')
        pair = BuddyPair.objects.create(
            user_a=user, user_b=buddy, level='level1')
        year, week = current_iso_week()
        WeeklyTeamPoints.objects.create(
            pair=pair, iso_year=year, iso_week=week, points=80)
        # Two missions complete: Treasure Hunt (team points) and Study
        # Buddy (the pair itself was created this week).
        self.assertIn('2 / 9', _dashboard(self, user))


class StudyBuddyMissionTests(TestCase):
    def test_fresh_opt_in_completes_the_mission(self):
        user = _user('buddy-optin@example.com')
        StudyBuddyProfile.objects.create(student=user, opted_in=True)
        self.assertIn('1 / 9', _dashboard(self, user))

    def test_stale_opt_in_does_not_count(self):
        user = _user('buddy-stale@example.com')
        profile = StudyBuddyProfile.objects.create(student=user, opted_in=True)
        StudyBuddyProfile.objects.filter(pk=profile.pk).update(
            updated_at=timezone.now() - timedelta(days=10))
        self.assertIn('0 / 9', _dashboard(self, user))

    def test_sent_invitation_completes_the_mission(self):
        user = _user('buddy-inviter@example.com')
        other = _user('buddy-invitee@example.com')
        BuddyInvitation.objects.create(sender=user, receiver=other)
        self.assertIn('1 / 9', _dashboard(self, user))
