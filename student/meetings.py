"""Shared helpers for Panda Teacher virtual meetings.

Kept view-free so the meeting views, the manager pages, and the
dashboard template tags can all use them: eligibility, participant
identities (Study Buddy identity for students, meeting identity for
teachers), the notification fan-out when a meeting is scheduled, and
the Panda Teacher host scripts.
"""
from zoneinfo import ZoneInfo

from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser, Notification
from course.timezone_utils import get_viewer_timezone
from subscription.models import Subscription

from .models import MeetingOptIn, TeacherMeetingProfile, VirtualMeeting
from .study_buddy import display_name, identity_image, identity_image_for, public_name

# Zones offered on the manager scheduling form (the viewer's detected
# zone is added first when it is not already in the list).
COMMON_TIMEZONES = [
    'America/Chicago', 'America/New_York', 'America/Denver',
    'America/Los_Angeles', 'America/Toronto', 'Europe/London',
    'Europe/Paris', 'Asia/Taipei', 'Asia/Shanghai', 'Asia/Singapore',
    'Asia/Tokyo', 'Australia/Sydney', 'UTC',
]


def meetings_eligible(user):
    """Who may see meetings and opt in: staff/managers, teachers, and
    students with an active base subscription — the same convention
    as subscription_required, extended to teachers (who hold no
    student subscription).

    A blocked account is never eligible. The codebase's only
    account-level blocked state is deactivation (``is_active=False`` —
    set from the admin, and set automatically when a subscription
    payment dispute is recorded). Django's auth backend already
    refuses to authenticate a deactivated account at all; this check
    is the same rule stated at the meeting layer, so eligibility
    never depends on how (or whether) the user reached the view."""
    if not user or not user.is_authenticated:
        return False
    if not user.is_active:
        return False
    if user.is_staff or user.is_superuser or getattr(user, 'is_teacher', False):
        return True
    subscription = Subscription.objects.filter(user=user).first()
    return bool(subscription and subscription.is_active
                and not subscription.is_disputed)


def participant_identity(user):
    """How ``user`` appears in a meeting: display name, role tag, and
    identity image. Teachers use their meeting identity (nickname
    when set).

    Students appear under their Study Buddy nickname WHENEVER they
    have set one — not only when the nickname-only privacy toggle is
    on (Cece, 2026-12-08). This name is what the garden-scene
    nameplates show AND what the room passes to the Jitsi embed as
    the participant's displayName, from which Jitsi derives the
    initials on its avatar placeholder — so a set nickname must win
    over the real name on every meeting surface, or the real name
    (and its initial) leaks into the room. With no nickname set, the
    student gets their Study Buddy public name, exactly as before
    (nickname-only privacy still respected)."""
    if getattr(user, 'is_teacher', False):
        profile = getattr(user, 'meeting_profile', None)
        nickname = (profile.nickname.strip()
                    if profile is not None else '')
        return {
            'name': nickname or display_name(user),
            'role': 'Teacher',
            'image': identity_image(profile),
        }
    profile = getattr(user, 'study_buddy_profile', None)
    nickname = (profile.nickname.strip()
                if profile is not None else '')
    return {
        'name': nickname or public_name(user),
        'role': 'Student',
        'image': identity_image_for(user),
    }


def participants_for(meeting):
    """The participant strip: everyone who opted in, with identities.

    Opt-ins belonging to blocked (deactivated) accounts are left out:
    a user blocked after opting in no longer appears in the roster
    shown to other participants or to managers."""
    opt_ins = (meeting.opt_ins.select_related('user')
               .filter(user__is_active=True).order_by('created_at'))
    participants = []
    for opt_in in opt_ins:
        entry = participant_identity(opt_in.user)
        entry['user_id'] = opt_in.user_id
        participants.append(entry)
    return participants


def format_in_zone(dt, zone_name):
    """'Fri, Dec 4, 2026, 3:30 PM' in the given IANA zone."""
    try:
        zone = ZoneInfo(zone_name)
    except Exception:
        zone = timezone.get_current_timezone()
    return dt.astimezone(zone).strftime('%a, %b %-d, %Y, %-I:%M %p')


