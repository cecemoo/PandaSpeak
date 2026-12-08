"""Tests for the topic-reset fix (Cece, 2026-12-08, meeting #17:
"Chat a bit but it returns to asking what would you like to
discuss about which doesn't make too much sense").

Meeting #17's stored conversation state is the evidence: a
continuous 12+-turn thread about food, and a final reply that
reset to a topic menu framed around the meeting itself —
「如果今天是測試會議，你會想先討論食物，還是先討論工作？」.
The similarity guard cannot catch that pattern (its similarity
to the meeting's opener 「你今天想先聊什麼？」 is 0.25, far
under the 0.65 repeat threshold), so meeting_reply now detects
topic resets as a pattern, regenerates once, and strips the
reset question when the regeneration still resets. These tests
live in their own file so they never collide with the room
tests in test_meetings.py.
"""
import json
import os
import shutil
import tempfile
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from account.models import CustomUser
from subscription.models import Subscription

from . import meeting_reply
from .models import MeetingOptIn, VirtualMeeting


def _user(email, staff=False):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat',
        last_name='Person')
    user.is_staff = staff
    user.is_superuser = staff
    user.save()
    if not staff:
        Subscription.objects.create(
            user=user, subscription_plan='Base',
            subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _meeting(manager, topic='測試會議'):
    return VirtualMeeting.objects.create(
        topic=topic,
        starts_at=timezone.now(),
        duration_minutes=15, timezone_name='Asia/Taipei',
        room_name='pandaspeak-{}'.format(uuid.uuid4().hex[:16]),
        created_by=manager)


# Meeting #17's real lines (from the stored production state).
FOOD_HISTORY = [
    {'role': 'user', 'content': '我喜歡吃水煮魚。'},
    {'role': 'assistant', 'content':
     '水煮魚很適合喜歡重口味的人，魚肉嫩嫩的，辣油也很香！'
     '你吃水煮魚時，最喜歡加豆芽菜、豆腐，還是其他配料？'},
    {'role': 'user', 'content': '我喜歡加麻醬'},
    {'role': 'assistant', 'content':
     '麻醬配水煮魚很特別，香香的，也可能讓辣味變得柔和一點。'
     '你是喜歡麻醬的香味，還是覺得它可以減少辣味？'},
    {'role': 'user', 'content': '我喜歡麻醬的香味'},
    {'role': 'assistant', 'content':
     '我懂，麻醬的香味很濃，配上辣辣的水煮魚真的很有層次。'
     '除了水煮魚，你還喜歡把麻醬加在哪一道菜裡？'},
    {'role': 'user', 'content': '我喜歡常溫的。'},
]
RESET_REPLY = (
    '常溫飲料喝起來比較舒服，也不會讓涼麵變得太冰。'
    '你很會注意吃東西時的整體感覺；'
    '如果今天是測試會議，你會想先討論食物，還是先討論工作？')
RESET_QUESTION = '如果今天是測試會議，你會想先討論食物，還是先討論工作？'
OPENER_QUESTION = '你今天想先聊什麼？'
# Every legitimate follow-up the panda asked in meeting #17 —
# in-thread preference either/ors that must NEVER be flagged.
LEGIT_QUESTIONS = [
    '你吃水煮魚時，最喜歡加豆芽菜、豆腐，還是其他配料？',
    '你是喜歡麻醬的香味，還是覺得它可以減少辣味？',
    '除了水煮魚，你還喜歡把麻醬加在哪一道菜裡？',
    '你喜歡在涼麵裡加小黃瓜，還是加雞絲？',
    '你通常會自己做麻醬涼麵，還是去外面買？',
    '你買涼麵時，最在意醬料、麵條，還是配料？',
    '除了小黃瓜，你覺得麻醬涼麵還應該有什麼配料？',
    '你喜歡胡蘿蔔絲生吃，還是先燙軟一點？',
    '這樣的涼麵你會想配什麼飲料一起吃？',
    '配麻醬涼麵時，你覺得冰的飲料比較好，還是常溫的比較好？',
    '你最近吃過什麼好吃的？',
    '你吃辣的時候，喜歡很辣，還是小辣就好？',
    '你最喜歡哪一道辣的菜？',
]


class TopicResetDetectionTests(TestCase):
    """The pattern detector, proven on meeting #17's real lines."""

    def test_the_meeting17_reset_is_detected(self):
        self.assertEqual(
            meeting_reply.topic_reset_question(
                RESET_REPLY, FOOD_HISTORY, '我喜歡常溫的。'),
            RESET_QUESTION)

    def test_the_similarity_guard_could_never_catch_it(self):
        # Why a pattern guard was needed at all: the reset is
        # not a repeat of the opener in any wording sense.
        self.assertLess(
            meeting_reply.question_similarity(
                RESET_QUESTION, OPENER_QUESTION),
            meeting_reply.REPEAT_SIMILARITY_THRESHOLD)
        self.assertIsNone(meeting_reply.repeated_question(
            RESET_REPLY, [OPENER_QUESTION]))

    def test_legit_in_thread_questions_are_never_flagged(self):
        for question in LEGIT_QUESTIONS:
            self.assertIsNone(
                meeting_reply.topic_reset_question(
                    '很好。' + question, FOOD_HISTORY, '我喜歡常溫的。'),
                question)

    def test_reset_shapes_are_flagged_once_a_thread_exists(self):
        for question in (
                '你今天想先聊什麼？',
                '你會想先討論食物，還是先討論工作？',
                '我們換個話題好嗎？',
                '你想討論什麼主題呢？',
                '今天你想談什麼？'):
            self.assertEqual(
                meeting_reply.topic_reset_question(
                    '好的。' + question, FOOD_HISTORY, '我喜歡常溫的。'),
                question)

    def test_first_turn_topic_invitation_stays_allowed(self):
        # No history at all: the opener may still invite a topic.
        self.assertIsNone(meeting_reply.topic_reset_question(
            '你好！' + OPENER_QUESTION, [], '你好'))
        # Right after a bare greeting, likewise.
        history = [{'role': 'user', 'content': '你好'},
                   {'role': 'assistant', 'content': '你好！'}]
        self.assertIsNone(meeting_reply.topic_reset_question(
            OPENER_QUESTION, history, '嗨'))
        # But once the student has said something substantive,
        # the thread exists and the menu closes.
        history = [{'role': 'user', 'content': '我喜歡吃水煮魚'},
                   {'role': 'assistant', 'content': '很好！'}]
        self.assertEqual(
            meeting_reply.topic_reset_question(
                '你想聊什麼？', history, '我喜歡加麻醬'),
            '你想聊什麼？')

    def test_stripping_keeps_the_reaction(self):
        self.assertEqual(
            meeting_reply._strip_topic_reset_questions(RESET_REPLY),
            '常溫飲料喝起來比較舒服，也不會讓涼麵變得太冰。'
            '你很會注意吃東西時的整體感覺。')


class TopicResetConversationTests(TestCase):
    """End to end through the solo-reply endpoint, with the
    model scripted: a multi-turn food thread in which no stored
    assistant turn may reset to a topic menu — while a first-turn
    invitation remains allowed."""

    def setUp(self):
        cache.clear()
        patcher = mock.patch(
            'student.meeting_audio.ensure_audio', return_value='ready')
        patcher.start()
        self.addCleanup(patcher.stop)
        gap = mock.patch('student.meeting_reply.MIN_GAP_SECONDS', 0)
        gap.start()
        self.addCleanup(gap.stop)
        self.manager = _user('reset-mgr@example.com', staff=True)
        self.student = _user('reset-student@example.com')
        self.meeting = _meeting(self.manager)
        MeetingOptIn.objects.create(meeting=self.meeting,
                                    user=self.student)
        self.url = reverse('meeting_solo_reply',
                           args=[self.meeting.pk])
        self.tmp = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self.tmp)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.client.force_login(self.student)

    def _openai_returning(self, *payloads):
        responses = []
        for payload in payloads:
            response = mock.Mock()
            response.json.return_value = {
                'output_text': json.dumps(payload)}
            response.raise_for_status.return_value = None
            responses.append(response)
        return mock.patch(
            'student.meeting_reply.requests.post',
            side_effect=responses)

    def _fake_tts(self):
        def fake_say(text, lang, path):
            with open(path, 'wb') as fh:
                fh.write(b'ID3-fake-reply-mp3')
        return mock.patch(
            'student.meeting_audio.synthesize_speech',
            side_effect=fake_say)

    def _post(self, body):
        return self.client.post(
            self.url, data=json.dumps(body),
            content_type='application/json')

    def _stored_state(self):
        return meeting_reply.load_convo_state(
            self.client.session, self.meeting)

    def test_food_thread_regenerates_the_reset(self):
        fresh = ('常溫飲料喝起來比較舒服，也不會讓涼麵變得太冰。'
                 '你配涼麵的時候，還會想加一點辣油嗎？')
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'}):
            with self._openai_returning(
                    {'zh': FOOD_HISTORY[1]['content'], 'en': 'one'},
                    {'zh': FOOD_HISTORY[3]['content'], 'en': 'two'},
                    {'zh': FOOD_HISTORY[5]['content'], 'en': 'three'},
                    {'zh': RESET_REPLY, 'en': 'reset draft'},
                    {'zh': fresh, 'en': 'four'}) as post_mock, \
                    self._fake_tts():
                self._post({'text': '我喜歡吃水煮魚。', 'history': []})
                self._post({'text': '我喜歡加麻醬', 'history': []})
                self._post({'text': '我喜歡麻醬的香味', 'history': []})
                last = self._post({'text': '我喜歡常溫的。',
                                   'history': []})
        self.assertEqual(last.status_code, 200)
        # The student hears the regenerated in-thread reply…
        self.assertEqual(last.json()['zh'], fresh)
        # …the regeneration was told exactly what was wrong…
        regen_payload = post_mock.call_args_list[-1].kwargs['json']
        instructions = [item.get('content', '')
                        for item in regen_payload['input']
                        if item.get('role') == 'system']
        self.assertTrue(any('先討論食物' in text
                            for text in instructions))
        # …and no stored assistant turn anywhere in the meeting
        # contains a topic reset or mentions the test meeting.
        state = self._stored_state()
        self.assertTrue(state['history'])
        for item in state['history']:
            if item['role'] != 'assistant':
                continue
            for question in meeting_reply.extract_questions(
                    item['content']):
                self.assertFalse(
                    meeting_reply.is_topic_reset_question(question),
                    question)
        for question in state['asked']:
            self.assertFalse(
                meeting_reply.is_topic_reset_question(question),
                question)

    def test_reset_surviving_regeneration_is_stripped(self):
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'}):
            with self._openai_returning(
                    {'zh': RESET_REPLY, 'en': 'draft'},
                    {'zh': RESET_REPLY, 'en': 'draft again'}), \
                    self._fake_tts():
                response = self._post({
                    'text': '我喜歡常溫的。',
                    'history': FOOD_HISTORY[:-1]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()['zh'],
            '常溫飲料喝起來比較舒服，也不會讓涼麵變得太冰。'
            '你很會注意吃東西時的整體感覺。')

    def test_first_reply_may_still_invite_a_topic(self):
        opener = '你好，西西！很高興見到你。你今天想先聊什麼？'
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'}):
            with self._openai_returning(
                    {'zh': opener, 'en': 'hi'}) as post_mock, \
                    self._fake_tts():
                response = self._post({'text': '你好，我是西西',
                                       'history': []})
        self.assertEqual(response.status_code, 200)
        # Untouched, and no regeneration round trip was spent.
        self.assertEqual(response.json()['zh'], opener)
        self.assertEqual(post_mock.call_count, 1)

    def test_prompt_carries_the_thread_rules(self):
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'}):
            with self._openai_returning(
                    {'zh': '常溫的很好。你配涼麵時喜歡加辣油嗎？',
                     'en': 'ok'}) as post_mock, self._fake_tts():
                self._post({'text': '我喜歡常溫的。',
                            'history': FOOD_HISTORY[:-1]})
        system = post_mock.call_args.kwargs['json']['input'][0]['content']
        self.assertIn("STAY ON THE STUDENT'S THREAD", system)
        self.assertIn('never a discussion subject', system)
        self.assertIn('generic label', system)
