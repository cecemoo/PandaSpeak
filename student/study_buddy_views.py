"""Study Buddy — opt-in buddy matching for PandaSpeak students.

A student opts in to be discoverable, invites another opted-in student
at the same learning level, and on acceptance the two become each
other's one primary study buddy. Buddies get a shared dashboard (solo
Treasure Hunt progress side by side, a shared weekly points goal),
plain-text practice messages, a Team Treasure Hunt (see
treasure_hunt_views, mode='team'), weekly team rankings, and block /
report safety tools.
"""
import io

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from subscription.decorators import subscription_required

from .models import (
    BuddyBlock, BuddyHighFive, BuddyInvitation, BuddyMessage, BuddyPair,
    BuddyReport, StudyBuddyProfile, TreasureHuntProgress,
)
from .study_buddy import (
    ANIMAL_CHOICES, AVATAR_CHOICES, WEEKLY_GOAL_POINTS, blocked_between,
    current_pair, display_name, get_or_create_profile, high_five_status,
    identity_image, identity_image_for, is_opted_in, make_pair, name_for,
    pair_between, public_name, student_points_this_week,
    team_points_this_week, weekly_team_rankings,
)
from .treasure_hunt_views import LEVELS

User = get_user_model()
MAX_MESSAGE_CHARS = 1000
MAX_IDENTITY_IMAGE_BYTES = 5 * 1024 * 1024
IDENTITY_IMAGE_SIZE = 256


def _process_identity_upload(uploaded):
    """Validate an uploaded identity picture and return it as a square
    JPEG ContentFile (center-cropped, max 256x256), or (None, error)."""
    if uploaded.size > MAX_IDENTITY_IMAGE_BYTES:
        return None, 'Please choose a picture under 5 MB.'
    try:
        from PIL import Image
        probe = Image.open(uploaded)
        probe.verify()
        uploaded.seek(0)
        image = Image.open(uploaded).convert('RGB')
    except Exception:
        return None, ('That file does not look like a picture — please '
                      'choose a JPG or PNG image.')
    width, height = image.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    image = image.crop((left, top, left + side, top + side))
    if side > IDENTITY_IMAGE_SIZE:
        image = image.resize((IDENTITY_IMAGE_SIZE, IDENTITY_IMAGE_SIZE),
                             Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, 'JPEG', quality=88)
    return ContentFile(buffer.getvalue(), name='identity.jpg'), None


