"""Tests for the Word Chain 接龍遊戲 game."""
import json
from decimal import Decimal
from unittest import mock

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
# plus 蘋果→果汁, where 果汁 ends in 汁 — the site has no 汁 word, so
# the panda must fall back to the dictionary there — and 汽車→車轍,
# where 轍 starts no word in either source (a true dead end).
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
    ('心情', 'xin qing', 'mood'),
    ('汽車', 'qi che', 'car'),
    ('車轍', 'che zhe', 'wheel rut'),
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
        # 龍蝦蝦 is in neither the site vocabulary nor the dictionary.
        _row, error = wc.validate_play(self.pool, ['中文'], '龍蝦蝦')
        self.assertEqual(error['code'], 'unknown_word')
        self.assertIn("isn't a word we can verify", error['message'])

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

    def test_panda_falls_back_to_the_dictionary(self):
        # The site pool has no 汁 word, but the dictionary does.
        reply = wc.panda_reply(self.pool, ['蘋果', '果汁'])
        self.assertIsNotNone(reply)
        self.assertTrue(reply.word.startswith('汁'))
        self.assertEqual(reply.source, 'dictionary')

    def test_panda_concedes_only_when_both_sources_are_empty(self):
        # 轍 starts no word in the site pool or the dictionary.
        self.assertIsNone(wc.panda_reply(self.pool, ['汽車', '車轍']))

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
        error = wc.validate_chain(self.pool, ['中文', '龍蝦蝦'])
        self.assertEqual(error['code'], 'unknown_word')

    def test_level_scope_is_cumulative(self):
        Vocabulary.objects.create(
            word='文化', pinyin='wen hua', english_translation='culture',
            meaning='culture', level='level2', visibility='all')
        # The Level 1 pool excludes the Level 2 site word; the Level 2
        # pool includes it and validation returns the site row itself.
        self.assertNotIn('文化', {(row.word or '') for row in self.pool})
        advanced = _subscriber('logic2@example.com', level='level2')
        pool2 = wc.load_pool(advanced)
        self.assertIn('文化', {(row.word or '') for row in pool2})
        row, error = wc.validate_play(pool2, ['中文'], '文化')
        self.assertIsNone(error)
        self.assertEqual(row.word, '文化')
        self.assertIsInstance(row, Vocabulary)

    def test_group_restricted_words_are_not_in_the_pool(self):
        Vocabulary.objects.create(
            word='文具', pinyin='wen ju', english_translation='stationery',
            meaning='stationery', level='level1', visibility='groups')
        self.assertNotIn('文具', {(row.word or '') for row in wc.load_pool(self.user)})


class WordChainFallbackTests(TestCase):
    """The CC-CEDICT fallback: real words beyond the site vocabulary."""

    def setUp(self):
        self.user = _subscriber('fallback@example.com')
        _seed()
        self.pool = wc.load_pool(self.user)

    def test_the_live_case_qinggan_after_xinqing(self):
        # Cece's live game, Dec 8 2026: the panda played 心情 and her
        # 情感 was rejected for not being site vocabulary. It is a
        # real word and must now be accepted from the dictionary.
        entry, error = wc.validate_play(self.pool, ['心情'], '情感')
        self.assertIsNone(error)
        self.assertEqual(entry.word, '情感')
        self.assertEqual(entry.source, 'dictionary')
        data = wc.serialize(entry)
        self.assertEqual(data['pinyin'], 'qíng gǎn')
        self.assertEqual(data['bopomofo'], 'ㄑㄧㄥˊ ㄍㄢˇ')
        self.assertEqual(data['meaning'], 'feeling')
        self.assertEqual(data['source'], 'dictionary')

    def test_site_word_still_wins_over_the_dictionary(self):
        entry, error = wc.validate_play(self.pool, ['中文'], '文學')
        self.assertIsNone(error)
        self.assertIsInstance(entry, Vocabulary)

    def test_dictionary_word_with_wrong_start_is_rejected(self):
        _entry, error = wc.validate_play(self.pool, ['中文'], '情感')
        self.assertEqual(error['code'], 'wrong_start')
        self.assertEqual(error['needed'], '文')

    def test_dictionary_word_cannot_repeat_in_a_chain(self):
        _entry, error = wc.validate_play(self.pool, ['心情', '情感'], '情感')
        self.assertEqual(error['code'], 'already_used')

    def test_nonsense_is_in_neither_source(self):
        for bogus in ('龍蝦蝦', '書書書', '貓狗貓'):
            _entry, error = wc.validate_play(self.pool, ['中文'], bogus)
            self.assertEqual(error['code'], 'unknown_word', bogus)

    def test_simplified_play_is_accepted_as_traditional(self):
        # 情绪 is the Simplified form of 情緒; typed input is converted
        # (OpenCC s2tw, as elsewhere on the site) and the chain takes
        # the Traditional form.
        entry, error = wc.validate_play(self.pool, ['心情'], '情绪')
        self.assertIsNone(error)
        self.assertEqual(entry.word, '情緒')

    def test_candidates_come_from_the_dictionary_when_site_has_none(self):
        found = wc.candidates(self.pool, '情', {'心情'})
        self.assertTrue(found)
        self.assertTrue(all(item['word'].startswith('情') for item in found))
        self.assertTrue(all(item['source'] == 'dictionary' for item in found))
        self.assertTrue(all(item['bopomofo'] for item in found))

    def test_candidates_still_prefer_the_site_pool(self):
        found = wc.candidates(self.pool, '學', {'學生'})
        self.assertEqual({item['word'] for item in found}, {'學校'})
        self.assertTrue(all(item['source'] == 'site' for item in found))

    def test_chain_validation_accepts_dictionary_words(self):
        self.assertIsNone(wc.validate_chain(self.pool, ['心情', '情感']))
        error = wc.validate_chain(self.pool, ['心情', '龍蝦蝦'])
        self.assertEqual(error['code'], 'unknown_word')


