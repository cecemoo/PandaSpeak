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

# Built-in Study Buddy identity images, rendered as large emoji
# medallions on soft gradient circles (no image files needed). Keys are
# stored on StudyBuddyProfile.image_key; the (emoji, gradient) pairs
# live here so the artwork can be swapped for real illustrations later.
AVATAR_CHOICES = {
    'smile': ('😀', 'linear-gradient(135deg,#fde68a,#fca5a5)'),
    'cool': ('😎', 'linear-gradient(135deg,#a5f3fc,#93c5fd)'),
    'nerd': ('🤓', 'linear-gradient(135deg,#fef9c3,#bef264)'),
    'grad-student': ('🧑‍🎓', 'linear-gradient(135deg,#ddd6fe,#f0abfc)'),
    'grad-woman': ('👩‍🎓', 'linear-gradient(135deg,#fbcfe8,#fda4af)'),
    'ninja': ('🥷', 'linear-gradient(135deg,#d6d3d1,#a8a29e)'),
    'hero': ('🦸', 'linear-gradient(135deg,#fecaca,#93c5fd)'),
    'wizard': ('🧙', 'linear-gradient(135deg,#c7d2fe,#a5b4fc)'),
}
ANIMAL_CHOICES = {
    'panda': ('🐼', 'linear-gradient(135deg,#dcfce7,#bbf7d0)'),
    'bunny': ('🐰', 'linear-gradient(135deg,#fce7f3,#fbcfe8)'),
    'fox': ('🦊', 'linear-gradient(135deg,#ffedd5,#fdba74)'),
    'cat': ('🐱', 'linear-gradient(135deg,#fef9c3,#fde68a)'),
    'tiger': ('🐯', 'linear-gradient(135deg,#fef3c7,#fcd34d)'),
    'owl': ('🦉', 'linear-gradient(135deg,#e7e5e4,#d6d3d1)'),
    'dog': ('🐶', 'linear-gradient(135deg,#ffedd5,#fed7aa)'),
    'pig': ('🐷', 'linear-gradient(135deg,#fce7f3,#f9a8d4)'),
}
DEFAULT_IMAGE_TYPE = 'animal'
DEFAULT_IMAGE_KEY = 'panda'


def identity_image(profile):
    """Render info for a Study Buddy profile's identity image:
    {'kind': 'upload', 'url': ...} for an uploaded picture, otherwise
    {'kind': 'medallion', 'emoji': ..., 'gradient': ...}. A profile
    that chose nothing gets the default panda medallion."""
    if profile is not None and profile.image_type == 'upload' and profile.image_upload:
        try:
            return {'kind': 'upload', 'url': profile.image_upload.url}
        except ValueError:
            pass
    choices = AVATAR_CHOICES if (profile is not None
                                 and profile.image_type == 'avatar') else ANIMAL_CHOICES
    key = profile.image_key if profile is not None else DEFAULT_IMAGE_KEY
    emoji, gradient = choices.get(key) or ANIMAL_CHOICES[DEFAULT_IMAGE_KEY]
    return {'kind': 'medallion', 'emoji': emoji, 'gradient': gradient}


def identity_image_for(user):
    """identity_image() for a user (looks up their profile)."""
    if user is None:
        return identity_image(None)
    return identity_image(getattr(user, 'study_buddy_profile', None))


def display_name(user):
    """How the site refers to a student: full name, else their email."""
    name = (user.get_full_name() or '').strip()
    return name or user.email


def public_name(user):
    """The name OTHER students see for ``user`` in Study Buddy: their
    nickname when they chose nickname-only display and set one,
    otherwise their normal display name."""
    profile = getattr(user, 'study_buddy_profile', None)
    if profile is None:
        return display_name(user)
    return profile.public_name(display_name(user))


def name_for(viewer, user):
    """The name ``viewer`` sees for ``user``: students always see their
    own real display name; everyone else sees the public name."""
    if viewer is not None and user is not None and viewer.pk == user.pk:
        return display_name(user)
    return public_name(user)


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
