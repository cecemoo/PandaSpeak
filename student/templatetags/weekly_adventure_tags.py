from datetime import timedelta

from django import template
from django.db.models import Q
from django.utils import timezone

from student.culture_views import CULTURE_PREVIEW_CARDS
from student.history_lessons import HISTORY_CARDS
from student.models import (
    AIConversationUsage, AITeacherCompletion, BuddyInvitation, BuddyPair,
    CulturalInsightCompletion, FamousSpotQuizCompletion,
    HistoryLessonCompletion, LearnedItem, PersonalFlashcard,
    StudentTestSubmission, StudyBuddyProfile, WeeklyStudentPoints,
    WeeklyTeamPoints,
)
from student.study_buddy import current_iso_week, current_pair
from teacher.bingo_models import BingoCard

register = template.Library()

LEVEL2_CULTURE = {card['slug'] for card in CULTURE_PREVIEW_CARDS if card.get('level') == 'level2'}
LEVEL3_CULTURE = {card['slug'] for card in CULTURE_PREVIEW_CARDS if card.get('level') == 'level3'}
LEVEL2_HISTORY = {card['slug'] for card in HISTORY_CARDS if card.get('level') == 'level2'}
LEVEL3_HISTORY = {card['slug'] for card in HISTORY_CARDS if card.get('level') == 'level3'}


def _adventure_data(context):
    """The shared Weekly Adventure payload (missions + Panda Chest
    collection), built at most once per request even though the
    dashboard renders it through two inclusion tags."""
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {}
    cached = getattr(request, '_weekly_adventure_data', None)
    if cached is not None:
        return cached
    data = _build_adventure_data(user)
    request._weekly_adventure_data = data
    return data


@register.inclusion_tag('student/_weekly_adventure.html', takes_context=True)
def weekly_adventure(context):
    """The Weekly Adventure missions card."""
    return _adventure_data(context)


@register.inclusion_tag('student/_weekly_collection.html', takes_context=True)
def weekly_collection(context):
    """The permanent Panda Chest collection panel, rendered as its own
    block under the missions card so the dashboard's left column can
    balance against the right-hand cards."""
    return _adventure_data(context)


