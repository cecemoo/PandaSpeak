"""Tests for the Panda AI Teacher video class (Cece, 2026-12-04).

Covers page gating, the system-generated default class, topic listing,
item selection respecting group visibility, quiz data matching the
taught items, and the generate-once cache behaviour. Real TTS/ffmpeg
generation is stubbed out via a fake ``start_generation``; the real
pipeline is exercised separately in a manual end-to-end run.
"""
import os
import tempfile
import time
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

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
        self.assertIn('Panda Teacher', content)
        self.assertNotIn('Panda AI Teacher', content)
        self.assertLess(content.index('Panda Teacher'),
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


def _write_fake_audio(lines, paths, deadline=None):
    for path in paths:
        with open(path, 'wb') as fh:
            fh.write(b'fake-mp3')


class AITeacherTimeoutTests(TestCase):
    """Hard timeouts and backend fallback in the TTS layer (the
    2026-12-04 stuck-on-'preparing' fix)."""

    def test_run_with_timeout_returns_value(self):
        self.assertEqual(ai_teacher._run_with_timeout(lambda: 42, 5, 'fast'), 42)

    def test_run_with_timeout_raises_on_stall(self):
        with self.assertRaises(TimeoutError):
            ai_teacher._run_with_timeout(lambda: time.sleep(2), 0.2, 'slow')

    def test_run_with_timeout_reraises_errors(self):
        def boom():
            raise ValueError('nope')
        with self.assertRaises(ValueError):
            ai_teacher._run_with_timeout(boom, 5, 'boom')

    def test_edge_timeout_falls_back_to_openai(self):
        # No API key -> edge-tts is primary; it times out (the stall
        # that stuck Cece's class), so the OpenAI backend must be used.
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(ai_teacher, '_edge_synthesize_sync',
                                  side_effect=TimeoutError('edge-tts stalled')), \
                mock.patch.object(ai_teacher, '_openai_synthesize',
                                  side_effect=_write_fake_audio):
            paths = ai_teacher.synthesize_lines(['你好。'], MEDIA_TMP)
        self.assertTrue(os.path.getsize(paths[0]) > 0)

    def test_openai_timeout_falls_back_to_edge(self):
        # Key configured -> OpenAI is primary; on its timeout the
        # edge-tts backend must take over.
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test'}), \
                mock.patch.object(ai_teacher, '_openai_synthesize',
                                  side_effect=TimeoutError('openai stalled')), \
                mock.patch.object(ai_teacher, '_edge_synthesize_sync',
                                  side_effect=_write_fake_audio):
            paths = ai_teacher.synthesize_lines(['你好。'], MEDIA_TMP)
        self.assertTrue(os.path.getsize(paths[0]) > 0)

    def test_openai_is_primary_when_key_configured(self):
        edge = mock.Mock(side_effect=AssertionError('edge must not run'))
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test'}), \
                mock.patch.object(ai_teacher, '_openai_synthesize',
                                  side_effect=_write_fake_audio), \
                mock.patch.object(ai_teacher, '_edge_synthesize_sync', edge):
            ai_teacher.synthesize_lines(['你好。'], MEDIA_TMP)
        edge.assert_not_called()

    def test_all_backends_failing_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(ai_teacher, '_edge_synthesize_sync',
                                  side_effect=TimeoutError('stalled')), \
                mock.patch.object(ai_teacher, '_openai_synthesize',
                                  side_effect=RuntimeError('no key')):
            with self.assertRaises(RuntimeError) as ctx:
                ai_teacher.synthesize_lines(['你好。'], MEDIA_TMP)
        self.assertIn('All TTS backends failed', str(ctx.exception))


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherGenerationTests(TestCase):
    """run_generation must record every failure on the row and never
    let a stale attempt overwrite a newer one."""

    def _record(self, cache_key, **overrides):
        defaults = dict(
            cache_key=cache_key, class_date=TODAY, level='level1',
            content_type='words', category_name='Food and Dining',
            subcategory='Eating & Appetite',
            topic_label='Food and Dining · Eating & Appetite',
            snapshot={'items': [], 'quiz': [], 'narration': ['你好。']},
            status='generating', attempts=1)
        defaults.update(overrides)
        return AITeacherClass.objects.create(**defaults)

    def test_exception_is_recorded_as_error(self):
        record = self._record('gen-error')
        with mock.patch.object(ai_teacher, 'generate_video',
                               side_effect=RuntimeError('ffmpeg exploded')):
            ai_teacher.run_generation(record.pk, 1)
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIn('ffmpeg exploded', record.error_message)

    def test_success_marks_ready(self):
        record = self._record('gen-ready')
        with mock.patch.object(ai_teacher, 'generate_video', return_value=60.0):
            ai_teacher.run_generation(record.pk, 1)
        record.refresh_from_db()
        self.assertEqual(record.status, 'ready')
        self.assertEqual(record.duration_seconds, 60.0)
        self.assertEqual(record.video_path, 'ai_teacher/gen-ready.mp4')
        self.assertEqual(record.error_message, '')

    def test_stale_attempt_cannot_overwrite_newer_attempt(self):
        record = self._record('gen-fenced', attempts=2)
        with mock.patch.object(ai_teacher, 'generate_video', return_value=60.0):
            ai_teacher.run_generation(record.pk, 1)  # attempt 1 is stale
        record.refresh_from_db()
        self.assertEqual(record.status, 'generating')
        self.assertEqual(record.attempts, 2)
        self.assertEqual(record.video_path, '')

    def test_missing_record_is_a_noop(self):
        self.assertIsNone(ai_teacher.run_generation(999999, 1))