class WordChainDeadEndTests(TestCase):
    """Dead ends and the dictionary pick filter (Cece's live trap,
    Dec 8 2026: …苗裔 → 裔胄 → 胄裔 left her needing a 裔 word; the
    only one in the whole dictionary, 裔胄, was already used, yet the
    game rejected her 裔族 pointing at suggestions that did not
    exist, and the round never ended)."""

    def setUp(self):
        self.user = _subscriber('deadend@example.com')
        _seed()
        self.pool = wc.load_pool(self.user)

    def test_has_continuation_checks_the_full_pool(self):
        # 情 has no site word in the seed pool but many dictionary ones.
        self.assertTrue(wc.has_continuation(self.pool, '情', {'心情'}))
        # 轍 starts nothing in either source.
        self.assertFalse(wc.has_continuation(self.pool, '轍', {'汽車', '車轍'}))

    def test_the_yi_dead_end(self):
        # 裔胄 is the ONLY 裔 word in the dictionary index: while it is
        # unused the round is playable; once used, 裔 is a dead end.
        self.assertTrue(wc.has_continuation(self.pool, '裔', set()))
        self.assertFalse(wc.has_continuation(self.pool, '裔', {'裔胄'}))

    def test_candidates_relax_the_filter_rather_than_hide_words(self):
        # Every 伢 word in the dictionary is a dialect entry, so the
        # ordinary-word filter empties the pick list — but 伢子 is a
        # legally playable word and must still be suggested.
        found = wc.candidates(self.pool, '伢', set())
        self.assertTrue(found)
        self.assertTrue(all(item['word'].startswith('伢') for item in found))
        self.assertTrue(all(item['source'] == 'dictionary' for item in found))
        for item in found:
            self.assertIsNotNone(wc.resolve(self.pool, item['word']))

    def test_panda_relaxes_the_filter_before_conceding(self):
        # Only the chain's last character matters to the panda's pick:
        # left with 伢 it must play a (dialect-filtered) dictionary
        # word rather than concede while playable words exist.
        reply = wc.panda_reply(self.pool, ['大伢'])
        self.assertIsNotNone(reply)
        self.assertTrue(reply.word.startswith('伢'))
        self.assertEqual(reply.source, 'dictionary')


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

    def test_student_wins_when_neither_source_has_a_word(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['汽車'], 'word': '車轍'})
        data = response.json()
        self.assertEqual(data['status'], 'student_wins')
        self.assertEqual(data['score'], 2)
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_won, 1)
        self.assertEqual(record.best_chain_length, 2)

    def test_panda_uses_the_dictionary_when_the_site_runs_out(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['蘋果'], 'word': '果汁'})
        data = response.json()
        self.assertEqual(data['status'], 'playing')
        words = [item['word'] for item in data['chain']]
        self.assertEqual(words[:2], ['蘋果', '果汁'])
        self.assertTrue(words[2].startswith('汁'))
        self.assertEqual(data['chain'][2]['source'], 'dictionary')

    def test_play_accepts_a_real_word_beyond_site_vocabulary(self):
        # The live case: panda's 心情, the student's 情感.
        # The panda's dictionary draw is stubbed to 感謝: left random,
        # it can pick a trapping word (感喟 — no word starts with 喟),
        # which legitimately ends the round as a dead end under the
        # dead-end rule; that is not what this test is about.
        with mock.patch.object(
                wc, 'panda_reply',
                return_value=wc.word_chain_dict.lookup('感謝')):
            response = self._post(reverse('word_chain_play'), {
                'chain': ['心情'], 'word': '情感'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'playing')
        played = data['chain'][1]
        self.assertEqual(played['word'], '情感')
        self.assertEqual(played['source'], 'dictionary')
        self.assertEqual(played['pinyin'], 'qíng gǎn')
        self.assertEqual(played['bopomofo'], 'ㄑㄧㄥˊ ㄍㄢˇ')
        self.assertEqual(played['meaning'], 'feeling')
        # The panda answers from 感.
        self.assertEqual(data['chain'][2]['word'], '感謝')
        self.assertTrue(data['chain'][2]['word'].startswith('感'))

    def test_play_rejects_a_word_in_neither_source(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['心情'], 'word': '龍蝦蝦'})
        data = response.json()
        self.assertEqual(data['status'], 'rejected')
        self.assertEqual(data['code'], 'unknown_word')
        self.assertIn("isn't a word we can verify", data['message'])
        # The student is not stuck: dictionary candidates are offered.
        self.assertTrue(data['candidates'])
        self.assertTrue(all(
            item['source'] == 'dictionary' for item in data['candidates']))

    def test_a_chain_holding_a_dictionary_word_validates(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['心情', '情感'], 'word': '感謝'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        words = [item['word'] for item in data['chain']]
        self.assertEqual(words[:3], ['心情', '情感', '感謝'])

    def test_a_tampered_chain_with_a_fake_word_is_refused(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['心情', '龍蝦蝦'], 'word': '感謝'})
        self.assertEqual(response.status_code, 400)

    def test_best_chain_length_persists_across_plays(self):
        self._post(reverse('word_chain_play'), {'chain': ['中文'], 'word': '文學'})
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.best_chain_length, 3)
        # A shorter later chain never lowers the saved best.
        self._post(reverse('word_chain_play'), {'chain': ['汽車'], 'word': '車轍'})
        record.refresh_from_db()
        self.assertEqual(record.best_chain_length, 3)
        response = self.client.get(reverse('word_chain'))
        self.assertContains(response, 'id="wcBest">3<')

    def test_cece_live_case_the_yi_trap_ends_the_round(self):
        # Her chain: 苗裔 → 裔胄 → 胄裔 (all dictionary words). The
        # only 裔 word anywhere, 裔胄, is used, so her 裔族 play must
        # end the round as a dead end — not a rejection pointing at
        # suggestions that do not exist.
        response = self._post(reverse('word_chain_play'), {
            'chain': ['苗裔', '裔胄', '胄裔'], 'word': '裔族'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'dead_end')
        self.assertNotIn('suggested', data['message'])
        self.assertIn('裔', data['message'])
        self.assertIn('new game', data['message'].lower())
        self.assertEqual(data['score'], 3)
        self.assertEqual([item['word'] for item in data['chain']],
                         ['苗裔', '裔胄', '胄裔'])
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_won, 0)
        self.assertEqual(record.best_chain_length, 3)

    def test_rejection_with_no_suggestions_never_mentions_them(self):
        # Defensive: if a rejection is ever built with an empty
        # suggestion list, its message must not point at suggestions.
        with mock.patch.object(wc, 'candidates', return_value=[]):
            response = self._post(reverse('word_chain_play'), {
                'chain': ['中文'], 'word': '龍蝦蝦'})
        data = response.json()
        self.assertEqual(data['status'], 'rejected')
        self.assertEqual(data['candidates'], [])
        self.assertNotIn('suggested', data['message'])

    def test_a_tampered_chain_is_refused(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文', '蘋果'], 'word': '果汁'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(WordChainRecord.objects.filter(
            student=self.user, best_chain_length__gte=3).exists())


