"""Tests for the Word Chain 接龍遊戲 game."""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from subscription.models import Subscription
from teacher.models import Vocabulary

from . import word_chain as wc
from .models import WordChainRecord


def _subscriber(email, level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat', last_name='Student')
    user.learning_level = level
    user.save()
    Subscription.objects.create(
        user=user, subscription_plan='Base', subscription_cost=Decimal('15.00'), is_active=True)
    return user


# A small interlocking pool: 中文→文學→學生/學校→生日→日本→本來,
# plus 蘋果→果汁, where 果汁 ends in 汁, a character nothing starts
# with — playing it makes the panda concede.
WORDS = [
    ('中文', 'zhong wen', 'Chinese language'),
    ('文學', 'wen xue', 'literature'),
    ('學生', 'xue sheng', 'student'),
    ('學校', 'xue xiao', 'school'),
    ('生日', 'sheng ri', 'birthday'),
    ('日本', 'ri ben', 'Japan'),
    ('本來', 'ben lai', 'originally'),
    ('蘋果', 'ping guo', 'apple'),
    ('果汁', 'guo zhi', 'fruit juice'),
]


def _seed(level='level1'):
    for word, pinyin, meaning in WORDS:
        Vocabulary.objects.create(
            word=word, pinyin=pinyin, english_translation=meaning,
            meaning=meaning, level=level, visibility='all')


class WordChainLogicTests(TestCase):
    def setUp(self):
        self.user = _subscriber('logic@example.com')
        _seed()
        self.pool = wc.load_pool(self.user)

    def test_pool_contains_only_multi_character_words(self):
        Vocabulary.objects.create(
            word='文', pinyin='wen', english_translation='writing',
            meaning='writing', level='level1', visibility='all')
        pool = wc.load_pool(self.user)
        self.assertNotIn('文', {(row.word or '') for row in pool})
        self.assertIn('中文', {(row.word or '') for row in pool})

    def test_serialize_carries_bopomofo_pinyin_and_meaning(self):
        row = next(r for r in self.pool if r.word == '中文')
        data = wc.serialize(row)
        self.assertEqual(data['word'], '中文')
        self.assertEqual(data['pinyin'], 'zhong wen')
        self.assertTrue(data['bopomofo'])
        self.assertEqual(data['meaning'], 'Chinese language')

    def test_validate_play_accepts_a_correct_link(self):
        row, error = wc.validate_play(self.pool, ['中文'], '文學')
        self.assertIsNone(error)
        self.assertEqual(row.word, '文學')

    def test_validate_play_rejects_wrong_starting_character(self):
        _row, error = wc.validate_play(self.pool, ['中文'], '蘋果')
        self.assertEqual(error['code'], 'wrong_start')
        self.assertEqual(error['needed'], '文')
        self.assertIn('文', error['message'])

    def test_validate_play_rejects_unknown_word(self):
        _row, error = wc.validate_play(self.pool, ['中文'], '龍蝦')
        self.assertEqual(error['code'], 'unknown_word')

    def test_validate_play_rejects_a_repeated_word(self):
        _row, error = wc.validate_play(self.pool, ['中文', '文學'], '中文')
        self.assertEqual(error['code'], 'already_used')

    def test_validate_play_rejects_empty(self):
        _row, error = wc.validate_play(self.pool, ['中文'], '  ')
        self.assertEqual(error['code'], 'empty')

    def test_candidates_start_with_needed_char_and_skip_used(self):
        found = wc.candidates(self.pool, '學', {'學生'})
        words = {item['word'] for item in found}
        self.assertEqual(words, {'學校'})
        self.assertTrue(all(item['word'].startswith('學') for item in found))

    def test_panda_reply_links_and_never_repeats(self):
        for _ in range(25):
            reply = wc.panda_reply(self.pool, ['中文', '文學'])
            self.assertIsNotNone(reply)
            self.assertTrue(reply.word.startswith('學'))
            self.assertNotIn(reply.word, ['中文', '文學'])

    def test_panda_concedes_when_no_word_exists(self):
        self.assertIsNone(wc.panda_reply(self.pool, ['蘋果', '果汁']))

    def test_choose_opening_always_has_a_follow_up(self):
        for _ in range(25):
            opening = wc.choose_opening(self.pool)
            self.assertIsNotNone(opening)
            followers = wc.candidates(self.pool, opening.word[-1], {opening.word})
            self.assertTrue(followers)

    def test_validate_chain_catches_a_broken_link(self):
        error = wc.validate_chain(self.pool, ['中文', '蘋果'])
        self.assertEqual(error['code'], 'wrong_start')

    def test_validate_chain_catches_an_unknown_word(self):
        error = wc.validate_chain(self.pool, ['中文', '龍蝦'])
        self.assertEqual(error['code'], 'unknown_word')

    def test_level_scope_is_cumulative(self):
        Vocabulary.objects.create(
            word='文化', pinyin='wen hua', english_translation='culture',
            meaning='culture', level='level2', visibility='all')
        _row, error = wc.validate_play(self.pool, ['中文'], '文化')
        self.assertEqual(error['code'], 'unknown_word')
        advanced = _subscriber('logic2@example.com', level='level2')
        pool2 = wc.load_pool(advanced)
        row, error = wc.validate_play(pool2, ['中文'], '文化')
        self.assertIsNone(error)
        self.assertEqual(row.word, '文化')

    def test_group_restricted_words_are_not_in_the_pool(self):
        Vocabulary.objects.create(
            word='文具', pinyin='wen ju', english_translation='stationery',
            meaning='stationery', level='level1', visibility='groups')
        _row, error = wc.validate_play(self.pool, ['中文'], '文具')
        self.assertEqual(error['code'], 'unknown_word')


class WordChainViewTests(TestCase):
    def setUp(self):
        self.user = _subscriber('player@example.com')
        _seed()
        self.client.force_login(self.user)

    def _post(self, url, payload):
        return self.client.post(
            url, data=json.dumps(payload), content_type='application/json')

    def test_page_loads_with_game_markup_and_best(self):
        WordChainRecord.objects.create(student=self.user, best_chain_length=7)
        response = self.client.get(reverse('word_chain'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Word Chain')
        self.assertContains(response, '接龍遊戲')
        self.assertContains(response, 'How to Play')
        self.assertContains(response, 'panda-assistant.png')
        self.assertContains(response, 'id="wcBest">7<')

    def test_new_game_returns_a_playable_opening(self):
        response = self._post(reverse('word_chain_new'), {})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'playing')
        self.assertEqual(len(data['chain']), 1)
        self.assertEqual(data['score'], 1)
        self.assertTrue(data['candidates'])
        self.assertTrue(all(
            item['word'].startswith(data['needed_char'])
            for item in data['candidates']))
        self.assertTrue(all(item['bopomofo'] for item in data['chain']))
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_played, 1)

    def test_play_continues_the_chain_with_a_panda_word(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文'], 'word': '文學'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'playing')
        words = [item['word'] for item in data['chain']]
        self.assertEqual(words[:2], ['中文', '文學'])
        self.assertEqual(len(words), 3)
        self.assertTrue(words[2].startswith('學'))
        self.assertEqual(len(set(words)), 3)
        self.assertEqual(data['score'], 3)

    def test_play_rejection_carries_the_reason(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文'], 'word': '蘋果'})
        data = response.json()
        self.assertEqual(data['status'], 'rejected')
        self.assertEqual(data['code'], 'wrong_start')
        self.assertIn('文', data['message'])
        self.assertTrue(data['candidates'])

    def test_student_wins_when_the_panda_has_no_word(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['蘋果'], 'word': '果汁'})
        data = response.json()
        self.assertEqual(data['status'], 'student_wins')
        self.assertEqual(data['score'], 2)
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_won, 1)
        self.assertEqual(record.best_chain_length, 2)

    def test_best_chain_length_persists_across_plays(self):
        self._post(reverse('word_chain_play'), {'chain': ['中文'], 'word': '文學'})
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.best_chain_length, 3)
        # A shorter later chain never lowers the saved best.
        self._post(reverse('word_chain_play'), {'chain': ['蘋果'], 'word': '果汁'})
        record.refresh_from_db()
        self.assertEqual(record.best_chain_length, 3)
        response = self.client.get(reverse('word_chain'))
        self.assertContains(response, 'id="wcBest">3<')

    def test_a_tampered_chain_is_refused(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文', '蘋果'], 'word': '果汁'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(WordChainRecord.objects.filter(
            student=self.user, best_chain_length__gte=3).exists())


class WordChainAccessTests(TestCase):
    def setUp(self):
        _seed()

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse('word_chain'))
        self.assertEqual(response.status_code, 302)

    def test_non_subscriber_is_blocked(self):
        user = CustomUser.objects.create_user(
            email='free2@example.com', password='<redacted>', first_name='Free', last_name='User')
        self.client.force_login(user)
        response = self.client.get(reverse('word_chain'))
        self.assertNotEqual(response.status_code, 200)
        response = self.client.post(reverse('word_chain_new'))
        self.assertNotEqual(response.status_code, 200)

    def test_dashboard_shows_the_word_chain_card(self):
        user = _subscriber('dash@example.com')
        self.client.force_login(user)
        response = self.client.get(reverse('student_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Word Chain 接龍遊戲')
        self.assertContains(response, 'word-chain-dashboard-card')
        self.assertContains(response, reverse('word_chain'))