def meeting_times(request, meeting):
    """The meeting's start in its scheduled zone and in the viewer's
    own zone, resolved through the site's shared viewer-timezone
    mechanism (the ``viewer_timezone`` cookie / session detection in
    course.timezone_utils — the same one the tutoring slots use).

    Every surface that shows a meeting time must go through here so
    the time and its zone label always agree: the scheduled line is
    formatted IN the scheduled zone, and the "your time" line IN the
    viewer's detected zone. (Rendering ``starts_at`` with Django's
    ``|date`` filter instead converts it to the middleware-activated
    zone while a template may still label it with the scheduled zone —
    the mismatch behind the Dec 4, 2026 bug reports.)"""
    viewer_name, _viewer_zone = get_viewer_timezone(request)
    return {
        'scheduled': '{} ({})'.format(
            format_in_zone(meeting.starts_at, meeting.timezone_name),
            meeting.timezone_name),
        'viewer': '{} ({})'.format(
            format_in_zone(meeting.starts_at, viewer_name),
            viewer_name),
        'viewer_zone': viewer_name,
    }


def notify_new_meeting(meeting):
    """Tell every student and teacher about a new meeting, through
    the site's in-app Notification system. The message carries the
    meeting-zone time (the zone announced at scheduling); the
    meetings page also shows each viewer their own zone."""
    when = format_in_zone(meeting.starts_at, meeting.timezone_name)
    message = (
        'Panda Teacher is hosting a {minutes}-minute Chinese practice '
        'meeting: “{topic}”. It starts {when} ({zone}). Open the '
        'meetings page to opt in — the room opens {early} minutes '
        'before the start.'
    ).format(
        minutes=meeting.duration_minutes, topic=meeting.topic,
        when=when, zone=meeting.timezone_name,
        early=VirtualMeeting.JOIN_EARLY_MINUTES)
    # is_active=True excludes blocked (deactivated) accounts: a blocked
    # user is never notified about a meeting.
    recipients = CustomUser.objects.filter(
        is_active=True, is_staff=False, is_superuser=False)
    Notification.objects.bulk_create([
        Notification(
            user=user, title='📅 New Panda Teacher Meeting',
            message=message, link=reverse('meetings_home'))
        for user in recipients
    ])
    return recipients.count()


def opted_in(meeting, user):
    return MeetingOptIn.objects.filter(meeting=meeting, user=user).exists()


def get_or_create_teacher_profile(user):
    profile, _created = TeacherMeetingProfile.objects.get_or_create(
        teacher=user)
    return profile


def spoken_topic(topic):
    """The part of a meeting topic that can be read aloud: its leading
    Chinese title. Topics are written for display with BoPoMoFo,
    Pinyin and English glosses (e.g. '自我介紹 (ㄗˋ ㄨㄛˇ…) — Introduce
    yourself in Chinese'), which no voice can pronounce; the spoken
    script — and the speech bubble, so the two stay identical — uses
    just the Chinese. Falls back to the full topic when it has no
    leading Chinese."""
    out = []
    for ch in topic:
        if ('\u3400' <= ch <= '\u4dbf' or '\u4e00' <= ch <= '\u9fff'
                or ch in '、，。！？：「」『』'):
            out.append(ch)
        elif out:
            break
    return ''.join(out).strip('、，。 ') or topic


# Panda Teacher host scripts. The Chinese lines are what the panda
# says (server-generated Mandarin audio; see meeting_audio.py) and
# shows in its speech bubble; English follows for learners.
def greeting_lines(meeting):
    topic = spoken_topic(meeting.topic)
    return {
        'zh': '大家好！歡迎來到熊貓老師的中文聊天室！'
              '今天的主題是「{}」。我們一起練習說中文吧！'.format(topic),
        'en': "Hello everyone! Welcome to Panda Teacher's Chinese "
              "chat room! Today's topic is “{}”. "
              "Let's practice speaking Chinese together!".format(topic),
    }


def closing_lines():
    return {
        'zh': '時間到了！今天的聊天室結束了。大家做得很好，我們下次見！',
        'en': "Time's up! Today's chat room is over. "
              'You all did great — see you next time!',
    }