def _picker_choices(choices, profile, type_name):
    return [{'key': key, 'emoji': emoji, 'gradient': gradient,
             'selected': profile.image_type == type_name
             and profile.image_key == key}
            for key, (emoji, gradient) in choices.items()]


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

    received = list(BuddyInvitation.objects.filter(receiver=user, status='pending')
                    .select_related('sender').order_by('-created_at'))
    for inv in received:
        inv.other_name = public_name(inv.sender)
        inv.other_image = identity_image_for(inv.sender)
    sent = list(BuddyInvitation.objects.filter(sender=user, status='pending')
                .select_related('receiver').order_by('-created_at'))
    for inv in sent:
        inv.other_name = public_name(inv.receiver)
        inv.other_image = identity_image_for(inv.receiver)

    # Discoverable buddies: opted-in students only, never yourself,
    # never anyone with a block between you, never your current buddy.
    # Pairing indicators (Cece, 2026-12-31): same learning level first,
    # then age — classmates closest to the viewer's age come first, and
    # anyone within five years is flagged "similar age". Ages are never
    # exposed: no entry carries anyone's age, and a student who turned
    # age matching off (use_age_for_matching) is treated as ageless —
    # their age is not used for anyone's matching, nor theirs.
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
            age_diff = None
            if (profile.use_age_for_matching and cand.use_age_for_matching
                    and user.current_age is not None
                    and student.current_age is not None):
                age_diff = abs(user.current_age - student.current_age)
            pending = _pending_between(user, student)
            discover.append({
                'user': student,
                'name': cand.public_name(display_name(student)),
                'image': identity_image(cand),
                'level': student.learning_level,
                'level_label': LEVELS.get(student.learning_level, student.learning_level),
                'same_level': same_level,
                'age_diff': age_diff,
                'close_age': age_diff is not None and age_diff <= 5,
                'has_buddy': current_pair(student) is not None,
                'pending': pending,
                'pending_incoming': bool(pending and pending.receiver == user),
            })
        discover.sort(key=lambda entry: (
            not entry['same_level'],
            entry['age_diff'] is None,
            entry['age_diff'] if entry['age_diff'] is not None else 0,
            entry['name'].lower(),
        ))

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
        'names': f'{name_for(user, row.pair.user_a)} & {name_for(user, row.pair.user_b)}',
        'members': [{'name': name_for(user, member),
                     'image': identity_image_for(member)}
                    for member in (row.pair.user_a, row.pair.user_b)],
        'points': row.points,
        'is_mine': bool(pair and row.pair_id == pair.pk),
    } for row in weekly_team_rankings()]

    return render(request, 'student/study_buddy.html', {
        'profile': profile,
        'my_public_name': profile.public_name(display_name(user)),
        'my_image': identity_image(profile),
        'avatar_choices': _picker_choices(AVATAR_CHOICES, profile, 'avatar'),
        'animal_choices': _picker_choices(ANIMAL_CHOICES, profile, 'animal'),
        'pair': pair,
        'buddy': buddy,
        'buddy_name': public_name(buddy) if buddy else '',
        'buddy_image': identity_image_for(buddy) if buddy else None,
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


def _parse_birthday(request):
    """Parse the optional birthday field shared by the identity forms.

    The birthday lives on the user (it normally comes from the
    register form); these forms let students who registered before it
    existed — or who need to correct it — set it. Returns (dob,
    error): a blank field leaves/clears it (None, None); anything
    else must be a real date, not in the future, at most 120 years ago.
    """
    raw = (request.POST.get('date_of_birth') or '').strip()
    if raw == '':
        return None, None
    import datetime
    try:
        dob = datetime.date.fromisoformat(raw)
    except ValueError:
        return None, 'Please enter a valid birthday.'
    today = datetime.date.today()
    if dob > today:
        return None, 'Your birthday cannot be in the future.'
    age = (today.year - dob.year
           - ((today.month, today.day) < (dob.month, dob.day)))
    if age > 120:
        return None, 'Please check your birthday — that makes you over 120 years old.'
    return dob, None


def _save_birthday(request, dob):
    """Store the parsed birthday on the user, when the form sent one."""
    if 'date_of_birth' not in request.POST:
        return
    user = request.user
    if user.date_of_birth != dob:
        user.date_of_birth = dob
        user.save(update_fields=['date_of_birth'])


@login_required
@subscription_required
@require_POST
def study_buddy_identity(request):
    profile = get_or_create_profile(request.user)
    birthday, birthday_error = _parse_birthday(request)
    if birthday_error:
        messages.error(request, birthday_error)
        return redirect('study_buddy')
    nickname = (request.POST.get('nickname') or '').strip()
    nickname_only = request.POST.get('nickname_only') == '1'
    if len(nickname) > 30:
        messages.error(request, 'Please keep your nickname to 30 characters or fewer.')
        return redirect('study_buddy')
    if nickname_only and not nickname:
        messages.error(request, 'Please set a nickname first — then you can choose '
                                'to show only your nickname to other students.')
        return redirect('study_buddy')

    # Identity picture: an uploaded file wins over the picker radios.
    processed_upload = None
    uploaded = request.FILES.get('image_file')
    if uploaded:
        processed_upload, error = _process_identity_upload(uploaded)
        if error:
            messages.error(request, error)
            return redirect('study_buddy')
    choice = (request.POST.get('image_choice') or '').strip()
    choice_type = choice_key = None
    if not processed_upload and choice:
        if choice == 'default':
            choice_type, choice_key = 'animal', 'panda'
        elif choice.startswith('avatar:') or choice.startswith('animal:'):
            choice_type, _, choice_key = choice.partition(':')
            choices = AVATAR_CHOICES if choice_type == 'avatar' else ANIMAL_CHOICES
            if choice_key not in choices:
                messages.error(request, 'That picture choice is not available.')
                return redirect('study_buddy')
        else:
            messages.error(request, 'That picture choice is not available.')
            return redirect('study_buddy')

    profile.nickname = nickname
    profile.nickname_only = nickname_only
    if 'age_matching_present' in request.POST:
        profile.use_age_for_matching = request.POST.get('use_age_for_matching') == '1'
    if processed_upload is not None:
        if profile.image_upload:
            profile.image_upload.delete(save=False)
        profile.image_upload = processed_upload
        profile.image_type = 'upload'
    elif choice_type is not None:
        if choice == 'default' and profile.image_upload:
            profile.image_upload.delete(save=False)
            profile.image_upload = None
        profile.image_type = choice_type
        profile.image_key = choice_key
    profile.save()
    _save_birthday(request, birthday)
    if nickname_only:
        messages.success(request, f'Saved! Other students now see you as “{nickname}”.')
    elif nickname:
        messages.success(request, f'Saved! Your nickname is “{nickname}”, and other '
                                  'students still see your name.')
    else:
        messages.success(request, 'Saved! Other students see your name.')
    return redirect('study_buddy')


def _invite_error(request, text):
    messages.error(request, text)
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def identity_setup(request):
    """Post-subscription identity setup, offered on the subscription
    success page and the student dashboard. Writes the same shared
    StudyBuddyProfile identity the Study Buddy form edits — the
    nickname and picture meeting rooms, the progress leaderboard and
    buddy chat all display — but here the nickname is required, since
    this is the student's one identity, set once. Always lands back
    on the dashboard (the success page cannot be re-rendered without
    its payment parameters)."""
    profile = get_or_create_profile(request.user)
    birthday, birthday_error = _parse_birthday(request)
    if birthday_error:
        messages.error(request, birthday_error)
        return redirect('student_dashboard')
    nickname = (request.POST.get('nickname') or '').strip()
    if not nickname:
        messages.error(request, 'Please choose a nickname — it is how '
                                'classmates will see you.')
        return redirect('student_dashboard')
    if len(nickname) > 30:
        messages.error(request, 'Please keep your nickname to 30 characters or fewer.')
        return redirect('student_dashboard')

    processed_upload = None
    uploaded = request.FILES.get('image_file')
    if uploaded:
        processed_upload, error = _process_identity_upload(uploaded)
        if error:
            messages.error(request, error)
            return redirect('student_dashboard')
    choice = (request.POST.get('image_choice') or '').strip()
    choice_type = choice_key = None
    if not processed_upload and choice:
        if choice == 'default':
            choice_type, choice_key = 'animal', 'panda'
        elif choice.startswith('avatar:') or choice.startswith('animal:'):
            choice_type, _, choice_key = choice.partition(':')
            choices = AVATAR_CHOICES if choice_type == 'avatar' else ANIMAL_CHOICES
            if choice_key not in choices:
                messages.error(request, 'That picture choice is not available.')
                return redirect('student_dashboard')
        else:
            messages.error(request, 'That picture choice is not available.')
            return redirect('student_dashboard')

    profile.nickname = nickname
    profile.nickname_only = request.POST.get('nickname_only') == '1'
    if 'age_matching_present' in request.POST:
        profile.use_age_for_matching = request.POST.get('use_age_for_matching') == '1'
    if processed_upload is not None:
        if profile.image_upload:
            profile.image_upload.delete(save=False)
        profile.image_upload = processed_upload
        profile.image_type = 'upload'
    elif choice_type is not None:
        if choice == 'default' and profile.image_upload:
            profile.image_upload.delete(save=False)
            profile.image_upload = None
        profile.image_type = choice_type
        profile.image_key = choice_key
    profile.save()
    _save_birthday(request, birthday)
    messages.success(request, 'Identity saved! You now appear as '
                              f'“{profile.public_name(display_name(request.user))}” '
                              'in meeting rooms, on the leaderboard and in Study Buddy.')
    return redirect('student_dashboard')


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
        return _invite_error(request, f'{public_name(target)} already has a study buddy.')
    if target.learning_level != user.learning_level:
        return _invite_error(request, 'Study buddies must be at the same level. '
                                      f'{public_name(target)} is at '
                                      f'{LEVELS.get(target.learning_level, target.learning_level)}.')
    pending = _pending_between(user, target)
    if pending:
        if pending.receiver == user:
            return _invite_error(request, f'{public_name(target)} already invited you — '
                                          'accept their invitation instead!')
        return _invite_error(request, f'Your invitation to {public_name(target)} is still pending.')
    BuddyInvitation.objects.create(sender=user, receiver=target)
    messages.success(request, f'Invitation sent to {public_name(target)}!')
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
        messages.info(request, f'You declined the invitation from {public_name(invitation.sender)}.')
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
        return _invite_error(request, f'{public_name(sender)} already has a study buddy.')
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
    messages.success(request, f'You and {public_name(sender)} are study buddies now! '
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
    messages.info(request, f'Invitation to {public_name(invitation.receiver)} cancelled.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_end(request):
    pair = current_pair(request.user)
    if pair:
        buddy_name = public_name(pair.other(request.user))
        pair.delete()
        messages.info(request, f'Your study buddy pairing with {buddy_name} has ended. '
                               'You can invite a new buddy any time.')
    return redirect('study_buddy')


@login_required
@subscription_required
@require_POST
def study_buddy_high_five(request):
    pair = current_pair(request.user)
    if not pair:
        messages.error(request, 'You need a study buddy before you can '
                                'send a high-five.')
        return redirect('student_dashboard')
    status = high_five_status(request.user)
    buddy_name = public_name(pair.other(request.user))
    if not status['can_send']:
        messages.error(request, 'High-fives unlock when you and your buddy '
                                'move up the progress leaderboard — keep '
                                'going!')
        return redirect('student_dashboard')
    BuddyHighFive.objects.create(
        pair=pair, sender=request.user, receiver=pair.other(request.user))
    pair.rank_state.consume_for(request.user)
    messages.success(request, f'🙌 High-five sent to {buddy_name}!')
    return redirect('student_dashboard')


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
    if request.POST.get('from') == 'dashboard':
        return redirect('student_dashboard')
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
    messages.info(request, f'You have blocked {public_name(target)}. '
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