class _FakeThread:
    instances = []

    def __init__(self, target=None, args=(), daemon=None):
        self.target = target
        self.args = args
        _FakeThread.instances.append(self)

    def start(self):
        pass


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherRecoveryTests(TestCase):
    """Stale 'generating' records: retried once via the status flow,
    then surfaced as an error with a Try again button."""

    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='teacher3@example.com', password='<redacted>')
        cls.user = _subscriber('learner3@example.com')
        _seed_materials(cls.teacher)

    def setUp(self):
        _FakeThread.instances = []
        self.client.force_login(self.user)

    def _make_record(self):
        with mock.patch.object(ai_teacher_views, 'start_generation', lambda record: None):
            self.client.get(reverse('ai_teacher'))
        return AITeacherClass.objects.get()

    def _age(self, record, **fields):
        fields.setdefault('updated_at', timezone.now() - timedelta(minutes=10))
        AITeacherClass.objects.filter(pk=record.pk).update(**fields)
        record.refresh_from_db()

    def _fake_threading(self):
        return mock.patch.object(
            ai_teacher_views, 'threading',
            SimpleNamespace(Thread=_FakeThread))

    def test_fresh_generating_record_is_not_reclaimed(self):
        record = self._make_record()
        self._age(record, status='generating', attempts=1,
                  updated_at=timezone.now())
        with self._fake_threading():
            response = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertEqual(response.json()['status'], 'generating')
        record.refresh_from_db()
        self.assertEqual(record.attempts, 1)
        self.assertEqual(_FakeThread.instances, [])

    def test_stale_generating_retries_once_then_errors(self):
        record = self._make_record()
        self._age(record, status='generating', attempts=1)
        # First stale check (via the status endpoint): one retry.
        with self._fake_threading():
            response = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertEqual(response.json()['status'], 'generating')
        record.refresh_from_db()
        self.assertEqual(record.attempts, 2)
        self.assertEqual(len(_FakeThread.instances), 1)
        self.assertEqual(_FakeThread.instances[0].args, (record.pk, 2))

        # The retry stalls too and goes stale: now it becomes an error.
        self._age(record)
        with self._fake_threading():
            response = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertEqual(response.json()['status'], 'error')
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIn('timed out', record.error_message)
        self.assertEqual(len(_FakeThread.instances), 1)  # no third attempt

        # The page shows the error state with a Try again button and
        # does not silently start another attempt.
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'Try again')
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertEqual(record.attempts, 2)

    def test_try_again_resets_attempts_and_regenerates(self):
        record = self._make_record()
        self._age(record, status='error', attempts=2,
                  error_message='Video generation timed out')
        with self._fake_threading():
            response = self.client.post(reverse('ai_teacher_retry', args=[record.pk]))
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.status, 'generating')
        self.assertEqual(record.attempts, 1)  # reset to 0, then claimed
        self.assertEqual(len(_FakeThread.instances), 1)


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherDiagnosticsTests(TestCase):
    """Staff-visible generation diagnostics (2026-12-04): the recorded
    error + environment preflight are shown to staff/superusers only,
    and every failed generation records WHAT in the environment is
    broken (ffmpeg, CJK font, media dir, TTS)."""

    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='teacher4@example.com', password='<redacted>')
        cls.user = _subscriber('learner4@example.com')
        cls.staff = _subscriber('boss@example.com')
        cls.staff.is_staff = True
        cls.staff.is_superuser = True
        cls.staff.save()
        cls.staff_only = _subscriber('staffonly@example.com')
        cls.staff_only.is_staff = True
        cls.staff_only.save()
        cls.super_only = _subscriber('superonly@example.com')
        cls.super_only.is_superuser = True
        cls.super_only.save()
        cls.teacher_role = _subscriber('teacherrole@example.com')
        cls.teacher_role.is_teacher = True
        cls.teacher_role.save()
        _seed_materials(cls.teacher)

    def _errored_record(self):
        self.client.force_login(self.user)
        with mock.patch.object(ai_teacher_views, 'start_generation', lambda record: None):
            self.client.get(reverse('ai_teacher'))
        record = AITeacherClass.objects.get()
        AITeacherClass.objects.filter(pk=record.pk).update(
            status='error', attempts=2,
            error_message='ffmpeg exploded || Preflight: ffmpeg: NOT FOUND on PATH',
            preflight_info='ffmpeg: NOT FOUND on PATH\nfont: NONE FOUND')
        record.refresh_from_db()
        return record

    def test_student_never_sees_recorded_error(self):
        record = self._errored_record()
        self.client.force_login(self.user)
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'could not prepare this class')
        self.assertNotContains(response, 'NOT FOUND on PATH')
        self.assertNotContains(response, 'Staff only')
        status = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertEqual(status.json()['status'], 'error')
        self.assertNotIn('error_detail', status.json())
        self.assertNotIn('preflight', status.json())

    def test_staff_sees_recorded_error_and_preflight(self):
        record = self._errored_record()
        self.client.force_login(self.staff)
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'Staff only')
        self.assertContains(response, 'ffmpeg: NOT FOUND on PATH')
        status = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        data = status.json()
        self.assertEqual(data['status'], 'error')
        self.assertIn('ffmpeg exploded', data['error_detail'])
        self.assertIn('font: NONE FOUND', data['preflight'])

    def test_staff_only_user_sees_recorded_error(self):
        # is_staff without is_superuser must still get the diagnostics.
        record = self._errored_record()
        self.client.force_login(self.staff_only)
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'Staff only')
        self.assertContains(response, 'ffmpeg: NOT FOUND on PATH')
        status = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertIn('ffmpeg exploded', status.json()['error_detail'])
        self.assertIn('font: NONE FOUND', status.json()['preflight'])

    def test_superuser_only_user_sees_recorded_error(self):
        # is_superuser without is_staff must still get the diagnostics.
        self._errored_record()
        self.client.force_login(self.super_only)
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'Staff only')
        self.assertContains(response, 'ffmpeg: NOT FOUND on PATH')

    def test_teacher_role_sees_recorded_error(self):
        # Teachers are a separate role in this codebase (the
        # is_teacher flag, not staff/superuser) and are privileged too.
        record = self._errored_record()
        self.client.force_login(self.teacher_role)
        response = self.client.get(reverse('ai_teacher'))
        self.assertContains(response, 'Staff only')
        self.assertContains(response, 'ffmpeg: NOT FOUND on PATH')
        status = self.client.get(reverse('ai_teacher_status', args=[record.pk]))
        self.assertIn('ffmpeg exploded', status.json()['error_detail'])

    def test_preflight_report_covers_all_checks(self):
        report = ai_teacher.preflight_report()
        for label in ('ffmpeg:', 'ffprobe:', 'font:', 'media dir:', 'tts:'):
            self.assertIn(label, report)

    def test_preflight_is_recorded_on_failure(self):
        record = AITeacherClass.objects.create(
            cache_key='gen-preflight', class_date=TODAY, level='level1',
            content_type='words', category_name='Food and Dining',
            subcategory='Eating & Appetite',
            topic_label='Food and Dining · Eating & Appetite',
            snapshot={'items': [], 'quiz': [], 'narration': ['你好。']},
            status='generating', attempts=1)
        with mock.patch.object(ai_teacher, 'generate_video',
                               side_effect=RuntimeError('ffmpeg exploded')):
            ai_teacher.run_generation(record.pk, 1)
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIn('ffmpeg exploded', record.error_message)
        self.assertIn('Preflight:', record.error_message)
        self.assertIn('ffmpeg:', record.error_message)
        self.assertIn('ffmpeg:', record.preflight_info)
        self.assertIn('font:', record.preflight_info)
        self.assertIn('media dir:', record.preflight_info)

    def test_font_search_finds_shipped_or_system_font(self):
        # This sandbox has Noto CJK installed; the search must find a
        # regular font and stand the regular in for bold if needed.
        path = ai_teacher._find_font_path(False)
        self.assertIsNotNone(path)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(ai_teacher._find_font(False), path)

    def test_font_search_reports_searched_dirs_when_missing(self):
        with mock.patch.object(ai_teacher, '_font_search_roots',
                               return_value=['/nonexistent-font-dir']):
            self.assertIsNone(ai_teacher._find_font_path(False))
            with self.assertRaises(RuntimeError) as ctx:
                ai_teacher._find_font(False)
        self.assertIn('/nonexistent-font-dir', str(ctx.exception))

    def test_font_bold_falls_back_to_regular(self):
        tmpdir = tempfile.mkdtemp(prefix='ai-teacher-fonts-')
        regular = os.path.join(tmpdir, 'NotoSansCJK-Regular.ttc')
        with open(regular, 'wb') as fh:
            fh.write(b'not-a-real-font')
        with mock.patch.object(ai_teacher, '_font_search_roots',
                               return_value=[tmpdir]):
            self.assertEqual(ai_teacher._find_font_path(False), regular)
            self.assertEqual(ai_teacher._find_font_path(True), regular)

    def test_font_search_finds_bundled_font_without_system_fonts(self):
        # Production EC2 has NO system CJK font (2026-12-04 preflight);
        # with the system font dirs emptied, the search must still find
        # the Noto Sans CJK TC fonts bundled in the repo's static/fonts.
        with mock.patch.object(ai_teacher, '_FONT_DIRS',
                               ['/nonexistent-system-font-dir']):
            regular = ai_teacher._find_font_path(False)
            bold = ai_teacher._find_font_path(True)
        self.assertIsNotNone(regular)
        self.assertEqual(os.path.basename(regular),
                         'NotoSansCJKtc-Regular.otf')
        self.assertTrue(os.path.isfile(regular))
        self.assertIsNotNone(bold)
        self.assertEqual(os.path.basename(bold), 'NotoSansCJKtc-Bold.otf')

    def test_find_binary_prefers_project_bin_dir(self):
        # The deploy installs a static ffmpeg into BASE_DIR/bin when
        # the server has none; resolution must prefer that copy, then
        # PATH, then give up cleanly.
        bindir = tempfile.mkdtemp(prefix='ai-teacher-bin-')
        local = os.path.join(bindir, 'ffmpeg')
        with open(local, 'w') as fh:
            fh.write('#!/bin/sh\nexit 0\n')
        os.chmod(local, 0o755)
        with mock.patch.object(ai_teacher, '_project_bin_dir',
                               return_value=bindir), \
                mock.patch('shutil.which',
                           side_effect=lambda name: '/usr/bin/' + name):
            self.assertEqual(ai_teacher._find_binary('ffmpeg'), local)
            os.remove(local)
            self.assertEqual(ai_teacher._find_binary('ffmpeg'),
                             '/usr/bin/ffmpeg')
        with mock.patch.object(ai_teacher, '_project_bin_dir',
                               return_value=bindir), \
                mock.patch('shutil.which', return_value=None):
            self.assertIsNone(ai_teacher._find_binary('ffmpeg'))

    def test_preflight_reports_project_bin_path_and_arch(self):
        bindir = tempfile.mkdtemp(prefix='ai-teacher-bin-')
        ffmpeg = os.path.join(bindir, 'ffmpeg')
        with open(ffmpeg, 'w') as fh:
            fh.write('#!/bin/sh\necho "ffmpeg version 7.0.2-static"\n')
        os.chmod(ffmpeg, 0o755)
        ffprobe = os.path.join(bindir, 'ffprobe')
        with open(ffprobe, 'w') as fh:
            fh.write('#!/bin/sh\nexit 0\n')
        os.chmod(ffprobe, 0o755)
        with mock.patch.object(ai_teacher, '_project_bin_dir',
                               return_value=bindir), \
                mock.patch('shutil.which', return_value=None):
            report = ai_teacher.preflight_report()
        self.assertIn('arch: {}'.format(ai_teacher.platform.machine()),
                      report)
        self.assertIn('ffmpeg: {} (ffmpeg version 7.0.2-static)'.format(
            ffmpeg), report)
        self.assertIn('ffprobe: {}'.format(ffprobe), report)


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class AITeacherFailureReportTests(TestCase):
    """When a class reaches its FINAL failed state, the full
    diagnostics (recorded error + environment preflight) are emailed
    to the support inbox — exactly once per record, however the final
    state was reached, and a broken mail step never breaks the
    error-state flow. (Django's test runner uses the locmem backend,
    so sends land in django.core.mail.outbox.)"""

    def _record(self, cache_key, **overrides):
        defaults = dict(
            cache_key=cache_key, class_date=TODAY, level='level1',
            content_type='words', category_name='Food and Dining',
            subcategory='Eating & Appetite',
            topic_label='Food and Dining · Eating & Appetite',
            snapshot={'items': [{'text': '吃'}, {'text': '餓'}],
                      'quiz': [], 'narration': ['你好。']},
            status='generating', attempts=2)
        defaults.update(overrides)
        return AITeacherClass.objects.create(**defaults)

    def _fail_generation(self, record, attempt):
        with mock.patch.object(ai_teacher, 'generate_video',
                               side_effect=RuntimeError('ffmpeg exploded')):
            ai_teacher.run_generation(record.pk, attempt)

    def test_final_attempt_failure_emails_full_diagnostics(self):
        record = self._record('report-final')
        self._fail_generation(record, 2)
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIsNotNone(record.failure_report_sent_at)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.subject,
                         '[PandaSpeak] AI Teacher generation failed')
        self.assertEqual(email.to, ['pandaspeaksupport@gmail.com'])
        self.assertEqual(email.from_email, settings.DEFAULT_FROM_EMAIL)
        # Class details.
        self.assertIn('Food and Dining · Eating & Appetite', email.body)
        self.assertIn('Level 1', email.body)
        self.assertIn('Words', email.body)
        self.assertIn('Items in class: 2', email.body)
        # The FULL recorded error and the FULL preflight.
        self.assertIn('ffmpeg exploded', email.body)
        self.assertIn(record.error_message, email.body)
        self.assertIn(record.preflight_info, email.body)
        self.assertIn('ffmpeg:', email.body)
        self.assertIn('font:', email.body)
        self.assertIn('media dir:', email.body)
        self.assertIn('tts:', email.body)

    def test_first_attempt_failure_sends_no_email(self):
        record = self._record('report-first', attempts=1)
        self._fail_generation(record, 1)
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIsNone(record.failure_report_sent_at)
        self.assertEqual(mail.outbox, [])

    def test_no_second_email_on_retries_or_later_loads(self):
        record = self._record('report-once')
        self._fail_generation(record, 2)
        self.assertEqual(len(mail.outbox), 1)
        # Direct re-entry (as from a later final failure after a
        # manual Try again cycle): the claim is already taken.
        self.assertFalse(ai_teacher.notify_failure(record.pk))
        AITeacherClass.objects.filter(pk=record.pk).update(
            status='error', attempts=2)
        self.assertFalse(ai_teacher.notify_failure(record.pk))
        # The view-layer hook for an already-final record also routes
        # through the same claim and cannot re-send.
        record.refresh_from_db()
        ai_teacher_views.start_generation(record)
        self.assertEqual(len(mail.outbox), 1)

    def test_email_failure_keeps_error_state_and_releases_claim(self):
        record = self._record('report-smtp-down')
        with mock.patch('django.core.mail.send_mail',
                        side_effect=Exception('SMTP down')):
            self._fail_generation(record, 2)
        record.refresh_from_db()
        # The error state itself is intact...
        self.assertEqual(record.status, 'error')
        self.assertIn('ffmpeg exploded', record.error_message)
        # ...the claim was released so a later attempt can retry...
        self.assertIsNone(record.failure_report_sent_at)
        # ...and the email failure itself was recorded on the row.
        self.assertIn('failure-report email: FAILED', record.preflight_info)
        self.assertIn('SMTP down', record.preflight_info)
        self.assertEqual(mail.outbox, [])
        # Once mail works again, the report goes out.
        self.assertTrue(ai_teacher.notify_failure(record.pk))
        self.assertEqual(len(mail.outbox), 1)

    def test_stale_conversion_routes_to_failure_report(self):
        record = self._record('report-stale')
        AITeacherClass.objects.filter(pk=record.pk).update(
            updated_at=timezone.now() - timedelta(minutes=10))
        record.refresh_from_db()
        with mock.patch.object(ai_teacher, 'notify_failure_async') as notify:
            ai_teacher_views.start_generation(record)
        record.refresh_from_db()
        self.assertEqual(record.status, 'error')
        self.assertIn('timed out', record.error_message)
        notify.assert_called_once_with(record.pk)

    def test_already_final_record_routes_to_failure_report(self):
        record = self._record('report-already-final', status='error',
                              error_message='ffmpeg exploded')
        with mock.patch.object(ai_teacher, 'notify_failure_async') as notify:
            ai_teacher_views.start_generation(record)
        notify.assert_called_once_with(record.pk)
