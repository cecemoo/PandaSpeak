from multiprocessing import context
from django.shortcuts import redirect, render, get_object_or_404
from django.contrib.auth.decorators import login_required
from subscription.models import Subscription, RenewalSurveyInvite
from subscription.renewal_survey import notify_managers_renewal_survey_response
from subscription.decorators import subscription_required
from subscription.plan_access import is_plus
from teacher.models import Vocabulary, Sentence, Pronunciation, Idiom, Tone, VocabularyCategory, SentenceCategory, IdiomCategory, LearningSurvey, SurveyResponse, LearningSubcategory
from teacher.models import SentencePattern
from teacher.sentence_patterns import EXAMPLE_LEVELS, ensure_sentence_patterns, pattern_is_listed, pattern_payload
from datetime import date
from django.http import JsonResponse
from django.core.mail import EmailMessage
from django.conf import settings
from django.utils import timezone
from .models import LanguageTest, TestQuestion, StudentSpeakingAnswer, StudentTestSubmission, StudentListeningAnswer, StudentSpeakingAnswer, Favorite, AssessmentRequest, DEFAULT_TEST_TIME_LIMIT_MINUTES
from .models import LearnedItem
from teacher.models import LearningSurvey, SurveyResponse, SurveyAnswer
from django.contrib import messages
from django.core.mail import send_mail
from django.db.models import Q, Sum
from account.models import Notification
from django.urls import reverse
from django.conf import settings
from datetime import timedelta
from django.db import transaction
from .models import TimedTestAttempt
from .timed_tests import finalize_attempt, notify_managers_speaking_submission
from .study_buddy import (
    current_pair, high_five_status, identity_image, identity_is_set,
    identity_picker_choices, name_for, public_name,
    total_progress_leaderboard,
)