def _build_adventure_data(user):
    """Build weekly missions plus the student's permanent Panda Chest collection."""

    now = timezone.localtime()
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = week_start + timedelta(days=7)

    learned_week = LearnedItem.objects.filter(student=user, learned_at__gte=week_start, learned_at__lt=week_end).count()
    flashcard_week = PersonalFlashcard.objects.filter(student=user, created_at__gte=week_start, created_at__lt=week_end).count()
    ai_week = AIConversationUsage.objects.filter(student=user, kind='reply', created_at__gte=week_start, created_at__lt=week_end).exists()
    bingo_done = BingoCard.objects.filter(student=user, has_bingo=True, completed_at__gte=week_start, completed_at__lt=week_end).exists()
    test_week = StudentTestSubmission.objects.filter(student=user, submitted_at__gte=week_start, submitted_at__lt=week_end).exists()
    culture_week = CulturalInsightCompletion.objects.filter(student=user, completed_at__gte=week_start, completed_at__lt=week_end).exists()
    history_week = HistoryLessonCompletion.objects.filter(student=user, completed_at__gte=week_start, completed_at__lt=week_end).exists()

    # Missions for the recently added features (Dec 2026). Each is wired
    # to a real recorded signal, never a page view:
    # - Panda Teacher: a completion row recorded when the class video
    #   ends or its quiz is fully answered.
    # - Treasure Hunt: hunt points actually earned this ISO week, solo
    #   (WeeklyStudentPoints) or with a buddy (WeeklyTeamPoints) — the
    #   same rows that feed the Study Buddy weekly goal and rankings.
    # - Famous Spots: a stop-quiz completion row reported by the map
    #   page once every question in a stop's quiz is answered.
    # - Study Buddy: the student opted in / refreshed their buddy
    #   profile this week, sent an invitation this week, or gained a
    #   buddy this week — all actions any subscriber can take alone.
    teacher_week = AITeacherCompletion.objects.filter(student=user, completed_at__gte=week_start, completed_at__lt=week_end).exists()
    spots_week = FamousSpotQuizCompletion.objects.filter(student=user, completed_at__gte=week_start, completed_at__lt=week_end).exists()
    iso_year, iso_week = current_iso_week()
    hunt_week = WeeklyStudentPoints.objects.filter(student=user, iso_year=iso_year, iso_week=iso_week, points__gt=0).exists()
    if not hunt_week:
        pair = current_pair(user)
        if pair is not None:
            hunt_week = WeeklyTeamPoints.objects.filter(pair=pair, iso_year=iso_year, iso_week=iso_week, points__gt=0).exists()
    buddy_week = (
        StudyBuddyProfile.objects.filter(student=user, opted_in=True, updated_at__gte=week_start, updated_at__lt=week_end).exists()
        or BuddyInvitation.objects.filter(sender=user, created_at__gte=week_start, created_at__lt=week_end).exists()
        or BuddyPair.objects.filter(Q(user_a=user) | Q(user_b=user), created_at__gte=week_start, created_at__lt=week_end).exists()
    )

    all_culture = set(CulturalInsightCompletion.objects.filter(student=user).values_list('lesson_slug', flat=True))
    level2_count = len(all_culture & LEVEL2_CULTURE)
    level3_count = len(all_culture & LEVEL3_CULTURE)
    level2_total = len(LEVEL2_CULTURE)
    level3_total = len(LEVEL3_CULTURE)

    all_history = set(HistoryLessonCompletion.objects.filter(student=user).values_list('lesson_slug', flat=True))
    history_level2_count = len(all_history & LEVEL2_HISTORY)
    history_level3_count = len(all_history & LEVEL3_HISTORY)
    history_level2_total = len(LEVEL2_HISTORY)
    history_level3_total = len(LEVEL3_HISTORY)

    learned_total = LearnedItem.objects.filter(student=user).count()
    flashcard_total = PersonalFlashcard.objects.filter(student=user).count()
    ai_total = AIConversationUsage.objects.filter(student=user, kind='reply').count()
    test_total = StudentTestSubmission.objects.filter(student=user).count()

    missions = [
        {'icon':'📚','label':'Learn 10 new items','done':learned_week >= 10,'detail':f'{min(learned_week,10)} / 10'},
        {'icon':'🈶','label':'Create a personal flash card','done':flashcard_week >= 1,'detail':'Done' if flashcard_week else '0 / 1'},
        {'icon':'🤖','label':'Practice an AI conversation','done':ai_week,'detail':'Done' if ai_week else '0 / 1'},
        {'icon':'🎯','label':'Complete a Bingo','done':bingo_done,'detail':'Done' if bingo_done else '0 / 1'},
        {'icon':'📋','label':'Complete a test','done':test_week,'detail':'Done' if test_week else '0 / 1'},
        {'icon':'🎬','label':'Watch a Panda Teacher class','done':teacher_week,'detail':'Done' if teacher_week else 'Watch 1 video class'},
        {'icon':'🧭','label':'Play Treasure Hunt','done':hunt_week,'detail':'Done' if hunt_week else 'Earn points in a hunt'},
        {'icon':'🗺️','label':'Explore a Famous Spot','done':spots_week,'detail':'Done' if spots_week else 'Finish 1 stop quiz'},
        {'icon':'🤝','label':'Find a Study Buddy','done':buddy_week,'detail':'Done' if buddy_week else 'Opt in or send an invitation'},
    ]
    learning_level = getattr(user, 'learning_level', 'level1') or 'level1'
    if learning_level in ('level2','level3'):
        missions.append({'icon':'🏮','label':'Explore Chinese culture','done':culture_week,'detail':'Done' if culture_week else 'Complete 1 Cultural Insight'})
        missions.append({'icon':'🏯','label':'Explore Chinese history','done':history_week,'detail':'Done' if history_week else 'Complete 1 History lesson'})

    completed = sum(1 for mission in missions if mission['done'])
    mission_total = len(missions)
    progress = round((completed / mission_total) * 100) if mission_total else 0
    if completed >= mission_total and mission_total:
        chest = {'name':'Legendary Panda Chest','icon':'👑🎁','class':'legendary','message':'Amazing! You completed every mission this week.'}
    elif completed >= 3:
        chest = {'name':'Rare Panda Chest','icon':'✨🎁','class':'rare','message':'Great progress — your Rare Chest is unlocked!'}
    elif completed >= 1:
        chest = {'name':'Common Panda Chest','icon':'🎁','class':'common','message':'Nice start — keep going to upgrade your chest.'}
    else:
        chest = {'name':'Panda Chest','icon':'🔒🎁','class':'locked','message':'Complete a mission to unlock your first chest.'}

    # Permanent collection decorations. Each category has a starter and mastery reward.
    rewards = [
        {'key':'culture','icon':'🏮','master_icon':'🌸','name':'Culture','earned':bool(all_culture),'mastered':bool(level2_total and level3_total and level2_count == level2_total and level3_count == level3_total),'detail':f'{level2_count + level3_count} insights explored'},
        {'key':'history','icon':'🏯','master_icon':'📜','name':'History','earned':bool(all_history),'mastered':bool(history_level2_total and history_level3_total and history_level2_count == history_level2_total and history_level3_count == history_level3_total),'detail':f'{history_level2_count + history_level3_count} lessons explored'},
        {'key':'learning','icon':'📚','master_icon':'⭐','name':'Learning','earned':learned_total >= 1,'mastered':learned_total >= 100,'detail':f'{learned_total} items learned'},
        {'key':'conversation','icon':'💬','master_icon':'🤖','name':'Conversation','earned':ai_total >= 1,'mastered':ai_total >= 25,'detail':f'{ai_total} AI replies'},
        {'key':'tests','icon':'📋','master_icon':'🏅','name':'Tests','earned':test_total >= 1,'mastered':test_total >= 5,'detail':f'{test_total} tests completed'},
        {'key':'flashcards','icon':'🈶','master_icon':'✨','name':'Flash Cards','earned':flashcard_total >= 1,'mastered':flashcard_total >= 10,'detail':f'{flashcard_total} cards created'},
    ]
    earned_rewards = sum(1 for reward in rewards if reward['earned'])
    mastered_rewards = sum(1 for reward in rewards if reward['mastered'])
    if mastered_rewards == len(rewards):
        collection_title, collection_class = 'Legendary Learning Panda Chest', 'collection-legendary'
        collection_message = 'Every permanent Panda Chest decoration has reached mastery!'
    elif earned_rewards == len(rewards):
        collection_title, collection_class = 'Golden Learning Panda Chest', 'collection-gold'
        collection_message = 'You collected a reward from every PandaSpeak learning category!'
    elif earned_rewards >= 3:
        collection_title, collection_class = 'Growing Learning Panda Chest', 'collection-growing'
        collection_message = 'Your chest is filling with rewards from across PandaSpeak.'
    elif earned_rewards:
        collection_title, collection_class = 'Learning Panda Chest', 'collection-started'
        collection_message = 'Your permanent collection has begun!'
    else:
        collection_title, collection_class = 'Learning Panda Chest', 'collection-locked'
        collection_message = 'Complete an achievement to add your first permanent decoration.'

    collection = {
        'title': collection_title,
        'class': collection_class,
        'message': collection_message,
        'earned': earned_rewards,
        'mastered': mastered_rewards,
        'total': len(rewards),
        'rewards': rewards,
    }

    days_left = max(0, (week_end.date() - now.date()).days)
    return {'missions':missions,'completed':completed,'mission_total':mission_total,'progress':progress,'chest':chest,'collection':collection,'days_left':days_left}
