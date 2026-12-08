"""Tests for the shared game sound-effects module (game_sfx.js).

Cece (2026-12-08): "All games add with sound effects." Treasure Hunt,
the 60-Second Challenge, Bingo and Word Drop already had their own
WebAudio effects; Word Chain, the Dialogue listening quiz, the Famous
Spots & Food Map quiz and the Panda Teacher class quiz were wired to
the shared PandaSfx module. These tests pin that each of those pages
loads the module, shows the mute toggle, and plays the effects mapped
to its real interactions. Sound only — no gameplay is changed.
"""
from decimal import Decimal

from django.contrib.staticfiles.finders import find as find_static
from django.test import TestCase
from django.urls import reverse
from unittest import mock

from account.models import CustomUser
from subscription.models import Subscription
from teacher.models import Vocabulary

from . import ai_teacher_views
from .test_ai_teacher import _seed_materials


def _subscriber(email, level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat', last_name='Student')
    user.learning_level = level
    user.save()
    Subscription.objects.create(
        user=user, subscription_plan='Base', subscription_cost=Decimal('15.00'), is_active=True)
    return user


class GameSfxModuleTests(TestCase):
    def test_shared_module_exists_and_defines_the_effect_set(self):
        path = find_static('student/game_sfx.js')
        self.assertTrue(path)
        with open(path, encoding='utf-8') as fh:
            js = fh.read()
        self.assertIn('window.PandaSfx', js)
        self.assertIn('pandaspeak_sfx_muted', js)
        for name in ('click', 'place', 'panda', 'correct', 'wrong', 'reveal', 'win', 'over'):
            self.assertIn(name + ':', js)
        self.assertIn('data-ps-sfx-toggle', js)
        # WebAudio-synthesized only: no audio files are fetched.
        self.assertIn('AudioContext', js)
        self.assertNotIn('.mp3', js)


class WordChainSfxTests(TestCase):
    def setUp(self):
        self.user = _subscriber('wc-sfx@example.com')
        self.client.force_login(self.user)
        for word, pinyin, meaning in [
                ('中文', 'zhong wen', 'Chinese language'),
                ('文學', 'wen xue', 'literature'),
                ('學生', 'xue sheng', 'student')]:
            Vocabulary.objects.create(
                word=word, pinyin=pinyin, english_translation=meaning,
                meaning=meaning, level='level1', visibility='all')

    def test_page_loads_module_toggle_and_effect_wiring(self):
        response = self.client.get(reverse('word_chain'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'student/game_sfx.js')
        self.assertContains(response, 'data-ps-sfx-toggle')
        content = response.content.decode()
        # Panda opens / replies, a played word lands, a rejection buzzes,
        # a student win fans out and End Game closes with the sting.
        self.assertIn("PandaSfx.play('panda')", content)
        self.assertIn("PandaSfx.play('place')", content)
        self.assertIn("PandaSfx.play('wrong')", content)
        self.assertIn("PandaSfx.play('win')", content)
        self.assertIn("PandaSfx.play('over')", content)


class DialogueSfxTests(TestCase):
    def test_play_page_loads_module_toggle_and_effect_wiring(self):
        self.client.force_login(_subscriber('dlg-sfx@example.com', 'level2'))
        response = self.client.get(reverse('dialogue_play', args=['busy-morning']))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'student/game_sfx.js')
        self.assertContains(response, 'data-ps-sfx-toggle')
        content = response.content.decode()
        self.assertIn("PandaSfx.play('correct')", content)
        self.assertIn("PandaSfx.play('wrong')", content)
        self.assertIn("PandaSfx.play('win')", content)


class FamousPlacesSfxTests(TestCase):
    def test_page_loads_module_toggle_and_effect_wiring(self):
        self.client.force_login(_subscriber('fp-sfx@example.com'))
        response = self.client.get(reverse('famous_places'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'student/game_sfx.js')
        self.assertContains(response, 'data-ps-sfx-toggle')
        content = response.content.decode()
        self.assertIn("PandaSfx.play('click')", content)
        self.assertIn("PandaSfx.play('correct')", content)
        self.assertIn("PandaSfx.play('wrong')", content)
        self.assertIn("PandaSfx.play('win')", content)


class AITeacherQuizSfxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = CustomUser.objects.create_user(
            email='teacher-sfx@example.com', password='<redacted>')
        cls.user = _subscriber('learner-sfx@example.com')
        _seed_materials(cls.teacher)

    def test_ready_class_quiz_loads_module_toggle_and_wiring(self):
        self.client.force_login(self.user)

        def fake_start(record):
            record.status = 'ready'
            record.video_path = 'ai_teacher/fake.mp4'
            record.duration_seconds = 60.0
            record.save()

        with mock.patch.object(ai_teacher_views, 'start_generation', fake_start):
            response = self.client.get(reverse('ai_teacher'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ait-quiz-data')
        self.assertContains(response, 'student/game_sfx.js')
        self.assertContains(response, 'data-ps-sfx-toggle')
        content = response.content.decode()
        self.assertIn("PandaSfx.play('correct')", content)
        self.assertIn("PandaSfx.play('wrong')", content)
        self.assertIn("PandaSfx.play('win')", content)
        self.assertIn("PandaSfx.play('reveal')", content)
