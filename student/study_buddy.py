"""Shared Study Buddy helpers: pairing lookups, opt-in and block checks,
and the weekly Treasure Hunt point aggregates.

Kept view-free (models only) so both the Study Buddy views and the
Treasure Hunt views can use them without import cycles.
"""
from django.contrib.auth import get_user_model
from django.db.models import F, Q, Sum
from django.utils import timezone

from .models import (
    BuddyBlock, BuddyHighFive, BuddyPair, PairRankState, StudyBuddyProfile,
    WeeklyStudentPoints, WeeklyTeamPoints,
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


def identity_picker_choices(profile):
    """Preset picture options for the identity forms: every avatar
    and animal choice, flagged when it is the profile's current
    selection. Shared by the Study Buddy identity form and the
    post-subscription identity setup."""
    def build(choices, type_name):
        return [{'key': key, 'emoji': emoji, 'gradient': gradient,
                 'selected': profile is not None
                 and profile.image_type == type_name
                 and profile.image_key == key}
                for key, (emoji, gradient) in choices.items()]
    return {'avatar_choices': build(AVATAR_CHOICES, 'avatar'),
            'animal_choices': build(ANIMAL_CHOICES, 'animal')}


def identity_is_set(profile):
    """True when the student has set up their shared identity: a
    nickname AND a picture (an upload, or a preset other than the
    untouched default panda). This one identity is what meeting
    rooms, the progress leaderboard and buddy chat all display."""
    if profile is None:
        return False
    if not (profile.nickname or '').strip():
        return False
    if profile.image_upload:
        return True
    return (profile.image_type != DEFAULT_IMAGE_TYPE
            or profile.image_key != DEFAULT_IMAGE_KEY)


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


def total_student_points(user):
    """All-time Treasure Hunt points a student earned in solo hunts."""
    return (WeeklyStudentPoints.objects.filter(student=user)
            .aggregate(total=Sum('points'))['total'] or 0)


def total_team_points(pair):
    """All-time Treasure Hunt points a pair earned in team hunts."""
    if pair is None:
        return 0
    return (WeeklyTeamPoints.objects.filter(pair=pair)
            .aggregate(total=Sum('points'))['total'] or 0)


def total_progress_leaderboard(viewer=None):
    """Every student's all-time total progress, ranked highest first.

    A buddy pair is ONE entry: its total is the pair's team-hunt
    points plus both members' solo-hunt points — the same combined
    figure the buddy page's weekly goal uses. Points are never double
    counted: each hunt award lands in exactly one of the two point
    tables (team hunts in WeeklyTeamPoints, solo hunts in
    WeeklyStudentPoints). An unpaired student is one entry with their
    own solo total. Every current pair is listed; an unpaired student
    is listed once they have earned any points.

    Each entry is a dict: rank, names ("A & B" for a pair, viewer-
    relative via name_for), members (name/image dicts), points, pair
    (BuddyPair or None) and user_ids.
    """
    student_totals = {
        row['student_id']: row['total']
        for row in WeeklyStudentPoints.objects.values('student_id')
        .annotate(total=Sum('points'))
    }
    team_totals = {
        row['pair_id']: row['total']
        for row in WeeklyTeamPoints.objects.values('pair_id')
        .annotate(total=Sum('points'))
    }

    entries = []
    paired_ids = set()
    pairs = (BuddyPair.objects
             .select_related('user_a', 'user_b',
                             'user_a__study_buddy_profile',
                             'user_b__study_buddy_profile')
             .order_by('created_at'))
    for pair in pairs:
        paired_ids.update((pair.user_a_id, pair.user_b_id))
        points = (team_totals.get(pair.pk, 0)
                  + student_totals.get(pair.user_a_id, 0)
                  + student_totals.get(pair.user_b_id, 0))
        entries.append({'pair': pair,
                        'users': [pair.user_a, pair.user_b],
                        'points': points})

    solo_ids = [sid for sid in student_totals if sid not in paired_ids]
    if solo_ids:
        students = (get_user_model().objects.filter(pk__in=solo_ids)
                    .select_related('study_buddy_profile'))
        for student in students:
            entries.append({'pair': None, 'users': [student],
                            'points': student_totals[student.pk]})

    for entry in entries:
        users = entry['users']
        entry['names'] = ' & '.join(name_for(viewer, u) for u in users)
        entry['members'] = [{'name': name_for(viewer, u),
                             'image': identity_image_for(u)} for u in users]
        entry['user_ids'] = [u.pk for u in users]
    entries.sort(key=lambda e: (-e['points'], e['names'].lower()))
    for rank, entry in enumerate(entries, start=1):
        entry['rank'] = rank
    _refresh_pair_rank_states(entries)
    return entries


def _refresh_pair_rank_states(entries):
    """Sync each pair's PairRankState with its current rank.

    A pair whose rank improved since the last computation has moved
    up: record the event and make a high-five available to both
    members. The first sight of a pair only sets its baseline.
    """
    pair_entries = [e for e in entries if e['pair'] is not None]
    if not pair_entries:
        return
    states = {state.pair_id: state for state in PairRankState.objects.filter(
        pair_id__in=[e['pair'].pk for e in pair_entries])}
    for entry in pair_entries:
        pair, rank = entry['pair'], entry['rank']
        state = states.get(pair.pk)
        if state is None:
            PairRankState.objects.create(pair=pair, last_rank=rank)
            continue
        updates = []
        if state.last_rank is not None and rank < state.last_rank:
            state.high_five_available_a = True
            state.high_five_available_b = True
            state.last_event_rank = rank
            updates += ['high_five_available_a', 'high_five_available_b',
                        'last_event_rank']
        if state.last_rank != rank:
            state.last_rank = rank
            updates.append('last_rank')
        if updates:
            state.save(update_fields=updates)


def leaderboard_rank_of_pair(pair):
    """A pair's 1-based rank on the total-progress leaderboard."""
    if pair is None:
        return None
    for entry in total_progress_leaderboard():
        if entry['pair'] is not None and entry['pair'].pk == pair.pk:
            return entry['rank']
    return None


def high_five_status(user):
    """High-five state for ``user``'s dashboard, or None when the
    user has no study buddy. ``can_send`` is True while the user
    still has an unused high-five from their pair's latest move-up
    event on the total-progress leaderboard."""
    pair = current_pair(user)
    if pair is None:
        return None
    buddy = pair.other(user)
    # Computing the leaderboard also refreshes the pair rank states.
    entries = total_progress_leaderboard()
    rank = next((e['rank'] for e in entries
                 if e['pair'] is not None and e['pair'].pk == pair.pk), None)
    state = PairRankState.objects.filter(pair=pair).first()
    received_today = BuddyHighFive.objects.filter(
        pair=pair, receiver=user, date=timezone.localdate()).count()
    return {
        'pair': pair,
        'buddy': buddy,
        'buddy_name': public_name(buddy),
        'rank': rank,
        'last_event_rank': state.last_event_rank if state else None,
        'received_today': received_today,
        'can_send': bool(state and state.available_for(user)),
    }
