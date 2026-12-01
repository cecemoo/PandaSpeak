"""Tests for the Treasure Hunt Adventure game."""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from student.models import TreasureHuntProgress
from student.treasure_hunt_data import STOPS as HUNT_STOPS
from subscription.models import Subscription
from teacher.models import Idiom, Vocabulary

STOPS = ['great-wall', 'forbidden-city', 'terracotta-army',
         'guilin', 'suzhou-gardens', 'temple-of-heaven']
TREASURE_BY_SLUG = {s['slug']: s['treasure'] for s in HUNT_STOPS}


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
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        # The awarded treasure is the one this hunt's shuffled assignment
        # placed at the stop (the golden key never leaves the last stop).
        home = progress.treasure_assignment['great-wall']
        self.assertEqual(result['treasure']['name']['chars'],
                         TREASURE_BY_SLUG[home]['name']['chars'])
        self.assertEqual(result['clue']['chars'], '學')
        self.assertEqual(result['score'], 400)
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


def _seed_big_materials(level='level1'):
    words = [('你好', 'nǐ hǎo', 'hello'), ('謝謝', 'xièxie', 'thank you'),
             ('朋友', 'péngyǒu', 'friend'), ('老師', 'lǎoshī', 'teacher'),
             ('學生', 'xuésheng', 'student'), ('水', 'shuǐ', 'water'),
             ('茶', 'chá', 'tea'), ('書', 'shū', 'book'),
             ('貓', 'māo', 'cat'), ('狗', 'gǒu', 'dog'),
             ('鳥', 'niǎo', 'bird'), ('魚', 'yú', 'fish'),
             ('花', 'huā', 'flower'), ('山', 'shān', 'mountain'),
             ('月亮', 'yuèliang', 'moon'), ('太陽', 'tàiyáng', 'sun')]
    for word, pinyin, meaning in words:
        Vocabulary.objects.create(
            word=word, pinyin=pinyin, english_translation=meaning,
            meaning=meaning, level=level, visibility='all')
    idioms = [('胸有成竹', 'xiōngyǒuchéngzhú', 'having a well-thought-out plan'),
              ('畫蛇添足', 'huàshétiānzú', 'ruining something by adding too much'),
              ('守株待兔', 'shǒuzhūdàitù', 'waiting passively for luck'),
              ('半途而廢', 'bàntú’érfèi', 'giving up halfway'),
              ('人山人海', 'rénshānrénhǎi', 'a huge crowd of people'),
              ('馬馬虎虎', 'mǎmǎhūhū', 'so-so; not too bad, not great'),
              ('一心一意', 'yìxīnyíyì', 'wholeheartedly, with complete focus'),
              ('入境隨俗', 'rùjìngsuísú', 'following the customs of a new place'),
              ('畫龍點睛', 'huàlóngdiǎnjīng', 'adding the finishing touch'),
              ('亡羊補牢', 'wángyángbǔláo', 'fixing a problem after it happens'),
              ('井底之蛙', 'jǐngdǐzhīwā', 'a person with a very narrow view'),
              ('對牛彈琴', 'duìniútánqín', 'casting pearls before swine')]
    for idiom, pinyin, meaning in idioms:
        Idiom.objects.create(
            idiom=idiom, pinyin=pinyin, english_translation=meaning,
            meaning=meaning, level=level, visibility='all')


class TreasureHuntRestartFreshnessTests(TestCase):
    """Restarting a hunt deals fresh questions and re-hides the treasures."""

    def setUp(self):
        self.user = _subscriber('restarter@example.com')
        _seed_big_materials()
        self.client.force_login(self.user)

    def _reset(self):
        return self.client.post(
            reverse('treasure_hunt_reset'),
            data=json.dumps({'level': 'level1'}), content_type='application/json')

    def _targets(self):
        response = self.client.get(
            reverse('treasure_hunt_challenges') + '?stop=great-wall')
        self.assertEqual(response.status_code, 200)
        by_type = {c['type']: c for c in response.json()['challenges']}
        return {
            'vocab': by_type['vocab']['prompt'].split('“')[1].split('”')[0],
            'pronunciation': by_type['pronunciation']['word']['chars'],
            'idiom': by_type['idiom']['clue'],
            'conversation': by_type['conversation']['setting'],
        }

    def test_restart_serves_fresh_questions(self):
        before = self._targets()
        self._reset()
        after = self._targets()
        for kind in before:
            self.assertNotEqual(before[kind], after[kind],
                                f'{kind} target repeated after restart')
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        self.assertTrue(progress.last_served_items.get('vocab'))
        self.assertTrue(progress.last_served_items.get('idiom'))
        self.assertTrue(progress.served_items.get('vocab'))

    def test_treasure_assignment_is_a_stable_shuffled_permutation(self):
        self.client.get(reverse('treasure_hunt_state'))
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        assignment = progress.treasure_assignment
        self.assertEqual(set(assignment.keys()), set(STOPS))
        self.assertEqual(set(assignment.values()), set(STOPS))
        self.assertEqual(assignment['temple-of-heaven'], 'temple-of-heaven')
        self.client.get(reverse('treasure_hunt_state'))
        progress.refresh_from_db()
        self.assertEqual(progress.treasure_assignment, assignment)

    def test_reset_reshuffles_assignment_and_clears_treasures(self):
        self.client.get(reverse('treasure_hunt_state'))
        progress = TreasureHuntProgress.objects.get(student=self.user, level='level1')
        seen = {json.dumps(progress.treasure_assignment, sort_keys=True)}
        for _ in range(10):
            self._reset()
            progress.refresh_from_db()
            self.assertEqual(progress.treasures, [])
            self.assertEqual(set(progress.treasure_assignment.values()), set(STOPS))
            self.assertEqual(progress.treasure_assignment['temple-of-heaven'],
                             'temple-of-heaven')
            seen.add(json.dumps(progress.treasure_assignment, sort_keys=True))
        self.assertGreater(len(seen), 1)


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

    def test_restart_with_fallback_content_still_playable(self):
        url = reverse('treasure_hunt_challenges') + '?level=level3&stop=great-wall'
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(
            reverse('treasure_hunt_reset'),
            data=json.dumps({'level': 'level3'}), content_type='application/json')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        types = {c['type'] for c in response.json()['challenges']}
        self.assertEqual(types, {'vocab', 'pronunciation', 'conversation', 'idiom'})
        for challenge in response.json()['challenges']:
            self.assertEqual(len(challenge['choices']), 4)
        answers = self.client.session['treasure_hunt:level3:great-wall']
        last = None
        for cid, entry in answers.items():
            last = self.client.post(
                reverse('treasure_hunt_answer'),
                data=json.dumps({'level': 'level3', 'stop': 'great-wall',
                                 'challenge_id': cid, 'choice': entry['answer']}),
                content_type='application/json')
            self.assertTrue(last.json()['correct'])
        self.assertTrue(last.json()['stop_completed'])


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
