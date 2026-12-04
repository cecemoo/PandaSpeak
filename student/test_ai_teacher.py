"""Tests for the Panda AI Teacher video class (Cece, 2026-12-04).

Covers page gating, the system-generated default class, topic listing,
item selection respecting group visibility, quiz data matching the
taught items, and the generate-once cache behaviour. Real TTS/ffmpeg
generation is stubbed out via a fake ``start_generation``; the real
pipeline is exercised separately in a manual end-to-end run.
"""
import os
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from account.models import CustomUser
from course.models import StudentGroup
from subscription.models import Subscription
from teacher.models import (
    Idiom, IdiomCategory, Sentence, SentenceCategory, Vocabulary,
    VocabularyCategory,
)

from . import ai_teacher, ai_teacher_views
from .models import AITeacherClass

TODAY = date(2026, 12, 4)
MEDIA_TMP = tempfile.mkdtemp(prefix='ai-teacher-test-media-')


def _subscriber(email, level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Sam',
        last_name='Student')
    user.learning_level = level
    user.save()
    Subscription.objects.create(
        user=user, subscription_plan='Base',
        subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _seed_materials(owner):
    vcat = VocabularyCategory.objects.create(category_name='Food and Dining')
    words = [
        ('吃', 'chī', 'to eat'),
        ('吃飯', 'chī fàn', 'to eat a meal'),
        ('餐廳', 'cān tīng', 'restaurant'),
        ('餓', 'è', 'hungry'),
        ('食物', 'shí wù', 'food'),
        ('好吃', 'hǎo chī', 'delicious'),
    ]
    for word, pinyin, english in words:
        Vocabulary.objects.create(
            word=word, pinyin=pinyin, english_translation=english,
            meaning=english, example_sentence='我喜歡{}。'.format(word),
            example_pinyin='Wǒ xǐhuān.', example_translation='I like it.',
            category=vcat, subcategory='Eating & Appetite', level='level1')
    # A group-restricted word in the same topic: invisible to outsiders.
    group = StudentGroup.objects.create(name='Teacher Group', teacher=owner)
    Vocabulary.objects.create(
        word='廚房', pinyin='chú fáng', english_translation='kitchen',
        meaning='kitchen', category=vcat, subcategory='Eating & Appetite',
        level='level1', visibility='groups')
    hidden = Vocabulary.objects.get(word='廚房')
    hidden.allowed_groups.add(group)

    scat = SentenceCategory.objects.create(category_name='Daily Life')
    for text, pinyin, translation in [
        ('你好嗎？', 'Nǐ hǎo ma?', 'How are you?'),
        ('我很好。', 'Wǒ hěn hǎo.', 'I am very well.'),
        ('謝謝你。', 'Xièxie nǐ.', 'Thank you.'),
        ('再見。', 'Zàijiàn.', 'Goodbye.'),
    ]:
        Sentence.objects.create(
            text=text, pinyin=pinyin, translation=translation,
            category=scat, subcategory='Greetings', level='level1')

    icat = IdiomCategory.objects.create(category_name='Friendship')
    for idiom, pinyin, english in [
        ('情同手足', 'qíng tóng shǒu zú', 'as close as brothers'),
        ('莫逆之交', 'mò nì zhī jiāo', 'friends with no barriers between them'),
        ('風雨同舟', 'fēng yǔ tóng zhōu', 'to stand together through hardships'),
        ('推心置腹', 'tuī xīn zhì fù', 'to treat someone with complete sincerity'),
    ]:
        Idiom.objects.create(
            idiom=idiom, pinyin=pinyin, english_translation=english,
            meaning=english, example_sentence='我們是好朋友。',
            example_pinyin='Wǒmen shì hǎo péngyou.',
            example_translation='We are good friends.',
            category=icat, subcategory='Friends', level='level1')
    return vcat


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='teacher@example.com', password='<redacted>')
        cls.user = _subscriber('learner@example.com')
        cls.vcat = _seed_materials(cls.teacher)

    def test_topic_options_count_only_visible_items(self):
        topics = ai_teacher.topic_options(self.user, 'level1', 'words')
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]['label'], 'Food and Dining · Eating & Appetite')
        # 6 visible words; the group-restricted 廚房 is not counted.
        self.assertEqual(topics[0]['count'], 6)

    def test_topic_options_for_each_type(self):
        self.assertEqual(len(ai_teacher.topic_options(self.user, 'level1', 'sentences')), 1)
        self.assertEqual(len(ai_teacher.topic_options(self.user, 'level1', 'expressions')), 1)

    def test_small_topic_not_offered(self):
        tiny = VocabularyCategory.objects.create(category_name='Tiny')
        for i in range(2):
            Vocabulary.objects.create(
                word='小{}'.format(i), pinyin='xiǎo', english_translation='small',
                meaning='small', category=tiny, subcategory='Bits', level='level1')
        labels = [t['label'] for t in ai_teacher.topic_options(self.user, 'level1', 'words')]
        self.assertNotIn('Tiny · Bits', labels)

    def test_item_selection_never_includes_restricted_items(self):
        for offset in range(30):
            day = TODAY + timedelta(days=offset)
            items = ai_teacher.select_items(
                self.user, 'level1', 'words', self.vcat.id,
                'Eating & Appetite', day)
            self.assertEqual(len(items), 4)
            self.assertNotIn('廚房', [i.word for i in items])

    def test_item_selection_is_stable_within_a_day(self):
        first = ai_teacher.select_items(
            self.user, 'level1', 'words', self.vcat.id, 'Eating & Appetite', TODAY)
        second = ai_teacher.select_items(
            self.user, 'level1', 'words', self.vcat.id, 'Eating & Appetite', TODAY)
        self.assertEqual([i.pk for i in first], [i.pk for i in second])

    def test_default_selection_is_deterministic(self):
        one = ai_teacher.default_selection(self.user, TODAY)
        two = ai_teacher.default_selection(self.user, TODAY)
        self.assertIsNotNone(one)
        self.assertEqual(one['level'], 'level1')
        self.assertEqual(one['content_type'], two['content_type'])
        self.assertEqual(one['topic']['key'], two['topic']['key'])

    def test_quiz_is_built_only_from_taught_items(self):
        items = ai_teacher.select_items(
            self.user, 'level1', 'words', self.vcat.id, 'Eating & Appetite', TODAY)
        topic = ai_teacher.topic_options(self.user, 'level1', 'words')[0]
        snapshot = ai_teacher.build_snapshot(items, 'words', topic, TODAY)
        self.assertEqual(len(snapshot['items']), 4)
        self.assertGreaterEqual(len(snapshot['quiz']), 3)
        taught_texts = {i['text'] for i in snapshot['items']}
        taught_english = {i['english'] for i in snapshot['items']}
        taught_pinyin = {i['pinyin'] for i in snapshot['items']}
        for question in snapshot['quiz']:
            answer = question['options'][question['answer']]
            self.assertIn(answer, taught_texts | taught_english | taught_pinyin |
                          {i['bopomofo'] for i in snapshot['items']})
        # Narration: intro + one line per item + quiz line.
        self.assertEqual(len(snapshot['narration']), 1 + 4 + 1)
        self.assertIn('熊貓老師', snapshot['narration'][0])


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='teacher2@example.com', password='<redacted>')
        cls.user = _subscriber('learner2@example.com')
        cls.vcat = _seed_materials(cls.teacher)
        cls.plain = CustomUser.objects.create_user(
            email='plain@example.com', password='<redacted>')

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_non_subscriber_is_sent_to_plans(self):
        self.client.force_login(self.plain)
        response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response.url)

    def test_dashboard_card_links_to_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('student_dashboard'))
        content = response.content.decode()
        self.assertIn('Panda AI Teacher', content)
        self.assertLess(content.index('Panda AI Teacher'),
                        content.index('Learning Materials'))

    def test_preparing_state_when_generation_pending(self):
        self.client.force_login(self.user)
        with mock.patch.object(ai_teacher_views, 'start_generation', lambda record: None):
            response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your teacher is preparing the class')
        self.assertEqual(AITeacherClass.objects.count(), 1)

    def test_generation_runs_once_and_result_is_cached(self):
        self.client.force_login(self.user)
        calls = []

        def fake_start(record):
            calls.append(record.pk)
            record.status = 'ready'
            record.video_path = 'ai_teacher/fake.mp4'
            record.duration_seconds = 60.0
            record.save()
            folder = os.path.join(settings.MEDIA_ROOT, 'ai_teacher')
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, 'fake.mp4'), 'wb') as fh:
                fh.write(b'fake-mp4-bytes')

        with mock.patch.object(ai_teacher_views, 'start_generation', fake_start):
            first = self.client.get(reverse('ai_teacher'))
            second = self.client.get(reverse('ai_teacher'))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(calls), 1)
        self.assertEqual(AITeacherClass.objects.count(), 1)
        record = AITeacherClass.objects.get()
        self.assertContains(second, 'ait-video')
        self.assertContains(second, 'Show the quiz')

        status = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertEqual(status.json()['status'], 'ready')
        video = self.client.get(reverse('ai_teacher_video', args=[record.pk]))
        self.assertEqual(video.status_code, 200)
        self.assertEqual(b''.join(video.streaming_content), b'fake-mp4-bytes')

    def test_explicit_choices_build_that_class(self):
        self.client.force_login(self.user)
        topic = ai_teacher.topic_options(self.user, 'level1', 'expressions')[0]
        with mock.patch.object(ai_teacher_views, 'start_generation', lambda record: None):
            response = self.client.get(reverse('ai_teacher'), {
                'level': 'level1', 'type': 'expressions', 'topic': topic['key'],
            })
        self.assertEqual(response.status_code, 200)
        record = AITeacherClass.objects.get()
        self.assertEqual(record.content_type, 'expressions')
        self.assertEqual(record.topic_label, 'Friendship · Friends')
        self.assertEqual(len(record.snapshot['items']), 4)
