"""Tests for the Panda Teacher no-repeat feature (Cece, 2026-12-04).

Covers the "I've got this — don't repeat this content" button:
per-student learned-item records, exclusion of learned items from
both student-chosen and system-default class selection, preference
for not-yet-viewed items, and the exhausted-topic / all-learned
page states.
"""
import os
import uuid
from unittest import mock

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser
from teacher.models import Vocabulary

from . import ai_teacher, ai_teacher_views
from .models import (
    AITeacherClass, AITeacherCompletion, AITeacherLearnedItem,
)
from .test_ai_teacher import MEDIA_TMP, TODAY, _seed_materials, _subscriber


def _ready_record(user, content_type='words'):
    """A ready class record teaching the topic's first window of items."""
    topic = ai_teacher.topic_options(user, 'level1', content_type)[0]
    items = ai_teacher.select_items(
        user, 'level1', content_type, topic['category_id'],
        topic['subcategory'], TODAY)
    snapshot = ai_teacher.build_snapshot(items, content_type, topic, TODAY)
    record = AITeacherClass.objects.create(
        cache_key='no-repeat-{}'.format(uuid.uuid4().hex),
        class_date=TODAY, level='level1', content_type=content_type,
        category_id=topic['category_id'], category_name=topic['category_name'],
        subcategory=topic['subcategory'], topic_label=topic['label'],
        status='ready', snapshot=snapshot)
    return record, [item['id'] for item in snapshot['items']]


