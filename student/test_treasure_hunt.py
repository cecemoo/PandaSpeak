"""Tests for the Treasure Hunt Adventure game."""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from student.models import TreasureHuntProgress
from subscription.models import Subscription
from teacher.models import Idiom, Vocabulary

STOPS = ['great-wall', 'forbidden-city', 'terracotta-army',
         'guilin', 'suzhou-gardens', 'temple-of-heaven']


def _subscriber(email, level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat', last_name='Student')
    user.learning_level = level
    user.save()
    Subscription.objects.create(
        user=user, subscription_plan='Base', subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _seed_materials(level='level1'):
    words = [('你好', 'nǐ hǎo', 'hello'), ('謝謝', 'xièxie', 'thank you'),
             ('朋友', 'péngyǒu', 'friend'), ('老師', 'lǎoshī', 'teacher'),
             ('學生', 'xuésheng', 'student'), ('水', 'shuǐ', 'water'),
             ('茶', 'chá', 'tea'), ('書', 'shū', 'book')]
    for word, pinyin, meaning in words:
        Vocabulary.objects.create(
            word=word, pinyin=pinyin, english_translation=meaning,
            meaning=meaning, level=level, visibility='all')
    idioms = [('胸有成竹', 'xiōngyǒuchéngzhú', 'having a well-thought-out plan'),
              ('畫蛇添足', 'huàshétiānzú', 'ruining something by adding too much'),
              ('守株待兔', 'shǒuzhūdàitù', 'waiting passively for luck'),
              ('半途而廢', 'bàntú’érfèi', 'giving up halfway')]
    for idiom, pinyin, meaning in idioms:
        Idiom.objects.create(
            idiom=idiom, pinyin=pinyin, english_translation=meaning,
            meaning=meaning, level=level, visibility='all')


class TreasureHuntPageTests(TestCase):
    def setUp(self):
        self.user = _subscriber('hunter@example.com')
        _seed_materials()
        self.client.force_login(self.user)

    def test_page_loads_with_game_markup(self):
        response = self.client.get(reverse('treasure_hunt'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Treasure Hunt Adventure')
        self.assertContains(response, 'th-map')

    def test_state_starts_fresh(self):
        response = self.client.get(reverse('treasure_hunt_state'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['stops']), 6)
        self.assertEqual(data['stops'][0]['status'], 'current')
        self.assertTrue(all(s['status'] == 'locked' for s in data['stops'][1:]))
        self.assertEqual(data['score'], 0)
        self.assertFalse(data['chest_unlocked'])
        self.assertIsNone(data['stops'][0]['treasure'])

    def test_locked_stop_is_refused(self):
        response = self.client.get(
            reverse('treasure_hunt_challenges') + '?stop=forbidden-city')
        self.assertEqual(response.status_code, 403)

    def test_challenges_have_all_four_types_and_no_answers(self):
        response = self.client.get(
            reverse('treasure_hunt_challenges') + '?stop=great-wall')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        types = {c['type'] for c in data['challenges']}
        self.assertEqual(types, {'vocab', 'pronunciation', 'conversation', 'idiom'})
        for challenge in data['challenges']:
            self.assertNotIn('answer', challenge)
            self.assertNotIn('reveal', challenge)
            self.assertEqual(len(challenge['choices']), 4)

    def _solve_stop(self, slug):
        response = self.client.get(
            reverse('treasure_hunt_challenges') + f'?stop={slug}')
        self.assertEqual(response.status_code, 200)
        answers = self.client.session[f'treasure_hunt:level1:{slug}']
        last = None
        for cid, entry in answers.items():
            last = self.client.post(
                reverse('treasure_hunt_answer'),
                data=json.dumps({'level': 'level1', 'stop': slug,
                                 'challenge_id': cid, 'choice': entry['answer']}),
                content_type='application/json')
            self.assertEqual(last.status_code, 200)
            self.assertTrue(last.json()['correct'])
        return last.json()

    def test_completing_a_stop_awards_treasure_and_persists(self):
        result = self._solve_stop('great-wall')
        self.assertTrue(result['stop_completed'])
        self.assertEqual(result['treasure']['name']['chars'], '古代銅錢')
        self.assertEqual(result['clue']['chars'], '學')
        self.assertEqual(result['score'], 400)
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        self.assertEqual(progress.completed_stops, ['great-wall'])
        self.assertEqual(progress.total_score, 400)
        state = self.client.get(reverse('treasure_hunt_state')).json()
        self.assertEqual(state['stops'][0]['status'], 'completed')
        self.assertEqual(state['stops'][1]['status'], 'current')
        self.assertEqual(state['treasures_collected'], 1)

    def test_wrong_answer_then_correct_pays_reduced_points(self):
        self.client.get(reverse('treasure_hunt_challenges') + '?stop=great-wall')
        answers = self.client.session['treasure_hunt:level1:great-wall']
        cid, entry = next(iter(answers.items()))
        wrong = (entry['answer'] + 1) % 4
        response = self.client.post(
            reverse('treasure_hunt_answer'),
            data=json.dumps({'level': 'level1', 'stop': 'great-wall',
                             'challenge_id': cid, 'choice': wrong}),
            content_type='application/json')
        self.assertFalse(response.json()['correct'])
        response = self.client.post(
            reverse('treasure_hunt_answer'),
            data=json.dumps({'level': 'level1', 'stop': 'great-wall',
                             'challenge_id': cid, 'choice': entry['answer']}),
            content_type='application/json')
        self.assertEqual(response.json()['points'], 40)

    def test_full_hunt_unlocks_chest_with_bonus_and_phrase(self):
        result = None
        for slug in STOPS:
            result = self._solve_stop(slug)
        self.assertTrue(result['chest_unlocked'])
        self.assertEqual(result['chest_bonus'], 500)
        self.assertEqual(result['final_phrase']['chars'], '學中文很快樂')
        self.assertEqual(result['score'], 6 * 400 + 500)
        state = self.client.get(reverse('treasure_hunt_state')).json()
        self.assertTrue(state['chest_unlocked'])
        self.assertEqual(state['treasures_collected'], 6)

    def test_reset_clears_progress(self):
        self._solve_stop('great-wall')
        response = self.client.post(
            reverse('treasure_hunt_reset'),
            data=json.dumps({'level': 'level1'}), content_type='application/json')
        self.assertEqual(response.json()['score'], 0)
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        self.assertEqual(progress.total_score, 0)
        self.assertEqual(progress.completed_stops, [])
        self.assertFalse(progress.chest_unlocked)


class TreasureHuntFallbackTests(TestCase):
    """With no level materials in the database, built-in content carries the game."""

    def setUp(self):
        self.user = _subscriber('fallback@example.com', level='level3')
        self.client.force_login(self.user)

    def test_challenges_generate_from_fallback_content(self):
        response = self.client.get(
            reverse('treasure_hunt_challenges') + '?level=level3&stop=great-wall')
        self.assertEqual(response.status_code, 200)
        types = {c['type'] for c in response.json()['challenges']}
        self.assertEqual(types, {'vocab', 'pronunciation', 'conversation', 'idiom'})


class TreasureHuntAccessTests(TestCase):
    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse('treasure_hunt'))
        self.assertEqual(response.status_code, 302)

    def test_non_subscriber_is_blocked(self):
        user = CustomUser.objects.create_user(
            email='free2@example.com', password='<redacted>', first_name='Free', last_name='User')
        self.client.force_login(user)
        response = self.client.get(reverse('treasure_hunt'))
        self.assertNotEqual(response.status_code, 200)