@login_required(login_url='my_login')
def student_dashboard(request):
    has_subscription = Subscription.objects.filter(
        user=request.user,
        is_active=True
    ).exists()
    sub = Subscription.objects.filter(
        user=request.user,
        is_active=True
    ).first()

    student_level = request.user.learning_level
    if student_level == 'level1':
        allowed_levels = ['level1', 'all']
    elif student_level == 'level2':
        allowed_levels = ['level1', 'level2', 'all']
    elif student_level == 'level3':
        allowed_levels = ['level1', 'level2', 'level3', 'all']
    else:
        allowed_levels = ['level1', 'level2', 'level3', 'all']
    total_vocabulary = Vocabulary.objects.filter(
        level__in=allowed_levels
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct().count()

    total_sentences = Sentence.objects.filter(
        level__in=allowed_levels
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct().count()
    
    total_expressions = Idiom.objects.filter(
        level__in=allowed_levels
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct().count()

    learned_vocabulary = LearnedItem.objects.filter(
        student=request.user,
        vocabulary__isnull=False,
        vocabulary__level__in=allowed_levels
    ).count()
    learned_sentences = LearnedItem.objects.filter(
        student=request.user,
        sentence__isnull=False,
        sentence__level__in=allowed_levels
    ).count()
    learned_expressions = LearnedItem.objects.filter(
        student=request.user,
        idiom__isnull=False,
        idiom__level__in=allowed_levels
    ).count()
    total_materials = (
        total_vocabulary
        + total_sentences
        + total_expressions
    )
    total_learned = (
        learned_vocabulary
        + learned_sentences
        + learned_expressions
    )
    if total_materials > 0:
        overall_progress = round(
            (total_learned / total_materials) * 100
        )
    else:
        overall_progress = 0

    if total_vocabulary > 0:
        vocabulary_progress = round(
            (learned_vocabulary / total_vocabulary) * 100
        )
    else:
        vocabulary_progress = 0
    if total_sentences > 0:
        sentence_progress = round(
            (learned_sentences / total_sentences) * 100
        )
    else:
        sentence_progress = 0
    if total_expressions > 0:
        expression_progress = round(
            (learned_expressions / total_expressions) * 100
        )
    else:
         expression_progress = 0

    now = timezone.now()

    available_surveys = LearningSurvey.objects.filter(
        is_active=True,
        published_at__isnull=False
    ).exclude(
        # The system renewal survey is invitation-only; it must never
        # leak to all students here (see student_survey_list).
        is_system_renewal=True
    ).filter(
        Q(student_group__students=request.user) |
        Q(student_group__isnull=True)
    ).exclude(
        responses__student=request.user
    ).distinct()
    available_surveys = [
        survey for survey in available_surveys
        if now < survey.published_at + timedelta(days=survey.availability_days)
    ]

    recently_learned = LearnedItem.objects.filter(
    student=request.user
    ).select_related(
        'vocabulary',
        'sentence',
        'idiom'
    ).order_by('-learned_at')[:5]

    buddy_leaderboard = total_progress_leaderboard(request.user)
    for entry in buddy_leaderboard:
        entry['is_mine'] = request.user.pk in entry['user_ids']

    buddy_chat = None
    pair = current_pair(request.user)
    if pair:
        buddy = pair.other(request.user)
        recent = list(pair.messages.select_related('sender')
                      .order_by('-created_at')[:50])[::-1]
        buddy_chat = {
            'buddy_name': public_name(buddy),
            'messages': [{
                'sender_name': name_for(request.user, msg.sender),
                'body': msg.body,
                'is_mine': msg.sender_id == request.user.pk,
                'created_at': msg.created_at,
            } for msg in recent],
        }

    identity_profile = getattr(request.user, 'study_buddy_profile', None)
    identity_context = {
        'show_identity_setup': sub is not None,
        'identity_profile': identity_profile,
        'identity_set': identity_is_set(identity_profile),
        'identity_image': identity_image(identity_profile),
        'identity_public_name': public_name(request.user),
    }
    identity_context.update(identity_picker_choices(identity_profile))

    context = {
        'has_subscription': sub is not None,
        'buddy_leaderboard': buddy_leaderboard,
        'buddy_high_five': high_five_status(request.user),
        'buddy_chat': buddy_chat,
        **identity_context,
        'dialogue_plus_active': is_plus(request.user),
        'SubPlan': sub.subscription_plan if sub else 'No Active Subscription',
        'available_surveys': available_surveys,
        'VAPID_PUBLIC_KEY': settings.VAPID_PUBLIC_KEY,
        'learned_vocabulary': learned_vocabulary,
        'total_vocabulary': total_vocabulary,
        'learned_sentences': learned_sentences,
        'total_sentences': total_sentences,
        'learned_expressions': learned_expressions,
        'total_expressions': total_expressions,
        'total_learned': total_learned,
        'total_materials': total_materials,
        'overall_progress': overall_progress,
        'vocabulary_progress': vocabulary_progress,
        'sentence_progress': sentence_progress,
        'expression_progress': expression_progress,
        'recently_learned': recently_learned,



    }
    return render(request, 'student/student_dashboard.html', context)



@login_required(login_url='my_login')
def access_learning_materials(request):
    has_subscription = Subscription.objects.filter(
        user=request.user,
        is_active=True
    ).first()

    if not has_subscription:
        return redirect('subscription_plans')
    
    vocabulary_categories = VocabularyCategory.objects.prefetch_related('vocabularies').all()
    sentence_categories = SentenceCategory.objects.prefetch_related('sentences').all()
    idiom_categories = IdiomCategory.objects.prefetch_related('idioms').all()
    last_learning = request.session.get('last_learning')
    context = {
        'vocabulary_categories': vocabulary_categories,
        'sentence_categories': sentence_categories,
        'idiom_categories': idiom_categories,
        'last_learning': last_learning,
    }
    return render(request, 'student/access_learning_materials.html', context)



# --- Learning-material search helpers -------------------------------------
# Stored Pinyin carries tone marks (e.g. "chuàngzào"), but students usually
# type it without them ("chuangzao"). Search therefore also matches Pinyin
# through a tone-insensitive pattern (each typed vowel also matches its
# tone-marked forms, spaces optional), and against the BoPoMoFo (Zhuyin)
# rendering of the Pinyin, so every associated word and expression is found
# however the student types it.
import re as _re
import unicodedata as _unicodedata

from .bopomofo import pinyin_to_zhuyin as _pinyin_to_zhuyin

_PINYIN_CHAR_CLASSES = {
    'a': '[aāáǎà]', 'e': '[eēéěè]', 'i': '[iīíǐì]', 'o': '[oōóǒò]',
    'u': '[uūúǔùǖǘǚǜüv]', 'v': '[uūúǔùǖǘǚǜüv]',
    'n': '[nńňǹ]', 'm': '[mḿ]',
}


def _plain_pinyin(text):
    """'Chuàng zào' -> 'chuangzao': lowercase, no tone marks, no spaces."""
    decomposed = _unicodedata.normalize('NFKD', text or '')
    base = ''.join(c for c in decomposed if not _unicodedata.combining(c))
    return _re.sub(r"[\s'’\-]", '', base.lower())


def _pinyin_regex(query):
    """Tone-insensitive regex for matching a typed Pinyin query against a
    stored (tone-marked) Pinyin field, or None if the query is not Pinyin-like
    (e.g. it is Chinese characters or pure punctuation)."""
    skeleton = _plain_pinyin(_re.sub(r'\d', '', query or ''))
    if not skeleton or not skeleton.isascii() or not skeleton.isalpha():
        return None
    parts = [_PINYIN_CHAR_CLASSES.get(c, _re.escape(c)) for c in skeleton]
    return '(?i)' + r'\s*'.join(parts)


def _zhuyin_key(text):
    """BoPoMoFo string with spaces and tone marks removed, for matching."""
    return _re.sub(r"[ˊˇˋ˙\s]", '', text or '')


def _zhuyin_match_ids(base_qs, query, pinyin_fields):
    """Ids in base_qs whose Pinyin, written in BoPoMoFo, contains the query.

    BoPoMoFo is derived from Pinyin at display time (there is no database
    column), so this runs in Python over the visible items only.
    """
    query_key = _zhuyin_key(query)
    if not query_key or not any('\u3105' <= c <= '\u3129' for c in query_key):
        return []
    ids = []
    fields = ['id'] + list(pinyin_fields)
    for row in base_qs.values(*fields):
        for field in pinyin_fields:
            try:
                rendered = _pinyin_to_zhuyin(row.get(field) or '')
            except Exception:
                continue
            if query_key in _zhuyin_key(rendered):
                ids.append(row['id'])
                break
    return ids


@login_required(login_url='my_login')
@subscription_required
def learning_material_search(request):
    """Search showing ONLY the words and expressions associated with a term.

    Cece's specification (2026-12-03): "Only show associated words and
    expressions. For example, if user types eat, it will display all
    materials associated with eat." An item is associated when:

    - it matches the term directly (its characters, Pinyin — tone-marked,
      plain or BoPoMoFo — English translation, meaning, example fields, or
      its category/subcategory name), or
    - it belongs to the same topic set as a directly matched item. The
      topic set is the finest grouping on Vocabulary/Idiom: the item's
      subcategory within its category. So 吃 (Food and Dining /
      "Eating & Appetite") also surfaces set-mates like 餐廳 or 餓 even
      though they contain no "eat" text.

    Sentences are NOT a result type here any more, and nothing outside
    those two association rules is shown. Visibility rules apply to both
    direct and topic-associated results alike.
    """
    query = request.GET.get('q', '').strip()
    vocabularies = Vocabulary.objects.none()
    idioms = Idiom.objects.none()
    if query:
        visibility_q = (
            Q(visibility='all') |
            Q(
                visibility='groups',
                allowed_groups__students=request.user
            )
        )
        # Tone-insensitive Pinyin matching: the pattern is None when the
        # query is not Pinyin-like, in which case these terms match nothing.
        pinyin_pattern = _pinyin_regex(query)
        if pinyin_pattern:
            plain_q = (
                Q(pinyin__regex=pinyin_pattern) |
                Q(example_pinyin__regex=pinyin_pattern)
            )
        else:
            plain_q = Q(pk__in=[])

        direct_q = (
            Q(pinyin__icontains=query) |
            Q(english_translation__icontains=query) |
            Q(meaning__icontains=query) |
            Q(example_sentence__icontains=query) |
            Q(example_pinyin__icontains=query) |
            Q(example_translation__icontains=query) |
            Q(category__category_name__icontains=query) |
            Q(subcategory__icontains=query) |
            plain_q
        )

        vocab_base = Vocabulary.objects.filter(visibility_q)
        direct_vocabularies = vocab_base.filter(
            Q(word__icontains=query) |
            direct_q |
            Q(id__in=_zhuyin_match_ids(
                vocab_base, query, ['pinyin', 'example_pinyin']))
        ).distinct().select_related('category')

        idiom_base = Idiom.objects.filter(visibility_q)
        direct_idioms = idiom_base.filter(
            Q(idiom__icontains=query) |
            direct_q |
            Q(id__in=_zhuyin_match_ids(
                idiom_base, query, ['pinyin', 'example_pinyin']))
        ).distinct().select_related('category')

        # Topic association: every topic set (category + subcategory) a
        # directly matched item belongs to pulls in its visible set-mates,
        # across both words and expressions. Items without a subcategory
        # have no finer topic set and do not expand.
        topic_keys = set()
        for item in list(direct_vocabularies) + list(direct_idioms):
            subcategory = (item.subcategory or '').strip()
            if not subcategory or item.category_id is None:
                continue
            topic_keys.add((
                item.category.category_name.strip().lower(),
                subcategory.lower(),
            ))
        topic_q = Q(pk__in=[])
        for category_name, subcategory in topic_keys:
            topic_q |= Q(
                category__category_name__iexact=category_name,
                subcategory__iexact=subcategory,
            )

        vocabularies = vocab_base.filter(
            Q(id__in=direct_vocabularies.values('id')) | topic_q
        ).distinct().select_related('category')
        idioms = idiom_base.filter(
            Q(id__in=direct_idioms.values('id')) | topic_q
        ).distinct().select_related('category')

    context = {
        'query': query,
        'vocabularies': vocabularies,
        'idioms': idioms,
    }
    return render(
        request,
        'student/learning_material_search.html',
        context
    )
       





@login_required(login_url='my_login')
@subscription_required
def vocabulary_category_page(request, category_id):
    category = VocabularyCategory.objects.get(id=category_id)
    request.session['last_learning'] = {
        'title': f'Vocabulary: {category.category_name}',
        'url': reverse(
            'vocabulary_category_page',
            args=[category.id]
        )
    }
    vocabularies = Vocabulary.objects.filter(
        category=category
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct()
    selected_level = request.GET.get('level') or request.user.learning_level
    if selected_level == 'level1':
        vocabularies = vocabularies.filter(level__in=['level1', 'all'])
    elif selected_level == 'level2':
        vocabularies = vocabularies.filter(
            level__in=['level1', 'level2', 'all']
        )
    elif selected_level == 'level3':
        vocabularies = vocabularies.filter(
            level__in=['level1', 'level2', 'level3', 'all']
        )
    favorite_vocabulary_ids = set(
        Favorite.objects.filter(
            student=request.user,
            vocabulary__isnull=False
        ).values_list('vocabulary_id', flat=True)
    )
    learned_vocabulary_ids = set(
        LearnedItem.objects.filter(
            student=request.user,
            vocabulary__isnull=False
        ).values_list('vocabulary_id', flat=True)
    )
    vocabularies = vocabularies.exclude(id__in=learned_vocabulary_ids)
    return render(request, 'student/vocabulary_page.html', {'category': category, 'vocabularies': vocabularies, 'selected_level': selected_level, 'favorite_vocabulary_ids': favorite_vocabulary_ids, 'learned_vocabulary_ids': learned_vocabulary_ids})



@login_required(login_url='my_login')
@subscription_required
def pronunciation_page(request):
    pronunciations = Pronunciation.objects.all()
    base_sets = list(
        Tone.objects.values_list('base_pinyin', flat=True)
        .distinct()
        .order_by('base_pinyin')
    )
    tones = []
    today = date.today().isoformat()
    if base_sets:
        if request.session.get('tone_date') != today:
            index = date.today().toordinal() % len(base_sets)
            request.session['tone_date'] = today
            request.session['today_base'] = base_sets[index]
            
        today_base = request.session.get('today_base')
        tones = Tone.objects.filter(base_pinyin=today_base).order_by('id')
    return render(request, 'student/pronunciation_page.html', {'pronunciations': pronunciations, 'tones': tones})



@login_required(login_url='my_login')
@subscription_required
def sentence_category_page(request, category_id):
    category = SentenceCategory.objects.get(id=category_id)
    request.session['last_learning'] = {
        'title': f'Sentences: {category.category_name}',
        'url': reverse(
            'sentence_category_page',
            args=[category.id]
        )
    }
    sentences = Sentence.objects.filter(
        category=category
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct()
    selected_level = request.GET.get('level') or request.user.learning_level
    if selected_level == 'level1':
        sentences = sentences.filter(level='level1')
    elif selected_level == 'level2':
        sentences = sentences.filter(
            level__in=['level1', 'level2']
        )
    elif selected_level == 'level3':
        sentences = sentences.filter(
            level__in=['level1', 'level2', 'level3']
        )
    favorite_sentence_ids = set(
        Favorite.objects.filter(
            student=request.user,
            sentence__isnull=False
        ).values_list('sentence_id', flat=True)
    )
    learned_sentence_ids = set(
        LearnedItem.objects.filter(
            student=request.user,
            sentence__isnull=False
        ).values_list('sentence_id', flat=True)
    )
    sentences = sentences.exclude(id__in=learned_sentence_ids)
    # Pattern learning for this everyday situation: patterns assigned
    # to the category, or derived from sentences in it. The saved
    # sentences themselves stay available as the Examples panel.
    ensure_sentence_patterns()
    patterns = SentencePattern.objects.filter(
        Q(category=category) | Q(examples__category=category)
    ).prefetch_related(
        'options', 'options__source_sentence', 'examples'
    ).distinct()
    if selected_level == 'level1':
        patterns = patterns.filter(level='level1')
    elif selected_level == 'level2':
        patterns = patterns.filter(level__in=['level1', 'level2'])
    elif selected_level == 'level3':
        patterns = patterns.filter(level__in=['level1', 'level2', 'level3'])
    pattern_cards = [
        pattern_payload(pattern, EXAMPLE_LEVELS.get(selected_level))
        for pattern in patterns
        if pattern_is_listed(pattern)
    ]
    return render(request, 'student/sentence_page.html', {'category': category, 'sentences': sentences, 'selected_level': selected_level, 'favorite_sentence_ids': favorite_sentence_ids, 'learned_sentence_ids': learned_sentence_ids, 'pattern_cards': pattern_cards})


   

@login_required(login_url='my_login')
@subscription_required
def idiom_category_page(request, category_id):
    category = IdiomCategory.objects.get(id=category_id)
    request.session['last_learning'] = {
        'title': f'Chinese Expressions: {category.category_name}',
        'url': reverse(
            'idiom_category_page',
            args=[category.id]
        )
    }
    idioms = Idiom.objects.filter(
        category=category
    ).filter(
        Q(visibility='all') |
        Q(
            visibility='groups',
            allowed_groups__students=request.user
        )
    ).distinct()


    selected_level = request.GET.get('level') or request.user.learning_level
    if selected_level == 'level1':
        idioms = idioms.filter(level='level1')
    elif selected_level == 'level2':
        idioms = idioms.filter(
            level__in=['level1', 'level2']
        )
    elif selected_level == 'level3':
        idioms = idioms.filter(
            level__in=['level1', 'level2', 'level3']
        )
    expression_subcategories = {
        'daily life': [
            'Greetings & Politeness', 'Everyday Activities',
            'Communication & Conversation', 'Habits & Routines',
            'Decisions & Choices', 'Requests & Responses', 'Common Situations',
            'Emotions & Reactions', 'Behavior & Personality', 'Difficulties & Challenges',
        ],
        'life & philosophy': [
            'Wisdom & Life Lessons', 'Values & Principles',
            'Happiness & Contentment', 'Personal Growth',
            'Attitude & Mindset', 'Success & Failure', 'Time & Opportunity',
            'Cause & Effect', 'Human Nature & Relationships',
        ],
        'weather': ["Pleasant Weather & Scenery","Wind & Storms","Rain & Thunder","Extreme Weather","Weather Metaphors & Life Lessons"],
        'society & resource': ["Resources & Value","Wealth & Social Status","Public Welfare & Responsibility","Cooperation & Interdependence","Social Behavior & Opportunity"],
        'emotions': ["Anger & Frustration","Fear & Anxiety","Joy & Excitement","Sadness & Grief","Surprise & Mixed Feelings"],
        'work & career': ["Hard Work & Dedication","Career Success & Achievement","Workplace Challenges & Setbacks"],
        'people': ["Personality & Character","Speech & Behavior","Judgment & Perception","Difficulties & Survival","Humor & Everyday Sayings"],
        'food and dining': ["Food & Ingredients","Cooking & Preparation","Eating & Appetite","Taste & Flavor","Dining Etiquette & Sharing"],
        'nature': ["Nature & Landscapes","Weather & Seasons","Plants & Flowers","Fire, Water & Natural Forces","Nature as Metaphor"],
        'problems & challenges & situations': ["Difficulties & Setbacks","Causes & Consequences","Solutions & Coping","Conflict & Dilemmas","Unexpected Situations"],
        'animals': ["Courage & Strength","Success & Achievement","Wisdom & Strategy","Personality & Behavior","Danger & Difficulties","Relationships & Society","Animal Characteristics & Comparisons"],
    'numbers': ["Unity & Consistency","Actions & Decisions","Numbers & Quantities","Perfection & Repetition","Emotions & Feelings"],
    'colors': ["Colors & Appearance","Clarity & Truth","Emotions & Facial Expressions","Success & Recognition","Descriptions & Metaphors"],
    'body parts': ["Eyes & Observation","Ears & Listening","Mouth & Speech","Heart & Emotions","Hands, Feet & Actions","Physical Appearance & Health","Mindset & Character","Human Relationships"],
    'family & relationships': ["Family Harmony & Values","Marriage & Couples","Parenting & Children","Family Duties & Support","Family Conflict & Difficulties","Love & Relationships","Relatives & Generations","Social Customs & Roles"],
            'time & dates': ["Time Is Precious","Punctuality & Timing","Time Management & Productivity","Passing Time & Change","Patience & Waiting","Opportunities & Deadlines","Seasons & Passage of Time"],
            'friendship': ["Making Friends","Trust & Loyalty","Support & Encouragement","Friendship & Affection","Conflict & Reconciliation","Social Relationships","Friendship & Betrayal"],
    }.get(category.category_name.strip().lower(), [])
    # Subcategories managed on the manager dashboard are the source of
    # truth: append any registered names the legacy list above does not
    # know about, so new dashboard subcategories also show on this page.
    registry_subcategories = list(
        LearningSubcategory.objects.filter(
            material_type='expression',
            category_id_value=category.pk,
        ).order_by('name').values_list('name', flat=True)
    )
    for registry_name in registry_subcategories:
        if registry_name not in expression_subcategories:
            expression_subcategories.append(registry_name)
    favorite_idiom_ids = set(
        Favorite.objects.filter(
            student=request.user,
            idiom__isnull=False
        ).values_list('idiom_id', flat=True)
    )
    learned_idiom_ids = set(
        LearnedItem.objects.filter(
            student=request.user,
            idiom__isnull=False
        ).values_list('idiom_id', flat=True)
    )
    idioms = idioms.exclude(id__in=learned_idiom_ids)
    idiom_list = list(idioms)
    if expression_subcategories:
        grouped_idioms = [
            {'name': name, 'items': [item for item in idiom_list if item.subcategory == name]}
            for name in expression_subcategories
        ]
        grouped_idioms.append({
            'name': 'Other Expressions',
            'items': [item for item in idiom_list if item.subcategory not in expression_subcategories],
        })
        grouped_idioms = [group for group in grouped_idioms if group['items']]
    elif idiom_list:
        # No known subcategories for this category: still show everything
        # under one group rather than rendering an empty page.
        grouped_idioms = [{'name': category.category_name, 'items': idiom_list}]
        expression_subcategories = [category.category_name]
    else:
        grouped_idioms = []
    return render(request, 'student/idiom_page.html', {'category': category, 'idioms': idioms, 'selected_level': selected_level, 'favorite_idiom_ids': favorite_idiom_ids, 'learned_idiom_ids': learned_idiom_ids, 'subcategories': expression_subcategories, 'grouped_idioms': grouped_idioms})
   



@login_required(login_url='my_login')
def subscription_plans(request):
    return render(request, 'student/subscription_plans.html')


@login_required(login_url='my_login')
def account_management(request):
    sub = Subscription.objects.filter( user=request.user, is_active=True).first()
    context = {
        "has_subscription": sub is not None,
        "SubPlan": sub.subscription_plan if sub else 'No Active Subscription',
        "is_cancelled": sub.is_cancelled if sub else False,
        "access_until": sub.access_until if sub else None,
        "payment_source": sub.payment_source if sub else 'individual',
        "school_name": sub.school_name if sub else '',
    }
    return render(request, 'student/account_management.html', context)



@login_required(login_url='my_login')
def subscription_locked(request):
    return render(request, 'student/subscription_locked.html')



def _visible_to_student_q(user):
    """Visibility rule for student-facing LanguageTest querysets.

    A test assigned to specific students is visible only to those students;
    an unassigned test keeps the group rule (visible when the student is in
    its student group, or when it has no group).
    """
    return (
        Q(assigned_students=user)
        | (
            Q(assigned_students__isnull=True)
            & (Q(student_group__students=user) | Q(student_group__isnull=True))
        )
    )


@login_required(login_url='my_login')
def test_list(request):
    now = timezone.now()
    completed_test_ids = StudentTestSubmission.objects.filter(
        student=request.user
    ).values_list('test_id', flat=True)
    tests = LanguageTest.objects.filter(
        is_active=True,
        is_published=True
    ).filter(
        _visible_to_student_q(request.user)
    ).filter(
        Q(available_from__isnull=True) | Q(available_from__lte=now)
    ).filter(
        Q(available_until__isnull=True) | Q(available_until__gte=now)
    ).exclude(id__in=completed_test_ids).distinct()

    tests = list(tests)
    for visible_test in tests:
        if not visible_test.time_limit_minutes:
            visible_test.time_limit_minutes = DEFAULT_TEST_TIME_LIMIT_MINUTES

    context = {
        'tests': tests,
        'assessment_requests': AssessmentRequest.objects.filter(
            student=request.user
        ).select_related('fulfilled_test').order_by('-created_at'),
    }
    return render(request, 'student/test_list.html', context)


@login_required(login_url='my_login')
def take_test(request, test_id):
        now = timezone.now()
        existing_submission = StudentTestSubmission.objects.filter(
            student=request.user, test_id=test_id
        ).first()
        if existing_submission:
            return redirect('test_result', submission_id=existing_submission.pk)

        test = get_object_or_404(

        LanguageTest.objects.filter(
            _visible_to_student_q(request.user)
        ).filter(
            Q(available_from__isnull=True) |
            Q(available_from__lte=now)
        ).filter(
            Q(available_until__isnull=True) |
            Q(available_until__gte=now)
        ).distinct(),
        id=test_id,
        is_active=True,
        is_published=True
    )

        questions = TestQuestion.objects.filter(
                test=test
        ).order_by('order')
        attempt = None
        effective_time_limit = test.time_limit_minutes or DEFAULT_TEST_TIME_LIMIT_MINUTES
        if effective_time_limit:
            with transaction.atomic():
                attempt, created = TimedTestAttempt.objects.get_or_create(
                    student=request.user, test=test,
                    defaults={'deadline': timezone.now() + timedelta(minutes=effective_time_limit)}
                )
            if attempt.completed_at:
                submission = StudentTestSubmission.objects.filter(student=request.user, test=test).first()
                if submission:
                    return redirect('test_result', submission_id=submission.pk)
                return redirect('student_test_results')
            if timezone.now() >= attempt.deadline:
                submission = finalize_attempt(attempt.pk, auto=True)
                if request.method == 'POST' and request.POST.get('draft_save') == '1':
                    return JsonResponse({'saved': False, 'expired': True}, status=409)
                if request.method == 'POST' and request.POST.get('recording_save') == '1':
                    return JsonResponse({'saved': False, 'expired': True}, status=409)
                if submission:
                    return redirect('test_result', submission_id=submission.pk)
                return redirect('student_test_results')
            if request.method == 'POST' and request.POST.get('draft_save') == '1':
                with transaction.atomic():
                    locked = TimedTestAttempt.objects.select_for_update().get(pk=attempt.pk)
                    if locked.completed_at or timezone.now() >= locked.deadline:
                        return JsonResponse({'saved': False, 'expired': True}, status=409)
                    answers = dict(locked.draft_answers or {})
                    for question in questions:
                        key = f'answer_{question.id}'
                        if key in request.POST:
                            answers[key] = request.POST[key]
                    locked.draft_answers = answers
                    locked.save(update_fields=['draft_answers'])
                    attempt = locked
                return JsonResponse({'saved': True})
            if request.method == 'POST' and request.POST.get('recording_save') == '1':
                if timezone.now() >= attempt.deadline:
                    return JsonResponse({'saved': False, 'expired': True}, status=409)
                question = questions.filter(pk=request.POST.get('question_id'), question_type__in=['speak_read','speaking_answer']).first()
                recording = request.FILES.get('recording')
                if not question or not recording:
                    return JsonResponse({'saved': False, 'error': 'Missing question or recording'}, status=400)
                StudentSpeakingAnswer.objects.update_or_create(
                    student=request.user, question=question, submission__isnull=True,
                    defaults={'audio_file': recording}
                )
                return JsonResponse({'saved': True})
            expired = timezone.now() >= attempt.deadline
        else:
            expired = False
        if request.method == 'POST':
            if attempt:
                with transaction.atomic():
                    locked = TimedTestAttempt.objects.select_for_update().get(pk=attempt.pk)
                    if locked.completed_at:
                        return redirect('student_test_results')
                    if timezone.now() < locked.deadline:
                        answers = dict(locked.draft_answers or {})
                        for question in questions:
                            key = f'answer_{question.id}'
                            if key in request.POST:
                                answers[key] = request.POST[key]
                        locked.draft_answers = answers
                        locked.save(update_fields=['draft_answers'])
                for question in questions:
                    if question.question_type in ('speak_read', 'speaking_answer'):
                        recording = request.FILES.get(f'recording_{question.id}')
                        if recording and timezone.now() < attempt.deadline:
                            StudentSpeakingAnswer.objects.update_or_create(
                                student=request.user, question=question, submission__isnull=True,
                                defaults={'audio_file': recording}
                            )
                submission = finalize_attempt(attempt.pk, auto=request.POST.get('auto_submit') == '1')
                if submission:
                    return redirect('test_result', submission_id=submission.pk)
                return redirect('student_test_results')
            submission = StudentTestSubmission.objects.create(
                student=request.user,
                test=test,
                listening_score=0
            )
            listening_score = 0
            listening_total = 0
            speaking_recordings = []
            for question in questions:
                    
                if question.question_type in [
                    'listen_mc',
                     'listen_text'
                ]:
                    listening_total += question.points
                    student_answer = (
                        (attempt.draft_answers or {}).get(f'answer_{question.id}', '')
                        if attempt else request.POST.get(f'answer_{question.id}', '')
                    ).strip()
                    correct_answer = (
                            question.correct_answer or ''
                    ).strip()
                    is_correct = (
                            student_answer.casefold()
                            == correct_answer.casefold()
                    )
                    earned_score = (
                            question.points if is_correct else 0
                    )
                    listening_score += earned_score
                    StudentListeningAnswer.objects.create(
                            submission=submission,
                            question=question,
                            answer=student_answer,
                            is_correct=is_correct,
                            score=earned_score
                    )
                    # -------------------------
                    # SPEAKING QUESTIONS
                    # -------------------------
                elif question.question_type in [
                    'speak_read',
                    'speaking_answer'
                ]:
                    recording = None if expired else request.FILES.get(
                            f'recording_{question.id}'
                    )
                    if recording:
                        StudentSpeakingAnswer.objects.create(
                            submission=submission,
                                student=request.user,
                                question=question,
                                audio_file=recording
                        )
                        speaking_recordings.append(
                                (question, recording)
                        )
            submission.listening_score = listening_score
            submission.save(
                    update_fields=['listening_score']
            )
            # Manager tests: alert the PandaSpeak managers that the
            # speaking part is ready to score (no-op for other tests).
            notify_managers_speaking_submission(submission)
                # -------------------------
                # EMAIL SPEAKING RECORDINGS
                # -------------------------
            if speaking_recordings:
                teacher = test.teacher
                student_name = request.user.get_full_name()
                if not student_name:
                    student_name = request.user.email
                email = EmailMessage(
                    subject=f'PandaSpeak Test Submission - {test.title}',
                    body=f"""
                    Student: {student_name}
                    Student Email: {request.user.email}
                    Test: {test.title}
                    Listening Score:
                    {listening_score} / {listening_total}
                    The student's speaking recordings are attached.
                    Please review and grade the speaking portion.
                    """,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[teacher.email],
                )
                for question, recording in speaking_recordings:
                    recording.seek(0)
                    email.attach(
                            f'question_{question.order}_{recording.name}',
                            recording.read(),
                            recording.content_type
                    )
                email.send(fail_silently=False)
                    # Mark speaking answers as emailed
                StudentSpeakingAnswer.objects.filter(
                        student=request.user,
                        question__test=test,
                        email_sent=False
                ).update(
                        email_sent=True
                )
            else:
                teacher = test.teacher
                student_name = request.user.get_full_name() or request.user.email
                send_mail(
                    subject=f"PandaSpeak Test Submission - {test.title}",
                    message=(
                        f"Student: {student_name}\n"
                        f"Student Email: {request.user.email}\n"
                        f"Test: {test.title}\n"
                        f"Listening Score: {listening_score} / {listening_total}\n\n"
                        f"The student has completed the test.\n"
                        f"Please log in to PandaSpeak to review the result.\n\n"
                        f"Best regards,\n"
                        f"PandaSpeak Support Team"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[teacher.email],
                    fail_silently=False
                )

            teacher = test.teacher
            Notification.objects.create(
                user=teacher,
                title="New Test Submission",
                message=f"{request.user.get_full_name() or request.user.email} submitted {test.title}.",
                link=reverse('teacher_student_test_results'),
            )
            return redirect(
                'test_result',
                submission_id=submission.id
            )
        return render(
                request,
                'student/take_test.html',
                {
                    'test': test,
                    'questions': questions,
                    'timed_attempt': attempt,
                    'saved_answers': attempt.draft_answers if attempt else {},
                }
        )





@login_required(login_url='my_login')
def submit_speaking_answer(request, question_id):
    if request.method != 'POST':
        return JsonResponse({
            'success': False,
            'message': 'Invalid request method.'
        }, status=400)
    question = get_object_or_404(TestQuestion, id=question_id)
    if question.question_type not in [
        'speak_read',
        'speaking_answer'
    ]:
        return JsonResponse({
            'success': False,
            'message': 'This is not a speaking question.'
        }, status=400)
    audio_file = request.FILES.get('audio_file')
    if not audio_file:
        return JsonResponse({
            'success': False,
            'message': 'No recording uploaded.'
        }, status=400)
    
    submission = get_object_or_404(
        StudentTestSubmission,
        student=request.user,
        test=question.test
    )

    answer = StudentSpeakingAnswer.objects.create(
        submission=submission,
        student=request.user,
        question=question,
        audio_file=audio_file
    )
    try:
        student_name = request.user.get_full_name()
        if not student_name:
            student_name = request.user.username
        subject = (
            f'PandaSpeak Speaking Test - '
            f'{question.test.title} - '
            f'{student_name}'
        )
        message = f"""
        A student submitted a PandaSpeak speaking test recording.
        Student: {student_name}
        Username: {request.user.username}
        Test: {question.test.title}
        Question: {question.order}

        Question: {question.prompt}
        Submitted: {answer.submitted_at}

        The student's audio recording is attached to this email.
        """
        email = EmailMessage(
            subject=subject,
            body=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[teacher_email],
        )
        email.attach(
            answer.audio_file.name,
            answer.audio_file.read(),
            audio_file.content_type
        )
        email.send(fail_silently=False)
        answer.email_sent = True
        answer.email_sent_at = timezone.now()
        answer.save(
            update_fields=[
                'email_sent',
                'email_sent_at'
            ]
        )
        return JsonResponse({
            'success': True,
            'message': 'Your recording has been submitted successfully.'
        })
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'An error occurred while sending the email: {str(e)}'
        }, status=500)




@login_required(login_url='my_login')
def test_result(request, submission_id):
    submission = get_object_or_404(
        StudentTestSubmission,
        id=submission_id,
        student=request.user
    )
    test = submission.test
    listening_total = TestQuestion.objects.filter(
        test=test,
        question_type__in=['listen_mc', 'listen_text']
    ).aggregate(
        total=Sum('points')
    )['total'] or 0

    has_speaking = TestQuestion.objects.filter(
        test=test,
        question_type__in=['speak_read', 'speaking_answer']
    ).exists()
    speaking_answers = submission.speaking_answers.select_related(
        'question'
    ).order_by('question__order')
    context = {
        'test': submission.test,
        'submission': submission,
        'listening_total': listening_total,
        'has_speaking': has_speaking,
        'listening_score': submission.listening_score,
        'speaking_answers': speaking_answers,
    }
    return render(request, 'student/test_result.html', context)


@login_required(login_url='my_login')
def student_test_results(request):
    results = StudentTestSubmission.objects.filter(
        student=request.user
    ).select_related('test').order_by('-submitted_at')[:10]
    for result in results:
        result.has_speaking = TestQuestion.objects.filter(
            test=result.test,
            question_type__in=['speak_read', 'speaking_answer']
        ).exists()
    return render(request, 'student/student_test_results.html', {'results': results})






@login_required(login_url='my_login')
def take_learning_survey(request, survey_id):

    survey = get_object_or_404(
    LearningSurvey,
    id=survey_id,
    is_active=True
    )
    # Prevent access to expired surveys
    if (
        not survey.published_at
        or timezone.now() >= survey.published_at + timedelta(days=survey.availability_days)
    ):
        messages.warning(
            request,
            "This survey is no longer available."
        )
        return redirect("student_survey_list")
        
    # Prevent duplicate submission
    if SurveyResponse.objects.filter(
        survey=survey,
        student=request.user
        ).exists():
        messages.info(
        request,
        "You have already completed this survey."
        )
        return redirect("student_survey_list")

    # The system renewal survey is invitation-only: only a student with a
    # pending 7-days-before-period-end invite may open or submit it.
    renewal_invite = None
    if survey.is_system_renewal:
        renewal_invite = RenewalSurveyInvite.objects.filter(
            user=request.user,
            completed_at__isnull=True,
        ).order_by('-sent_at').first()
        if renewal_invite is None:
            messages.warning(
                request,
                "This survey is not available to you."
            )
            return redirect("student_survey_list")

    questions = survey.questions.all().order_by("order")

    if request.method == "POST":
        response = SurveyResponse.objects.create(
        survey=survey,
        student=request.user
        )

        for question in questions:
            answer_value = request.POST.get(
            f"question_{question.id}"
            )
            SurveyAnswer.objects.create(
            response=response,
            question=question,
            answer=answer_value
            )
        if survey.is_system_renewal:
            # Renewal survey answers go to the PandaSpeak managers, not
            # to a teacher: stamp the invite complete and notify them.
            if renewal_invite is not None:
                renewal_invite.completed_at = timezone.now()
                renewal_invite.save(update_fields=['completed_at'])
            notify_managers_renewal_survey_response(request.user, response)
            messages.success(
                request,
                "Thank you. Your survey has been submitted successfully."
                )
            return redirect("student_survey_list")
        teacher = survey.teacher
        if teacher.email:
            send_mail(
                    subject=f"New Survey Response: {survey.title}",
                    message=(
                        f"{request.user.get_full_name() or request.user.username} "
                        f"has completed the survey '{survey.title}'."
                        f"\n\nPlease log in to the PandaSpeak platform to review the responses.\n\n"
                        f"Best regards,"
                        f"\nPandaSpeak Support Team"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[teacher.email],
                    fail_silently=False,
                )
            Notification.objects.create(
                user=survey.teacher,
                title="New Survey Response",
                message=f"{request.user.get_full_name() or request.user.email} submitted {survey.title}.",
                link=reverse('survey_responses', args=[survey.id]),
            )
        messages.success(
            request,
            "Thank you. Your survey has been submitted successfully."
            )
        return redirect("student_survey_list")
    return render(
        request,
        "student/take_learning_survey.html",
        {
        "survey": survey,
        "questions": questions,
        }
        )




@login_required(login_url='my_login')
def student_survey_list(request):
    now = timezone.now()
    available_surveys = LearningSurvey.objects.filter(
        is_active=True,
        published_at__isnull=False
    ).exclude(
        # The system renewal survey is invitation-only (handled below).
        is_system_renewal=True
    ).exclude(
        responses__student=request.user
    ).distinct().order_by('-created_at')
    available_surveys = [
        survey for survey in available_surveys
        if now < survey.published_at + timedelta(days=survey.availability_days)
    ][:5]

    # Invitation-only renewal survey: shown first, only to a student with
    # a pending invite who has not answered yet.
    pending_invite = RenewalSurveyInvite.objects.filter(
        user=request.user,
        completed_at__isnull=True,
    ).order_by('-sent_at').first()
    if pending_invite is not None:
        renewal_survey = LearningSurvey.objects.filter(
            is_system_renewal=True,
            is_active=True,
        ).order_by('id').first()
        if renewal_survey is not None and not SurveyResponse.objects.filter(
            survey=renewal_survey,
            student=request.user,
        ).exists():
            available_surveys = [renewal_survey] + available_surveys

    return render(
        request,
        'student/student_survey_list.html',
        {
            'available_surveys': available_surveys
        }
    )


@login_required(login_url='my_login')
@subscription_required
def change_learning_level(request):
    if request.method == 'POST':
        level = request.POST.get('learning_level')
        valid_levels = ['level1', 'level2', 'level3']
        if level in valid_levels:
            request.user.learning_level = level
            request.user.save(update_fields=['learning_level'])
            messages.success(
                request,
                'Your learning level has been updated.'
            )
    return redirect('access_learning_materials')



@login_required(login_url='my_login')
@subscription_required
def toggle_favorite(request, item_type, item_id):
    if request.method != 'POST':
        return redirect('access_learning_materials')

    if item_type == 'vocabulary':
        item = get_object_or_404(Vocabulary, id=item_id)
        favorite, created = Favorite.objects.get_or_create(
            student=request.user,
            vocabulary=item
        )
    elif item_type == 'sentence':
        item = get_object_or_404(Sentence, id=item_id)
        favorite, created = Favorite.objects.get_or_create(
            student=request.user,
            sentence=item
        )
    elif item_type == 'idiom':
        item = get_object_or_404(Idiom, id=item_id)
        favorite, created = Favorite.objects.get_or_create(
            student=request.user,
            idiom=item
        )
    else:
        return redirect('access_learning_materials')
    if not created:
        favorite.delete()
    return redirect(request.META.get('HTTP_REFERER', 'access_learning_materials'))


@login_required(login_url='my_login')
@subscription_required
def my_review(request):
    favorites = Favorite.objects.filter(
        student=request.user
    ).select_related(
        'vocabulary',
        'vocabulary__category',
        'sentence',
        'sentence__category',
        'idiom',
        'idiom__category',
    ).order_by('-created_at')
    vocabulary_favorites = [
        favorite for favorite in favorites
        if favorite.vocabulary
    ]
    sentence_favorites = [
        favorite for favorite in favorites
        if favorite.sentence
    ]
    idiom_favorites = [
        favorite for favorite in favorites
        if favorite.idiom
    ]
    learned_vocabulary_ids = set(
        LearnedItem.objects.filter(
        student=request.user,
        vocabulary__isnull=False
        ).values_list('vocabulary_id', flat=True)
    )
    learned_sentence_ids = set(
        LearnedItem.objects.filter(
            student=request.user,
            sentence__isnull=False
        ).values_list('sentence_id', flat=True)
    )
    learned_idiom_ids = set(
        LearnedItem.objects.filter(
            student=request.user,
            idiom__isnull=False
        ).values_list('idiom_id', flat=True)
    )

    return render(request, 'student/my_review.html', {
        'vocabulary_favorites': vocabulary_favorites,
        'sentence_favorites': sentence_favorites,
        'idiom_favorites': idiom_favorites,
        'learned_vocabulary_ids': learned_vocabulary_ids,
        'learned_sentence_ids': learned_sentence_ids,
        'learned_idiom_ids': learned_idiom_ids,
    })



@login_required(login_url='my_login')
@subscription_required
def toggle_learned(request, item_type, item_id):
    if request.method != 'POST':
        return redirect('access_learning_materials')
    if item_type == 'vocabulary':
        item = get_object_or_404(Vocabulary, id=item_id)
        learned, created = LearnedItem.objects.get_or_create(
            student=request.user,
            vocabulary=item
        )
    elif item_type == 'sentence':
        item = get_object_or_404(Sentence, id=item_id)
        learned, created = LearnedItem.objects.get_or_create(
            student=request.user,
            sentence=item
        )
    elif item_type == 'idiom':
        item = get_object_or_404(Idiom, id=item_id)
        learned, created = LearnedItem.objects.get_or_create(
            student=request.user,
            idiom=item
        )
    else:
        return redirect('access_learning_materials')
    if not created:
        learned.delete()
    return redirect(
        request.META.get(
            'HTTP_REFERER',
            'access_learning_materials'
        )
    )



@login_required(login_url='my_login')
@subscription_required
def learned_items(request):
    learned_vocabularies = LearnedItem.objects.filter(
        student=request.user,
        vocabulary__isnull=False
    ).select_related('vocabulary')
    learned_sentences = LearnedItem.objects.filter(
        student=request.user,
        sentence__isnull=False
    ).select_related('sentence')
    learned_idioms = LearnedItem.objects.filter(
        student=request.user,
        idiom__isnull=False
    ).select_related('idiom')
    context = {
        'learned_vocabularies': learned_vocabularies,
        'learned_sentences': learned_sentences,
        'learned_idioms': learned_idioms,
    }
    return render(request, 'student/learned_items.html', context)