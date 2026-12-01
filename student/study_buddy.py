"""Shared Study Buddy helpers: pairing lookups, opt-in and block checks,
and the weekly Treasure Hunt point aggregates.

Kept view-free (models only) so both the Study Buddy views and the
Treasure Hunt views can use them without import cycles.
"""
from django.db.models import F, Q
from django.utils import timezone

from .models import (
    BuddyBlock, BuddyPair, StudyBuddyProfile, WeeklyStudentPoints,
    WeeklyTeamPoints,
)

WEEKLY_GOAL_POINTS = 1000


def display_name(user):
    """How the site refers to a student: full name, else their email."""
    name = (user.get_full_name() or '').strip()
    return name or user.email


def is_opted_in(user):
    profile = getattr(user, 'study_buddy_profile', None)
    return bool(profile and profile.opted_in)


def get_or_create_profile(user):
    profile, _created = StudyBuddyProfile.objects.get_or_create(student=user)
    return profile


def current_pair(user):
    """The user's active primary-buddy pair, or None."""
    return BuddyPair.objects.filter(Q(user_a=user) | Q(user_b=user)).first()


def pair_between(a, b):
    return BuddyPair.objects.filter(
        Q(user_a=a, user_b=b) | Q(user_a=b, user_b=a)).first()


def make_pair(a, b, level):
    """Create the canonical pair row (smaller user id first)."""
    user_a, user_b = (a, b) if a.pk < b.pk else (b, a)
    return BuddyPair.objects.create(user_a=user_a, user_b=user_b, level=level)


def blocked_between(a, b):
    """True when either student has blocked the other."""
    return BuddyBlock.objects.filter(
        Q(blocker=a, blocked=b) | Q(blocker=b, blocked=a)).exists()


def current_iso_week():
    iso = timezone.localdate().isocalendar()
    return iso[0], iso[1]


def add_student_points(user, points):
    if points <= 0:
        return
    year, week = current_iso_week()
    row, _created = WeeklyStudentPoints.objects.get_or_create(
        student=user, iso_year=year, iso_week=week)
    WeeklyStudentPoints.objects.filter(pk=row.pk).update(
        points=F('points') + points)


def add_team_points(pair, points):
    if points <= 0 or pair is None:
        return
    year, week = current_iso_week()
    row, _created = WeeklyTeamPoints.objects.get_or_create(
        pair=pair, iso_year=year, iso_week=week)
    WeeklyTeamPoints.objects.filter(pk=row.pk).update(
        points=F('points') + points)


def student_points_this_week(user):
    year, week = current_iso_week()
    row = WeeklyStudentPoints.objects.filter(
        student=user, iso_year=year, iso_week=week).first()
    return row.points if row else 0


def team_points_this_week(pair):
    if pair is None:
        return 0
    year, week = current_iso_week()
    row = WeeklyTeamPoints.objects.filter(
        pair=pair, iso_year=year, iso_week=week).first()
    return row.points if row else 0


def weekly_team_rankings(limit=10):
    """Top buddy pairs by team-hunt points earned this ISO week."""
    year, week = current_iso_week()
    return (WeeklyTeamPoints.objects
            .filter(iso_year=year, iso_week=week, points__gt=0)
            .select_related('pair__user_a', 'pair__user_b')
            .order_by('-points', 'pair__created_at')[:limit])
