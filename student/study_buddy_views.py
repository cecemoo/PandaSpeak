"""Study Buddy — opt-in buddy matching for PandaSpeak students.

A student opts in to be discoverable, invites another opted-in student
at the same learning level, and on acceptance the two become each
other's one primary study buddy. Buddies get a shared dashboard (solo
Treasure Hunt progress side by side, a shared weekly points goal),
plain-text practice messages, a Team Treasure Hunt (see
treasure_hunt_views, mode='team'), weekly team rankings, and block /
report safety tools.
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from subscription.decorators import subscription_required

from .models import (
    BuddyBlock, BuddyInvitation, BuddyMessage, BuddyPair, BuddyReport,
    StudyBuddyProfile, TreasureHuntProgress,
)
from .study_buddy import (
    WEEKLY_GOAL_POINTS, blocked_between, current_pair, display_name,
    get_or_create_profile, is_opted_in, make_pair, pair_between,
    student_points_this_week,
    team_points_this_week, weekly_team_rankings,
)
from .treasure_hunt_views import LEVELS

User = get_user_model()
MAX_MESSAGE_CHARS = 1000


def _solo_progress(user, level):
    return TreasureHuntProgress.objects.filter(
        student=user, level=level, mode='solo').first()


def _pending_between(a, b):
    return BuddyInvitation.objects.filter(status='pending').filter(
        Q(sender=a, receiver=b) | Q(sender=b, receiver=a)).first()


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

@login_required
@subscription_required
def study_buddy_home(request):
    user = request.user
    profile = get_or_create_profile(user)
    pair = current_pair(user)
    buddy = pair.other(user) if pair else None

    received = (BuddyInvitation.objects.filter(receiver=user, status='pending')
                .select_related('sender').order_by('-created_at'))
    sent = (BuddyInvitation.objects.filter(sender=user, status='pending')
            .select_related('receiver').order_by('-created_at'))

    # Discoverable buddies: opted-in students only, never yourself,
    # never anyone with a block between you, never your current buddy.
    discover = []
    if profile.opted_in:
        blocked_ids = set(BuddyBlock.objects.filter(blocker=user)
                          .values_list('blocked_id', flat=True))
        blocked_ids |= set(BuddyBlock.objects.filter(blocked=user)
                           .values_list('blocker_id', flat=True))
        candidates = (StudyBuddyProfile.objects.filter(opted_in=True)
                      .exclude(student=user)
                      .select_related('student').order_by('student__first_name'))
        for cand in candidates:
            student = cand.student
            if student.pk in blocked_ids or (buddy and student.pk == buddy.pk):
                continue
            same_level = student.learning_level == user.learning_level
            pending = _pending_between(user, student)
            discover.append({
                'user': student,
                'name': display_name(student),
                'level': student.learning_level,
                'level_label': LEVELS.get(student.learning_level, student.learning_level),
                'same_level': same_level,
                'has_buddy': current_pair(student) is not None,
                'pending': pending,
                'pending_incoming': bool(pending and pending.receiver == user),
            })

    progress_rows = []
    weekly = None
    thread = []
    if pair:
        for level_key, level_label in LEVELS.items():
            mine = _solo_progress(user, level_key)
            theirs = _solo_progress(buddy, level_key)
            progress_rows.append({
                'label': level_label,
                'mine_stops': len(mine.completed_stops or []) if mine else 0,
                'mine_score': mine.total_score if mine else 0,
                'buddy_stops': len(theirs.completed_stops or []) if theirs else 0,
                'buddy_score': theirs.total_score if theirs else 0,
            })
        my_points = student_points_this_week(user)
        buddy_points = student_points_this_week(buddy)
        team_points = team_points_this_week(pair)
        combined = my_points + buddy_points + team_points
        weekly = {
            'mine': my_points, 'buddy': buddy_points, 'team': team_points,
            'combined': combined, 'goal': WEEKLY_GOAL_POINTS,
            'pct': min(100, round(combined * 100 / WEEKLY_GOAL_POINTS)),
            'reached': combined >= WEEKLY_GOAL_POINTS,
        }
        thread = list(pair.messages.select_related('sender')
                      .order_by('-created_at')[:50])[::-1]

    rankings = [{
        'names': f'{display_name(row.pair.user_a)} & {display_name(row.pair.user_b)}',
        'points': row.points,
        'is_mine': bool(pair and row.pair_id == pair.pk),
    } for row in weekly_team_rankings()]

    return render(request, 'student/study_buddy.html', {
        'profile': profile,
        'pair': pair,
        'buddy': buddy,
        'buddy_name': display_name(buddy) if buddy else '',
        'my_level_label': LEVELS.get(user.learning_level, user.learning_level),
        'received_invitations': received,
        'sent_invitations': sent,
        'discover': discover,
        'progress_rows': progress_rows,
        'weekly': weekly,
        'thread': thread,
        'max_message_chars': MAX_MESSAGE_CHARS,
        'rankings': rankings,
    })


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

@login_required
@subscription_required
@require_POST
def study_buddy_opt_in(request):
    profile = get_or_create_profile(request.user)
    profile.opted_in = request.POST.get('opted_in') == '1'
    profile.save(update_fields=['opted_in', 'updated_at'])
    if profile.opted_in:
        messages.success(request, 'You are now discoverable as a Study Buddy. '
                                  'Classmates at your level can invite you!')
    else:
        messages.info(request, 'You are no longer discoverable as a Study Buddy.')
    return redirect('study_buddy')


def _invite_error(request, text):
    messages.error(request, text)
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_invite(request, user_id):
    user = request.user
    target = get_object_or_404(User, pk=user_id)
    if target == user:
        return _invite_error(request, 'You cannot invite yourself.')
    if not is_opted_in(user):
        return _invite_error(request, 'Opt in to Study Buddy first, then send an invitation.')
    if not is_opted_in(target):
        return _invite_error(request, 'That student is not taking part in Study Buddy.')
    if blocked_between(user, target):
        return _invite_error(request, 'Invitations are not available between you and that student.')
    if current_pair(user):
        return _invite_error(request, 'You already have a study buddy. End that buddy '
                                      'relationship first if you would like a different one.')
    if current_pair(target):
        return _invite_error(request, f'{display_name(target)} already has a study buddy.')
    if target.learning_level != user.learning_level:
        return _invite_error(request, 'Study buddies must be at the same level. '
                                      f'{display_name(target)} is at '
                                      f'{LEVELS.get(target.learning_level, target.learning_level)}.')
    pending = _pending_between(user, target)
    if pending:
        if pending.receiver == user:
            return _invite_error(request, f'{display_name(target)} already invited you — '
                                          'accept their invitation instead!')
        return _invite_error(request, f'Your invitation to {display_name(target)} is still pending.')
    BuddyInvitation.objects.create(sender=user, receiver=target)
    messages.success(request, f'Invitation sent to {display_name(target)}!')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_invite_respond(request, invite_id):
    invitation = get_object_or_404(
        BuddyInvitation, pk=invite_id, receiver=request.user, status='pending')
    action = request.POST.get('action')
    if action == 'decline':
        invitation.status = 'declined'
        invitation.responded_at = timezone.now()
        invitation.save(update_fields=['status', 'responded_at'])
        messages.info(request, f'You declined the invitation from {display_name(invitation.sender)}.')
        return redirect('study_buddy')
    if action != 'accept':
        return _invite_error(request, 'Unknown action.')
    sender, receiver = invitation.sender, request.user
    if blocked_between(sender, receiver):
        return _invite_error(request, 'Invitations are not available between you and that student.')
    if current_pair(receiver):
        return _invite_error(request, 'You already have a study buddy. End that buddy '
                                      'relationship first if you would like a different one.')
    if current_pair(sender):
        return _invite_error(request, f'{display_name(sender)} already has a study buddy.')
    if sender.learning_level != receiver.learning_level:
        return _invite_error(request, 'Study buddies must be at the same level.')
    pair = make_pair(sender, receiver, receiver.learning_level)
    invitation.status = 'accepted'
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=['status', 'responded_at'])
    # A new pair cancels every other pending invitation touching either
    # student — neither of them can take a second buddy now.
    BuddyInvitation.objects.filter(status='pending').filter(
        Q(sender__in=[sender, receiver]) | Q(receiver__in=[sender, receiver])
    ).update(status='cancelled', responded_at=timezone.now())
    messages.success(request, f'You and {display_name(sender)} are study buddies now! '
                              'Say hello below and try a Team Treasure Hunt together.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_invite_cancel(request, invite_id):
    invitation = get_object_or_404(
        BuddyInvitation, pk=invite_id, sender=request.user, status='pending')
    invitation.status = 'cancelled'
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=['status', 'responded_at'])
    messages.info(request, f'Invitation to {display_name(invitation.receiver)} cancelled.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_end(request):
    pair = current_pair(request.user)
    if pair:
        buddy_name = display_name(pair.other(request.user))
        pair.delete()
        messages.info(request, f'Your study buddy pairing with {buddy_name} has ended. '
                               'You can invite a new buddy any time.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_message(request):
    pair = current_pair(request.user)
    if not pair:
        return _invite_error(request, 'You need a study buddy before you can send messages.')
    body = (request.POST.get('body') or '').strip()
    if not body:
        return _invite_error(request, 'Write a message first.')
    if len(body) > MAX_MESSAGE_CHARS:
        return _invite_error(request, f'Please keep messages under {MAX_MESSAGE_CHARS} characters.')
    BuddyMessage.objects.create(pair=pair, sender=request.user, body=body)
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_block(request, user_id):
    user = request.user
    target = get_object_or_404(User, pk=user_id)
    if target == user:
        return _invite_error(request, 'You cannot block yourself.')
    BuddyBlock.objects.get_or_create(blocker=user, blocked=target)
    pair = pair_between(user, target)
    if pair:
        pair.delete()
    BuddyInvitation.objects.filter(status='pending').filter(
        Q(sender=user, receiver=target) | Q(sender=target, receiver=user)
    ).update(status='cancelled', responded_at=timezone.now())
    messages.info(request, f'You have blocked {display_name(target)}. '
                           'They can no longer invite you or be your study buddy.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_report(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    if target == request.user:
        return _invite_error(request, 'You cannot report yourself.')
    reason = (request.POST.get('reason') or '').strip()[:300]
    BuddyReport.objects.create(reporter=request.user, reported=target, reason=reason)
    messages.success(request, 'Thank you — your report has been sent to the PandaSpeak team.')
    return redirect('study_buddy')