def solo_prompt_lines(meeting):
    """Panda Teacher's company for a participant who is alone in the
    room (Cece, 2026-12-05): when only one person has joined, the
    panda speaks up every so often so they are not sitting in
    silence — short practice prompts tied to the meeting's topic
    (quoted through spoken_topic, like the greeting) plus gentle
    encouragement. The room page cycles through these in order;
    each line is narrated by the same server-audio pipeline as the
    greeting (see meeting_audio.py) and shown in the speech bubble
    at the same time."""
    topic = spoken_topic(meeting.topic)
    return [
        {
            'zh': '現在房間裡只有我們兩個，不要害羞！'
                  '先用中文跟熊貓老師說說你自己吧。',
            'en': "It's just the two of us in the room right now — "
                  "don't be shy! Tell Panda Teacher about yourself "
                  'in Chinese.',
        },
        {
            'zh': '我們先來練習今天的主題「{}」：'
                  '試著用一句中文說說看，慢慢說就好。'.format(topic),
            'en': 'Let\'s practice today\'s topic, "{}": try saying '
                  'one sentence about it in Chinese — take your '
                  'time.'.format(topic),
        },
        {
            'zh': '想到「{}」，你會先想到哪一個中文詞呢？'
                  '大聲說出來吧！'.format(topic),
            'en': 'When you think of "{}", which Chinese word comes '
                  'to mind first? Say it out '
                  'loud!'.format(topic),
        },
        {
            'zh': '你做得很好！說中文就是要多開口，說錯了也沒關係。',
            'en': 'You are doing great! Speaking Chinese means '
                  'opening your mouth — mistakes are perfectly okay.',
        },
        {
            'zh': '跟著熊貓老師一起說一次今天的主題：「{}」。'.format(topic),
            'en': 'Say today\'s topic together with Panda Teacher: '
                  '"{}".'.format(topic),
        },
        {
            'zh': '我們一邊等其他同學，一邊聊聊天：你今天過得好嗎？',
            'en': "While we wait for the others, let's chat a "
                  'little: how is your day going?',
        },
    ]


def sparkle_prompt_lines(meeting):
    """Panda Teacher's lively nudges for a SOLO conversation that
    has already started (Cece, 2026-12-06): once the student and
    the panda are actually talking, the rotating companion prompts
    above stop — an introductory line landing mid-conversation
    reads as the panda greeting all over again. In their place,
    after a long quiet stretch, the panda offers ONE playful
    spark: a mini game or a quick challenge, a different one each
    time, never the same one twice in a session. The room page
    owns the timing and the used-set; this is just the menu, tied
    to the meeting's topic like the companion prompts, and
    narrated by the same server-audio pipeline (meeting_audio)."""
    topic = spoken_topic(meeting.topic)
    return [
        {
            'zh': '我們來玩詞語接龍！我先說：「中文」，'
                  '你用「文」開頭說一個詞，換你了！',
            'en': "Let's play word chain! I'll start: “中文”. "
                  'Now you say a word that starts with 「文」 — '
                  'your turn!',
        },
        {
            'zh': '快問快答，二選一！你比較喜歡早上練習中文，'
                  '還是晚上練習中文？為什麼？',
            'en': 'Quick choice! Do you prefer practising Chinese '
                  'in the morning or in the evening? Why?',
        },
        {
            'zh': '小挑戰！用三個中文詞形容今天的主題'
                  '「{}」，你想到哪三個？'.format(topic),
            'en': 'Mini challenge! Describe today\'s topic, "{}", '
                  'with three Chinese words. Which three come to '
                  'mind?'.format(topic),
        },
        {
            'zh': '換你教熊貓老師！教我一個你最喜歡的中文詞，'
                  '再用它說一句話，好嗎？',
            'en': 'Your turn to teach Panda Teacher! Teach me one '
                  'Chinese word you really like, and use it in a '
                  'sentence.',
        },
        {
            'zh': '來完成句子：「我覺得學中文最有趣的是……」'
                  '你會怎麼說下去？',
            'en': 'Finish my sentence: “我覺得學中文最有趣的是……” '
                  '(The most interesting thing about learning '
                  'Chinese is…) — how would you continue?',
        },
        {
            'zh': '猜猜看！我心裡想了一個跟「{}」有關的東西，'
                  '你問我問題，把它猜出來！'.format(topic),
            'en': 'Guessing game! I am thinking of something about '
                  '"{}". Ask me questions and guess what it '
                  'is!'.format(topic),
        },
    ]