class WordChainDeadEndViewTests(TestCase):
    """The round ends the moment the panda's word leaves the student
    no legal move. A four-word pool makes the panda's reply the only
    possible one: 學車 can only be answered by 車轍, and 轍 starts
    nothing anywhere."""

    def setUp(self):
        self.user = _subscriber('trap@example.com')
        for word, pinyin, meaning in [
                ('中文', 'zhong wen', 'Chinese language'),
                ('文學', 'wen xue', 'literature'),
                ('學車', 'xue che', 'learn to drive'),
                ('車轍', 'che zhe', 'wheel rut')]:
            Vocabulary.objects.create(
                word=word, pinyin=pinyin, english_translation=meaning,
                meaning=meaning, level='level1', visibility='all')
        self.client.force_login(self.user)

    def _post(self, url, payload):
        return self.client.post(
            url, data=json.dumps(payload), content_type='application/json')

    def test_panda_word_that_traps_the_student_ends_the_round(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文', '文學'], 'word': '學車'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'dead_end')
        self.assertEqual([item['word'] for item in data['chain']],
                         ['中文', '文學', '學車', '車轍'])
        self.assertEqual(data['score'], 4)
        self.assertIn('車轍', data['message'])
        self.assertIn('轍', data['message'])
        self.assertIn('new game', data['message'].lower())
        # A lost round is recorded as played out, never as a win.
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_won, 0)
        self.assertEqual(record.best_chain_length, 4)

    def test_play_attempted_in_a_dead_end_state_ends_the_round(self):
        response = self._post(reverse('word_chain_play'), {
            'chain': ['中文', '文學', '學車', '車轍'], 'word': '轍環'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'dead_end')
        self.assertNotIn('suggested', data['message'])
        record = WordChainRecord.objects.get(student=self.user)
        self.assertEqual(record.games_won, 0)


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