def _mark_learned(user, content_type, item_ids):
    for item_id in item_ids:
        AITeacherLearnedItem.objects.create(
            student=user, item_type=content_type, item_id=item_id)


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class MarkLearnedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='nr-teacher@example.com', password='<redacted>')
        cls.user = _subscriber('nr-learner@example.com')
        cls.vcat = _seed_materials(cls.teacher)
        cls.plain = CustomUser.objects.create_user(
            email='nr-plain@example.com', password='<redacted>')

    def setUp(self):
        self.record, self.item_ids = _ready_record(self.user)
        self.url = reverse('ai_teacher_mark_learned', args=[self.record.pk])

    def test_marks_every_taught_item_and_the_completion(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('learned=1', response.url)
        learned = AITeacherLearnedItem.objects.filter(student=self.user)
        self.assertEqual(learned.count(), len(self.item_ids))
        self.assertEqual(
            set(learned.values_list('item_id', flat=True)), set(self.item_ids))
        self.assertTrue(learned.filter(item_type='words').exists())
        # "I've got this" also records the class completion (the
        # signal the Weekly Adventure mission counts).
        self.assertTrue(AITeacherCompletion.objects.filter(
            student=self.user, class_record=self.record).exists())

    def test_marking_is_idempotent(self):
        self.client.force_login(self.user)
        self.client.post(self.url)
        self.client.post(self.url)
        self.assertEqual(
            AITeacherLearnedItem.objects.filter(student=self.user).count(),
            len(self.item_ids))
        self.assertEqual(AITeacherCompletion.objects.filter(
            student=self.user, class_record=self.record).count(), 1)

    def test_marking_requires_login(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)
        self.assertEqual(AITeacherLearnedItem.objects.count(), 0)

    def test_marking_requires_subscription(self):
        self.client.force_login(self.plain)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response.url)
        self.assertEqual(AITeacherLearnedItem.objects.count(), 0)

    def test_marking_rejects_get_and_unready_class(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.record.status = 'generating'
        self.record.save()
        self.assertEqual(self.client.post(self.url).status_code, 404)


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class LearnedSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='nr2-teacher@example.com', password='<redacted>')
        cls.user = _subscriber('nr2-learner@example.com')
        cls.vcat = _seed_materials(cls.teacher)

    def _word_ids(self):
        return list(Vocabulary.objects.filter(
            visibility='all').order_by('id').values_list('id', flat=True))

    def _select_words(self):
        topic = ai_teacher.topic_options(self.user, 'level1', 'words')[0]
        return ai_teacher.select_items(
            self.user, 'level1', 'words', topic['category_id'],
            topic['subcategory'], TODAY)

    def test_chosen_topic_excludes_learned_items(self):
        word_ids = self._word_ids()
        _mark_learned(self.user, 'words', word_ids[:4])
        items = self._select_words()
        self.assertEqual([item.pk for item in items], word_ids[4:])

    def test_chosen_topic_all_learned_returns_nothing(self):
        _mark_learned(self.user, 'words', self._word_ids())
        self.assertEqual(self._select_words(), [])

    def test_default_selection_skips_fully_learned_topics(self):
        # Learn every word: the default class must move on to another
        # content type whose items are unlearned.
        _mark_learned(self.user, 'words', self._word_ids())
        selection = ai_teacher.default_selection(self.user, TODAY)
        self.assertIsNotNone(selection)
        self.assertNotEqual(selection['content_type'], 'words')
        items = ai_teacher.select_items(
            self.user, selection['level'], selection['content_type'],
            selection['topic']['category_id'],
            selection['topic']['subcategory'], TODAY)
        self.assertTrue(items)

    def test_default_selection_none_when_everything_learned(self):
        from teacher.models import Idiom, Sentence
        _mark_learned(self.user, 'words', self._word_ids())
        _mark_learned(self.user, 'sentences', list(
            Sentence.objects.values_list('id', flat=True)))
        _mark_learned(self.user, 'expressions', list(
            Idiom.objects.values_list('id', flat=True)))
        self.assertIsNone(ai_teacher.default_selection(self.user, TODAY))

    def test_unviewed_items_are_preferred(self):
        # The student finished a class teaching the first two words;
        # with 4 unseen words left, the next class is all unseen.
        word_ids = self._word_ids()
        topic = ai_teacher.topic_options(self.user, 'level1', 'words')[0]
        taught = list(Vocabulary.objects.filter(
            pk__in=word_ids[:2]).order_by('id'))
        snapshot = ai_teacher.build_snapshot(taught, 'words', topic, TODAY)
        record = AITeacherClass.objects.create(
            cache_key='no-repeat-{}'.format(uuid.uuid4().hex),
            class_date=TODAY, level='level1',
            content_type='words', category_id=topic['category_id'],
            category_name=topic['category_name'],
            subcategory=topic['subcategory'], topic_label=topic['label'],
            status='ready', snapshot=snapshot)
        AITeacherCompletion.objects.create(
            student=self.user, class_record=record)
        items = self._select_words()
        self.assertEqual(len(items), 4)
        self.assertFalse({item.pk for item in items} & set(word_ids[:2]))


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class LearnedPageStateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='nr3-teacher@example.com', password='<redacted>')
        cls.user = _subscriber('nr3-learner@example.com')
        cls.vcat = _seed_materials(cls.teacher)

    def _fake_start(self, record):
        record.status = 'ready'
        record.video_path = 'ai_teacher/fake.mp4'
        record.save()
        folder = os.path.join(settings.MEDIA_ROOT, 'ai_teacher')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'fake.mp4'), 'wb') as fh:
            fh.write(b'fake-mp4-bytes')

    def test_button_renders_on_ready_class_page(self):
        self.client.force_login(self.user)
        with mock.patch.object(ai_teacher_views, 'start_generation',
                               self._fake_start):
            response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 200)
        record = response.context['record']
        self.assertEqual(record.status, 'ready')
        self.assertContains(response, "I've got this")
        self.assertContains(
            response, reverse('ai_teacher_mark_learned', args=[record.pk]))

    def test_exhausted_topic_page_explains_instead_of_repeating(self):
        word_ids = list(Vocabulary.objects.filter(
            visibility='all').order_by('id').values_list('id', flat=True))
        _mark_learned(self.user, 'words', word_ids)
        topic = ai_teacher.topic_options(self.user, 'level1', 'words')[0]
        self.client.force_login(self.user)
        response = self.client.get(reverse('ai_teacher'), {
            'level': 'level1', 'type': 'words', 'topic': topic['key']})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You've learned everything in this topic")
        self.assertIsNone(response.context['record'])

    def test_all_learned_page_state(self):
        from teacher.models import Idiom, Sentence
        _mark_learned(self.user, 'words', list(Vocabulary.objects.filter(
            visibility='all').values_list('id', flat=True)))
        _mark_learned(self.user, 'sentences', list(
            Sentence.objects.values_list('id', flat=True)))
        _mark_learned(self.user, 'expressions', list(
            Idiom.objects.values_list('id', flat=True)))
        self.client.force_login(self.user)
        response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "You've learned everything available right now")

    def test_next_class_after_marking_teaches_new_items(self):
        # Pin the words topic (6 words: first class teaches 4, the
        # next class must teach the remaining 2, never a repeat).
        topic = ai_teacher.topic_options(self.user, 'level1', 'words')[0]
        self.client.force_login(self.user)
        with mock.patch.object(ai_teacher_views, 'start_generation',
                               self._fake_start):
            first = self.client.get(reverse('ai_teacher'), {
                'level': 'level1', 'type': 'words', 'topic': topic['key']})
            first_record = first.context['record']
            first_ids = {item['id'] for item in first_record.snapshot['items']}
            response = self.client.post(reverse(
                'ai_teacher_mark_learned', args=[first_record.pk]))
            self.assertEqual(response.status_code, 302)
            landing = self.client.get(response.url)
        self.assertEqual(landing.status_code, 200)
        self.assertContains(landing, 'Marked as learned')
        next_record = landing.context['record']
        self.assertIsNotNone(next_record)
        next_ids = {item['id'] for item in next_record.snapshot['items']}
        self.assertTrue(next_ids)
        self.assertFalse(next_ids & first_ids)
