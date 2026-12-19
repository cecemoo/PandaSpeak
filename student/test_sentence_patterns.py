"""Tests for the redesigned Sentence section: patterns, situations,
substitution drills, and the make-your-own-sentence builder."""
import json
import os
from decimal import Decimal
from unittest import mock

import requests
from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from student.models import AIConversationUsage, LearnedItem, StudentSentence
from student.sentence_correction import (
    SENTENCE_CHECK_DAILY_LIMIT, validate_words,
)
from subscription.models import Subscription
from teacher.models import (
    PatternOption, Sentence, SentenceCategory, SentencePattern,
    Vocabulary, VocabularyCategory,
)
from teacher.sentence_patterns import (
    compose, compose_pinyin, compose_multi, compose_pinyin_multi,
    composer_payload_for_pattern, composer_payload_for_sentence,
    derive_multi_segment_patterns,
    derive_patterns, ensure_sentence_patterns, frame_is_valid,
    pattern_payload,
)


def _user(email, subscribed=True, level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat', last_name='Student')
    user.learning_level = level
    user.save()
    if subscribed:
        Subscription.objects.create(
            user=user, subscription_plan='Base',
            subscription_cost=Decimal('15.00'), is_active=True)
    return user


def _sentence(text, pinyin, translation, category, level='level1'):
    return Sentence.objects.create(
        text=text, pinyin=pinyin, translation=translation,
        category=category, level=level, visibility='all')


class SentencePatternSetup(TestCase):
    def setUp(self):
        self.user = _user('learner@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Daily Conversation')
        self.sentences = [
            _sentence('我喜歡咖啡。', 'Wǒ xǐhuān kāfēi.', 'I like coffee.', self.category),
            _sentence('我喜歡茶。', 'Wǒ xǐhuān chá.', 'I like tea.', self.category),
            _sentence('我喜歡音樂。', 'Wǒ xǐhuān yīnyuè.', 'I like music.', self.category),
            _sentence('我喜歡朋友。', 'Wǒ xǐhuān péngyǒu.', 'I like friends.', self.category),
        ]
        self.coffee = Vocabulary.objects.create(
            word='咖啡', pinyin='kāfēi', english_translation='coffee',
            meaning='coffee', level='level1', visibility='all')
        self.rocket = Vocabulary.objects.create(
            word='火箭', pinyin='huǒjiàn', english_translation='rocket',
            meaning='rocket', level='level1', visibility='all')


class PatternDerivationTests(SentencePatternSetup):
    def test_shared_frame_becomes_a_pattern_with_real_options(self):
        derive_patterns()
        pattern = SentencePattern.objects.get(frame='我喜歡…')
        option_texts = set(pattern.options.values_list('text', flat=True))
        self.assertTrue({'咖啡', '茶', '音樂', '朋友'} <= option_texts)
        self.assertEqual(pattern.examples.count(), 4)
        self.assertEqual(pattern.category, self.category)

    def test_seed_time_substitution_set(self):
        ensure_sentence_patterns()
        pattern = SentencePattern.objects.get(frame='…我很忙')
        option_texts = list(
            pattern.options.order_by('order').values_list('text', flat=True))
        self.assertEqual(option_texts, ['今天', '昨天', '明天', '最近'])
        self.assertTrue(
            Sentence.objects.filter(text='今天我很忙。').exists())

    def test_compose_and_pinyin_rebuild(self):
        self.assertEqual(compose('…我很忙', '昨天'), '昨天我很忙')
        self.assertEqual(compose('我喜歡…', '咖啡'), '我喜歡咖啡')
        self.assertEqual(
            compose_pinyin('… wǒ hěn máng.', 'zuótiān'),
            'zuótiān wǒ hěn máng.')

    def test_drill_payload_rebuilds_sentences(self):
        ensure_sentence_patterns()
        pattern = SentencePattern.objects.get(frame='…我很忙')
        payload = pattern_payload(pattern)
        by_text = {opt['text']: opt for opt in payload['options']}
        self.assertEqual(by_text['昨天']['full_text'], '昨天我很忙')
        self.assertEqual(
            by_text['昨天']['full_pinyin'], 'zuótiān wǒ hěn máng.')
        self.assertEqual(by_text['今天']['full_text'], '今天我很忙')


class PatternPageTests(SentencePatternSetup):
    def test_patterns_page_lists_seeded_and_derived_patterns(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '我喜歡…')
        self.assertContains(response, '…我很忙')
        # The substitution chips for Cece's time-word set are offered.
        self.assertContains(response, '昨天')
        # Situations are the existing categories.
        self.assertContains(response, 'Daily Conversation')

    def test_category_page_shows_patterns_and_examples_side_panel(self):
        response = self.client.get(
            reverse('sentence_category_page', args=[self.category.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Examples')
        self.assertContains(response, '我喜歡…')
        # The existing saved sentences are still there as examples.
        self.assertContains(response, '我喜歡咖啡。')
        self.assertContains(response, '我喜歡茶。')

    def test_category_page_level_gating_unchanged(self):
        level2_sentence = _sentence(
            '我喜歡打籃球。', 'Wǒ xǐhuān dǎ lánqiú.', 'I like basketball.',
            self.category, level='level2')
        response = self.client.get(
            reverse('sentence_category_page', args=[self.category.id]),
            {'level': 'level1'})
        self.assertNotContains(response, level2_sentence.text)
        response = self.client.get(
            reverse('sentence_category_page', args=[self.category.id]),
            {'level': 'level2'})
        self.assertContains(response, level2_sentence.text)


class SentenceBuilderTests(SentencePatternSetup):
    def setUp(self):
        super().setUp()
        ensure_sentence_patterns()
        self.pattern = SentencePattern.objects.get(frame='我喜歡…')

    def test_save_sentence_from_learned_vocabulary(self):
        LearnedItem.objects.create(student=self.user, vocabulary=self.coffee)
        response = self.client.post(reverse('save_student_sentence'), {
            'pattern_id': self.pattern.id,
            'vocabulary_id': self.coffee.id,
        })
        self.assertRedirects(response, reverse('sentence_patterns'))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '我喜歡咖啡')
        self.assertEqual(saved.composed_pinyin, 'Wǒ xǐhuān kāfēi')
        self.assertEqual(saved.filler_text, '咖啡')

    def test_builder_rejects_vocabulary_not_learned(self):
        response = self.client.post(reverse('save_student_sentence'), {
            'pattern_id': self.pattern.id,
            'vocabulary_id': self.rocket.id,
        })
        self.assertRedirects(response, reverse('sentence_patterns'))
        self.assertFalse(StudentSentence.objects.exists())

    def test_saved_sentence_is_listed_on_patterns_page(self):
        LearnedItem.objects.create(student=self.user, vocabulary=self.coffee)
        self.client.post(reverse('save_student_sentence'), {
            'pattern_id': self.pattern.id,
            'vocabulary_id': self.coffee.id,
        })
        response = self.client.get(reverse('sentence_patterns'))
        self.assertContains(response, '我喜歡咖啡')
        self.assertContains(response, 'My Sentences')

    def test_learned_vocabulary_chips_show_bopomofo_and_pinyin(self):
        # Word chips render client-side from JSON payloads; the
        # learned-vocabulary chips served for them must carry each
        # word's BoPoMoFo and Pinyin.
        LearnedItem.objects.create(student=self.user, vocabulary=self.coffee)
        response = self.client.get(
            reverse('sentence_free_build_words'),
            {'category_id': self.category.id})
        chip = response.json()['learned'][0]
        self.assertEqual(chip['word'], '咖啡')
        self.assertEqual(chip['zhuyin'], 'ㄎㄚ ㄈㄟ')
        self.assertEqual(chip['pinyin'], 'kāfēi')

    def test_delete_own_sentence(self):
        saved = StudentSentence.objects.create(
            student=self.user, pattern=self.pattern, frame_text='我喜歡…',
            filler_text='咖啡', composed_text='我喜歡咖啡')
        self.client.post(reverse('delete_student_sentence', args=[saved.id]))
        self.assertFalse(StudentSentence.objects.exists())


class MultiSegmentComposerSetup(TestCase):
    """Sentences that differ in two places at once:

    今天/明天 × 我/他 × 咖啡/茶 — so a frame can offer both a time
    word slot and an object slot, and 牛奶 (same category as 咖啡/茶)
    is the student's own learned word that fits the object slot.
    """

    def setUp(self):
        self.user = _user('composer@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Daily Conversation')
        self.food = VocabularyCategory.objects.create(
            category_name='Food and Dining')

        def vocab(word, pinyin, category=None, translation=''):
            return Vocabulary.objects.create(
                word=word, pinyin=pinyin,
                english_translation=translation, meaning=translation or word,
                level='level1', visibility='all', category=category)

        vocab('今天', 'jīntiān')
        vocab('明天', 'míngtiān')
        self.yesterday = vocab('昨天', 'zuótiān')
        vocab('我', 'wǒ')
        vocab('他', 'tā')
        vocab('喜歡', 'xǐhuān')
        vocab('咖啡', 'kāfēi', self.food, 'coffee')
        vocab('茶', 'chá', self.food, 'tea')
        self.milk = vocab('牛奶', 'niúnǎi', self.food, 'milk')
        self.rocket = vocab('火箭', 'huǒjiàn')

        self.s1 = _sentence(
            '今天我喜歡咖啡。', 'Jīntiān wǒ xǐhuān kāfēi.', 'I like coffee today.',
            self.category)
        _sentence('明天我喜歡茶。', 'Míngtiān wǒ xǐhuān chá.', 'I like tea tomorrow.',
                  self.category)
        _sentence('今天他喜歡茶。', 'Jīntiān tā xǐhuān chá.', 'He likes tea today.',
                  self.category)
        _sentence('明天他喜歡咖啡。', 'Míngtiān tā xǐhuān kāfēi.', 'He likes coffee tomorrow.',
                  self.category)


class MultiSegmentDerivationTests(MultiSegmentComposerSetup):
    def test_multi_segment_frame_derived_from_real_sentences(self):
        derive_multi_segment_patterns()
        pattern = SentencePattern.objects.get(frame='…我喜歡…')
        first = set(pattern.options.filter(segment=0)
                    .values_list('text', flat=True))
        second = set(pattern.options.filter(segment=1)
                     .values_list('text', flat=True))
        self.assertTrue({'今天', '明天'} <= first)
        self.assertTrue({'咖啡', '茶'} <= second)
        self.assertEqual(pattern.examples.count(), 2)

    def test_compose_multi_rebuilds_text_and_pinyin(self):
        self.assertEqual(
            compose_multi('…我喜歡…', ['昨天', '茶']), '昨天我喜歡茶')
        self.assertEqual(
            compose_pinyin_multi('… wǒ xǐhuān …', ['zuótiān', 'chá']),
            'zuótiān wǒ xǐhuān chá')


class ComposerDataTests(MultiSegmentComposerSetup):
    def test_sentence_payload_offers_attested_time_words_and_category_words(self):
        payload = composer_payload_for_sentence(self.s1, [])
        by_original = {s['original']: s for s in payload['segments']}
        self.assertEqual(payload['frame'], '…我喜歡…')
        time_options = {o['text'] for o in by_original['今天']['options']}
        # Only time words attested for this frame by a real
        # sentence: 今天 (this sentence) and 明天 (明天我喜歡茶
        # analyses to the same frame …我喜歡…). The old global
        # fallback also offered 昨天/最近, which no sentence in
        # this frame uses — they are gone.
        self.assertEqual(time_options, {'今天', '明天'})
        food_options = {o['text'] for o in by_original['咖啡']['options']}
        self.assertTrue({'咖啡', '茶', '牛奶'} <= food_options)

    def test_sentence_payload_marks_learned_words(self):
        LearnedItem.objects.create(student=self.user, vocabulary=self.milk)
        response = self.client.get(
            reverse('sentence_composer_data'),
            {'sentence_id': self.s1.id})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        food = next(s for s in payload['segments'] if s['original'] == '咖啡')
        milk = next(o for o in food['options'] if o['text'] == '牛奶')
        self.assertTrue(milk['learned'])
        self.assertEqual(milk['zhuyin'], 'ㄋㄧㄡˊ ㄋㄞˇ')

    def test_pattern_payload_fits_learned_words_into_segments(self):
        derive_multi_segment_patterns()
        pattern = SentencePattern.objects.get(frame='…我喜歡…')
        # Fitted learned words join a pattern's options from Level 2
        # up; the derived fixture pattern is Level 1 (its sentences
        # are), so promote it to exercise the Level 2 set.
        pattern.level = 'level2'
        pattern.save()
        LearnedItem.objects.create(student=self.user, vocabulary=self.milk)
        response = self.client.get(
            reverse('sentence_composer_data'), {'pattern_id': pattern.id})
        payload = response.json()
        self.assertEqual(payload['level'], 'level2')
        second = payload['segments'][1]
        milk = next(o for o in second['options'] if o['text'] == '牛奶')
        self.assertTrue(milk['learned'])
        first_texts = {o['text'] for o in payload['segments'][0]['options']}
        self.assertTrue({'今天', '明天'} <= first_texts)

    def test_patterns_page_loads_example_into_composer(self):
        response = self.client.get(
            reverse('sentence_patterns'), {'sentence': self.s1.id})
        self.assertEqual(response.status_code, 200)
        initial = response.context['initial_composer']
        self.assertIsNotNone(initial)
        self.assertEqual(initial['frame'], '…我喜歡…')
        self.assertEqual(initial['source_sentence_id'], self.s1.id)
        self.assertEqual(len(initial['segments']), 2)
        self.assertContains(response, 'initial-composer-data')

    def test_composer_data_requires_login_and_subscription(self):
        self.client.logout()
        response = self.client.get(
            reverse('sentence_composer_data'), {'sentence_id': self.s1.id})
        self.assertEqual(response.status_code, 302)
        free = _user('composer-free@example.com', subscribed=False)
        self.client.force_login(free)
        response = self.client.get(
            reverse('sentence_composer_data'), {'sentence_id': self.s1.id})
        self.assertRedirects(
            response, reverse('subscription_plans'),
            fetch_redirect_response=False)


class ComposerSaveTests(MultiSegmentComposerSetup):
    def setUp(self):
        super().setUp()
        derive_multi_segment_patterns()
        self.pattern = SentencePattern.objects.get(frame='…我喜歡…')

    def _save(self, **fields):
        return self.client.post(reverse('save_student_sentence'), fields)

    def test_save_changes_two_words_in_one_sentence(self):
        # 明天 is a segment-0 option; 茶 is a segment-1 option.
        response = self._save(
            pattern_id=self.pattern.id,
            selections=json.dumps([
                {'segment': 0, 'text': '明天'},
                {'segment': 1, 'text': '茶'},
            ]))
        self.assertRedirects(response, reverse('sentence_patterns'))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '明天我喜歡茶')
        self.assertEqual(saved.fillers, ['明天', '茶'])
        self.assertEqual(saved.filler_text, '明天 + 茶')
        self.assertIn('míngtiān', saved.composed_pinyin)
        self.assertIn('chá', saved.composed_pinyin)
        self.assertEqual(saved.pattern, self.pattern)

    def test_save_learned_word_swapped_in_from_tray(self):
        # 昨天 is not one of this pattern's options, but the student
        # has learned it, so the "my words" tray rule allows it.
        LearnedItem.objects.create(
            student=self.user, vocabulary=self.yesterday)
        self._save(
            pattern_id=self.pattern.id,
            selections=json.dumps([
                {'segment': 0, 'text': '昨天'},
                {'segment': 1, 'text': '茶'},
            ]))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '昨天我喜歡茶')
        self.assertEqual(saved.fillers, ['昨天', '茶'])
        self.assertIn('zuótiān', saved.composed_pinyin)

    def test_save_any_learned_word_from_tray(self):
        LearnedItem.objects.create(student=self.user, vocabulary=self.rocket)
        self._save(
            pattern_id=self.pattern.id,
            selections=json.dumps([
                {'segment': 0, 'text': '今天'},
                {'segment': 1, 'text': '火箭'},
            ]))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '今天我喜歡火箭')

    def test_save_rejects_word_neither_offered_nor_learned(self):
        self._save(
            pattern_id=self.pattern.id,
            selections=json.dumps([
                {'segment': 0, 'text': '今天'},
                {'segment': 1, 'text': '火箭'},
            ]))
        self.assertFalse(StudentSentence.objects.exists())

    def test_save_from_example_sentence_records_source(self):
        # 明天 is attested for this frame (明天我喜歡茶); 昨天 is not
        # offered for it any more, so the attested swap is used here.
        self._save(
            source_sentence_id=self.s1.id,
            selections=json.dumps([
                {'segment': 0, 'text': '明天'},
                {'segment': 1, 'text': '牛奶'},
            ]))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '明天我喜歡牛奶')
        self.assertEqual(saved.fillers, ['明天', '牛奶'])
        self.assertEqual(saved.source_sentence, self.s1)
        self.assertIn('niúnǎi', saved.composed_pinyin)

    def test_saved_multi_sentence_listed_and_deletable(self):
        self._save(
            pattern_id=self.pattern.id,
            selections=json.dumps([
                {'segment': 0, 'text': '明天'},
                {'segment': 1, 'text': '茶'},
            ]))
        response = self.client.get(reverse('sentence_patterns'))
        self.assertContains(response, '明天我喜歡茶')
        saved = StudentSentence.objects.get(student=self.user)
        self.client.post(reverse('delete_student_sentence', args=[saved.id]))
        self.assertFalse(StudentSentence.objects.exists())


class StrictFitComposerTests(TestCase):
    """Cece's case (Dec 19, 2026): loaded from 他長得很高, the 長
    slot was offered random learned words （令人咋舌, 一地雞毛, …)
    and produced 他令人咋舌得很高. A word may be offered for a slot
    only when it shares the anchor word's role — same vocabulary
    category AND same subcategory (the word class)."""

    def setUp(self):
        self.user = _user('strict@example.com', level='level2')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Daily Life')
        self.desc = VocabularyCategory.objects.create(
            category_name='Descriptions')

        def vocab(word, pinyin, subcategory=None, category=None,
                  translation=''):
            return Vocabulary.objects.create(
                word=word, pinyin=pinyin,
                english_translation=translation,
                meaning=translation or word, level='level2',
                visibility='all', category=category,
                subcategory=subcategory or '')

        vocab('他', 'tā', translation='he')
        self.grow = vocab('長', 'zhǎng', 'Verbs', self.desc, 'to grow')
        self.tall = vocab('高', 'gāo', 'Adjectives', self.desc, 'tall')
        self.laugh = vocab('笑', 'xiào', 'Verbs', self.desc, 'to laugh')
        self.mess = vocab('一地雞毛', 'yí dì jī máo', 'Idioms', self.desc,
                          'a complete mess')
        self.speechless = vocab(
            '令人咋舌', 'lìng rén zé shé', 'Idioms', self.desc,
            'tongue-tying')
        self.cheap = vocab('便宜', 'piányi', 'Adjectives', self.desc,
                           'cheap')
        # The student has learned the fitting verb AND the junk.
        for word in (self.laugh, self.mess, self.speechless):
            LearnedItem.objects.create(student=self.user, vocabulary=word)
        self.sentence = _sentence(
            '他長得很高。', 'Tā zhǎng de hěn gāo.', 'He is very tall.',
            self.category, level='level2')

    def test_long_slot_offers_only_verb_role_words(self):
        payload = composer_payload_for_sentence(self.sentence, [])
        by_original = {s['original']: s for s in payload['segments']}
        long_options = {o['text'] for o in by_original['長']['options']}
        # 笑 shares 長's role (Descriptions + Verbs); the idioms and
        # the adjective do not, learned or not.
        self.assertEqual(long_options, {'長', '笑'})

    def test_adjective_slot_offers_adjective_role_words(self):
        response = self.client.get(
            reverse('sentence_composer_data'),
            {'sentence_id': self.sentence.id})
        payload = response.json()
        by_original = {s['original']: s for s in payload['segments']}
        tall_options = {o['text'] for o in by_original['高']['options']}
        self.assertEqual(tall_options, {'高', '便宜'})


class TimeAttestationTests(TestCase):
    """Cece's case (Dec 19, 2026): the 祝你…愉快 pattern card
    offered 今天/昨天/明天/最近 for its time slot, but a wish cannot
    point at yesterday. A derived frame offers a time word only
    when a real sentence in that frame attests it."""

    def setUp(self):
        self.user = _user('wish@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Wishes')
        self.today = _sentence(
            '祝你今天愉快。', 'Zhù nǐ jīntiān yúkuài.', 'Have a nice day.',
            self.category)
        self.tomorrow = _sentence(
            '祝你明天愉快。', 'Zhù nǐ míngtiān yúkuài.',
            'Have a nice day tomorrow.', self.category)
        _sentence(
            '昨天我們去公園。', 'Zuótiān wǒmen qù gōngyuán.',
            'We went to the park yesterday.', self.category)

    def test_derived_wish_frame_offers_only_attested_time_words(self):
        derive_patterns()
        pattern = SentencePattern.objects.get(frame='祝你…愉快')
        option_texts = set(pattern.options.values_list('text', flat=True))
        self.assertEqual(option_texts, {'今天', '明天'})

    def test_past_frame_gains_no_unattested_time_words(self):
        derive_patterns()
        pattern = SentencePattern.objects.get(frame='…我們去公園')
        option_texts = set(pattern.options.values_list('text', flat=True))
        self.assertEqual(option_texts, {'昨天'})

    def test_drill_payload_filters_unattested_derived_options(self):
        # Rows created by the old global-set derivation (an option
        # with no attesting sentence) are not offered either.
        pattern = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='derived',
            pinyin='Zhù nǐ … yúkuài.')
        PatternOption.objects.create(
            pattern=pattern, text='今天', pinyin='jīntiān',
            source_sentence=self.today)
        PatternOption.objects.create(
            pattern=pattern, text='昨天', pinyin='zuótiān',
            source_sentence=None)
        payload = pattern_payload(pattern)
        self.assertEqual(
            {o['text'] for o in payload['options']}, {'今天'})
        composer = composer_payload_for_pattern(pattern, [])
        self.assertEqual(
            {o['text'] for o in composer['segments'][0]['options']},
            {'今天'})

    def test_seed_pattern_keeps_its_curated_time_set(self):
        pattern = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='seed',
            pinyin='Zhù nǐ … yúkuài.')
        PatternOption.objects.create(
            pattern=pattern, text='今天', pinyin='jīntiān',
            source_sentence=self.today)
        PatternOption.objects.create(
            pattern=pattern, text='昨天', pinyin='zuótiān',
            source_sentence=None)
        payload = pattern_payload(pattern)
        self.assertEqual(
            {o['text'] for o in payload['options']}, {'今天', '昨天'})

    def test_composer_sentence_payload_time_options_are_attested(self):
        payload = composer_payload_for_sentence(self.today, [])
        self.assertEqual(len(payload['segments']), 1)
        option_texts = {o['text'] for o in payload['segments'][0]['options']}
        self.assertEqual(option_texts, {'今天', '明天'})


class ComposerLevelTests(MultiSegmentComposerSetup):
    """The composer's option sets are differentiated by level:
    Level 1 the pattern's options only, Level 2 plus fitted learned
    words, Level 3 plus the full learned-word tray (kept separate
    from the fitted columns)."""

    def setUp(self):
        super().setUp()
        derive_multi_segment_patterns()
        self.pattern = SentencePattern.objects.get(frame='…我喜歡…')
        LearnedItem.objects.create(student=self.user, vocabulary=self.milk)
        LearnedItem.objects.create(student=self.user, vocabulary=self.rocket)

    def _payload(self):
        response = self.client.get(
            reverse('sentence_composer_data'),
            {'pattern_id': self.pattern.id})
        return response.json()

    def test_level1_shows_pattern_options_only(self):
        payload = self._payload()
        self.assertEqual(payload['level'], 'level1')
        texts = {o['text'] for o in payload['segments'][1]['options']}
        self.assertTrue({'咖啡', '茶'} <= texts)
        self.assertNotIn('牛奶', texts)
        self.assertNotIn('tray_words', payload)

    def test_level2_adds_fitted_learned_words(self):
        self.pattern.level = 'level2'
        self.pattern.save()
        payload = self._payload()
        self.assertEqual(payload['level'], 'level2')
        texts = {o['text'] for o in payload['segments'][1]['options']}
        self.assertIn('牛奶', texts)
        self.assertNotIn('tray_words', payload)

    def test_level3_adds_full_tray_kept_out_of_columns(self):
        self.pattern.level = 'level3'
        self.pattern.save()
        payload = self._payload()
        self.assertEqual(payload['level'], 'level3')
        tray = {w['text'] for w in payload['tray_words']}
        # Every learned word is in the tray, even one that fits no
        # column （火箭） — and it stays out of the fitted columns.
        self.assertTrue({'牛奶', '火箭'} <= tray)
        texts = {o['text'] for o in payload['segments'][1]['options']}
        self.assertIn('牛奶', texts)
        self.assertNotIn('火箭', texts)


class RecordedAudioGatingTests(TestCase):
    """A drill may play a source sentence's recording only when the
    composed sentence is exactly that recorded sentence; otherwise
    the payload carries no recording and Listen synthesises the
    current composed text (Cece, Dec 19, 2026)."""

    def setUp(self):
        self.category = SentenceCategory.objects.create(
            category_name='Daily Conversation')
        self.coffee_sentence = _sentence(
            '我喜歡咖啡。', 'Wǒ xǐhuān kāfēi.', 'I like coffee.',
            self.category)
        self.coffee_sentence.audio_file = 'sentences/coffee.mp3'
        self.coffee_sentence.save()
        self.tea_sentence = _sentence(
            '我喜歡茶。', 'Wǒ xǐhuān chá.', 'I like tea.', self.category)
        self.tea_sentence.audio_file = 'sentences/tea.mp3'
        self.tea_sentence.save()
        self.pattern = SentencePattern.objects.create(
            frame='我喜歡…', level='level1', source='derived',
            pinyin='Wǒ xǐhuān …')

    def test_recording_offered_when_composed_matches_source(self):
        PatternOption.objects.create(
            pattern=self.pattern, text='咖啡', pinyin='kāfēi',
            source_sentence=self.coffee_sentence)
        payload = pattern_payload(self.pattern)
        self.assertTrue(payload['options'][0]['audio_url'])

    def test_recording_withheld_when_composed_differs_from_source(self):
        # The option composes 我喜歡咖啡, but its linked recording is
        # of 我喜歡茶 — playing it would speak the wrong sentence.
        PatternOption.objects.create(
            pattern=self.pattern, text='咖啡', pinyin='kāfēi',
            source_sentence=self.tea_sentence)
        payload = pattern_payload(self.pattern)
        self.assertEqual(payload['options'][0]['audio_url'], '')


class ComposerPageMarkupTests(SentencePatternSetup):
    def test_substitution_table_replaces_tap_first_flow(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        # The confusing two-step instruction is gone; the columns
        # explain themselves.
        self.assertContains(response, 'Pick a word in each column')
        self.assertNotContains(response, 'tap a highlighted word')
        self.assertContains(response, 'id="composer-table"')
        # One shared playback controller drives every Listen button;
        # the old hidden-element recorded-audio path is gone.
        self.assertContains(response, 'PandaSpeech')
        self.assertNotContains(response, 'data-drill-audio')
        self.assertNotContains(response, 'pattern-example-audio')


class ExamplesSidebarTests(MultiSegmentComposerSetup):
    def test_patterns_page_examples_live_in_left_sidebar(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # The sidebar carries the flex order that places it on the
        # left on wide screens; the composer column follows it.
        self.assertIn('order-lg-1" id="examples-sidebar"', content)
        self.assertIn('order-lg-2" id="composer-main"', content)
        sidebar_at = content.index('id="examples-sidebar"')
        sidebar = content[sidebar_at:sidebar_at + 6000]
        self.assertIn('今天我喜歡咖啡。', sidebar)
        self.assertIn('Make my own version', sidebar)
        self.assertIn('id="sentence-composer"', content)

    def test_category_page_examples_live_in_left_sidebar(self):
        response = self.client.get(
            reverse('sentence_category_page', args=[self.category.id]))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('order-lg-1" id="examples-sidebar"', content)
        self.assertIn('order-lg-2" id="situation-patterns"', content)
        # The saved sentences, their modals and the composer link all
        # still live in the sidebar.
        self.assertIn('今天我喜歡咖啡。', content)
        self.assertIn('Make my own version', content)
        self.assertIn(
            reverse('toggle_favorite', args=['sentence', self.s1.id]),
            content)

    def test_patterns_page_examples_intro_readable_on_dark(self):
        response = self.client.get(reverse('sentence_patterns'))
        content = response.content.decode()
        # The note under the Examples heading sits on the page's dark
        # background, so it must not use Bootstrap's .text-muted (a
        # dark gray made for light surfaces, nearly invisible there).
        self.assertIn(
            'class="small text-on-dark">The saved sentences are examples.',
            content)

    def test_patterns_page_examples_grouped_collapsible(self):
        sub = _sentence(
            '我每天喝咖啡。', 'Wǒ měitiān hē kāfēi.', 'I drink coffee daily.',
            self.category)
        sub.subcategory = 'Routines'
        sub.save()
        food = SentenceCategory.objects.create(
            category_name='Food and Dining')
        _sentence('我喜歡吃麵。', 'Wǒ xǐhuān chī miàn.', 'I like noodles.',
                  food)
        drink = _sentence(
            '我喜歡喝茶。', 'Wǒ xǐhuān hē chá.', 'I like drinking tea.', food)
        drink.subcategory = 'Drinks'
        drink.save()
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # One collapsible group per (category, subcategory), each
        # header naming the group and counting its sentences. The
        # uncategorized seed sentence forms a fifth, last group.
        # (Collapse counts are scoped to the sidebar: the main column
        # has collapsible sections and pattern groups of its own.)
        self.assertIn('id="examplesAccordion"', content)
        self.assertEqual(content.count('id="example-group-'), 5)
        sidebar_at = content.index('id="examples-sidebar"')
        sidebar_block = content[
            sidebar_at:content.index('</aside>', sidebar_at)]
        self.assertEqual(sidebar_block.count('data-bs-toggle="collapse"'), 5)
        self.assertIn('Daily Conversation', content)
        self.assertIn('Daily Conversation · Routines', content)
        self.assertIn('Food and Dining · Drinks', content)
        self.assertIn('Other Sentences 其他句子', content)
        self.assertLess(
            content.index('Daily Conversation'),
            content.index('Other Sentences 其他句子'))
        # Only the first sidebar group starts open; the rest start
        # collapsed.
        self.assertEqual(
            sidebar_block.count('accordion-collapse collapse show'), 1)
        self.assertEqual(
            sidebar_block.count('accordion-button collapsed'), 4)
        # Examples still load into the composer from inside a group.
        sidebar_at = content.index('id="examples-sidebar"')
        sidebar = content[sidebar_at:]
        self.assertIn('我喜歡喝茶。', sidebar)
        self.assertIn('Make my own version', sidebar)

    def test_category_page_accordion_for_uncurated_category(self):
        travel = SentenceCategory.objects.create(category_name='Travel')
        _sentence('我想去旅行。', 'Wǒ xiǎng qù lǚxíng.', 'I want to travel.',
                  travel)
        response = self.client.get(
            reverse('sentence_category_page', args=[travel.id]))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # The collapsible topic accordion is available for every
        # category, not only the ones with curated topic lists; the
        # page script groups its sentences by subcategory.
        self.assertIn('id="sentenceTopicAccordion"', content)
        self.assertIn('我想去旅行。', content)


class MainColumnOrganizationTests(SentencePatternSetup):
    """The main (right) column mirrors the Examples sidebar: its
    sections are collapsible, and the pattern cards are organised
    into collapsible groups by situation/category."""

    def _main(self, content):
        main_at = content.index('id="composer-main"')
        return content[main_at:content.index('id="examples-sidebar"')]

    def test_patterns_grouped_by_category_collapsible(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        main = self._main(response.content.decode())
        self.assertIn('id="patternGroupsAccordion"', main)
        # One group per pattern category; the uncategorised seed
        # pattern forms the last, "Other Patterns" group.
        self.assertEqual(main.count('id="pattern-group-'), 2)
        groups_at = main.index('id="patternGroupsAccordion"')
        groups = main[groups_at:main.index('id="mySentencesAccordion"')]
        self.assertLess(
            groups.index('Daily Conversation'),
            groups.index('Other Patterns 其他句型'))
        # Only the first group starts open; the rest start collapsed.
        self.assertEqual(
            groups.count('accordion-collapse collapse show'), 1)
        self.assertEqual(groups.count('accordion-button collapsed'), 1)
        # The drill (card payload + substitution chips) still renders
        # inside the groups.
        self.assertIn('data-pattern-card', groups)
        self.assertIn('pattern-data-', groups)
        self.assertIn('drill-chip', groups)
        # A categorised group keeps the navigation to its situation
        # page (the Everyday Situations links).
        self.assertIn(
            reverse('sentence_category_page', args=[self.category.id]),
            groups)

    def test_main_sections_collapsible_with_composer_open(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        main = self._main(response.content.decode())
        # The composer is the page's main activity: its section
        # starts open and holds the composer card unchanged.
        self.assertIn(
            'id="composer-section" class="accordion-collapse collapse show"',
            main)
        composer_at = main.index('id="composer-section"')
        composer = main[composer_at:main.index('id="freebuildAccordion"')]
        self.assertIn('id="sentence-composer"', composer)
        self.assertIn('id="composer-pattern-select"', composer)
        # Free-build and My Sentences start collapsed, with their
        # controls still rendered inside.
        self.assertIn(
            'id="freebuild-section" class="accordion-collapse collapse"',
            main)
        self.assertIn(
            'id="my-sentences-section" class="accordion-collapse collapse"',
            main)
        freebuild_at = main.index('id="freebuild-section"')
        freebuild = main[freebuild_at:main.index('Learn by Patterns')]
        self.assertIn('id="sentence-freebuild"', freebuild)
        self.assertIn('id="fb-situation-select"', freebuild)


def _fake_openai_response(payload):
    """A Responses-API reply whose output_text is the given JSON."""
    response = mock.Mock()
    response.raise_for_status = mock.Mock()
    response.json.return_value = {
        'output_text': json.dumps(payload),
        'usage': {'input_tokens': 12, 'output_tokens': 24},
    }
    return response


class FreeBuildSetup(TestCase):
    """A Food and Dining situation: 我喜歡咖啡 / 我喜歡茶 are its saved
    sentences; 牛奶 is the student's own learned word."""

    def setUp(self):
        self.user = _user('builder@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Food and Dining')
        self.food = VocabularyCategory.objects.create(
            category_name='Food and Dining')

        def vocab(word, pinyin, translation=''):
            return Vocabulary.objects.create(
                word=word, pinyin=pinyin,
                english_translation=translation,
                meaning=translation or word,
                level='level1', visibility='all', category=self.food)

        vocab('我', 'wǒ', 'I')
        vocab('喜歡', 'xǐhuān', 'to like')
        self.coffee = vocab('咖啡', 'kāfēi', 'coffee')
        vocab('茶', 'chá', 'tea')
        self.milk = vocab('牛奶', 'niúnǎi', 'milk')
        _sentence('我喜歡咖啡。', 'Wǒ xǐhuān kāfēi.', 'I like coffee.',
                  self.category)
        _sentence('我喜歡茶。', 'Wǒ xǐhuān chá.', 'I like tea.',
                  self.category)
        LearnedItem.objects.create(student=self.user, vocabulary=self.milk)

    def _post_json(self, url_name, payload):
        return self.client.post(
            reverse(url_name), data=json.dumps(payload),
            content_type='application/json')


class FreeBuildWordsTests(FreeBuildSetup):
    def test_words_endpoint_offers_situation_and_learned_words(self):
        response = self.client.get(
            reverse('sentence_free_build_words'),
            {'category_id': self.category.id})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        situation = {chip['word'] for chip in data['situation']}
        self.assertTrue({'我', '喜歡', '咖啡', '茶'} <= situation)
        learned = {chip['word'] for chip in data['learned']}
        self.assertEqual(learned, {'牛奶'})
        coffee = next(c for c in data['situation'] if c['word'] == '咖啡')
        self.assertEqual(coffee['zhuyin'], 'ㄎㄚ ㄈㄟ')
        self.assertEqual(coffee['pinyin'], 'kāfēi')

    def test_learned_words_are_not_duplicated_as_situation_words(self):
        LearnedItem.objects.create(student=self.user, vocabulary=self.coffee)
        response = self.client.get(
            reverse('sentence_free_build_words'),
            {'category_id': self.category.id})
        data = response.json()
        self.assertNotIn(
            '咖啡', {chip['word'] for chip in data['situation']})
        self.assertIn(
            '咖啡', {chip['word'] for chip in data['learned']})

    def test_category_page_has_the_free_build_flow(self):
        response = self.client.get(
            reverse('sentence_category_page', args=[self.category.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="sentence-freebuild"')
        self.assertContains(response, 'Build Your Own Sentence')
        self.assertContains(response, 'Check my sentence')
        self.assertContains(
            response, f'data-category-id="{self.category.id}"')

    def test_patterns_page_has_the_free_build_flow(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="sentence-freebuild"')
        self.assertContains(response, 'id="fb-situation-select"')
        self.assertContains(response, 'Food and Dining')


class FreeBuildCheckTests(FreeBuildSetup):
    def test_check_returns_corrected_sentence_and_changes(self):
        fake = _fake_openai_response({
            'corrected': '我喜歡咖啡。',
            'pinyin': 'Wǒ xǐhuān kāfēi.',
            'already_correct': False,
            'changes': ['Moved 「咖啡」 to after 「喜歡」'],
        })
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test'}), \
                mock.patch(
                    'student.sentence_correction.requests.post',
                    return_value=fake) as post:
            response = self._post_json('sentence_free_build_check', {
                'words': ['咖啡', '喜歡', '我'],
                'category_id': self.category.id,
            })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['checked'])
        self.assertEqual(data['original'], '咖啡喜歡我。')
        self.assertEqual(data['corrected'], '我喜歡咖啡。')
        self.assertEqual(data['corrected_pinyin'], 'Wǒ xǐhuān kāfēi.')
        self.assertIn('ㄨㄛˇ', data['corrected_zhuyin'])
        self.assertEqual(
            data['changes'], ['Moved 「咖啡」 to after 「喜歡」'])
        self.assertFalse(data['already_correct'])
        corrected = {t['text']: t['status'] for t in data['diff']['corrected']}
        self.assertEqual(corrected['咖啡'], 'moved')
        self.assertEqual(corrected['喜歡'], 'same')
        self.assertTrue(post.called)
        usage = AIConversationUsage.objects.get(student=self.user)
        self.assertEqual(usage.kind, 'sentence_check')
        self.assertEqual(usage.input_units, 12)

    def test_check_already_correct_passes_through(self):
        fake = _fake_openai_response({
            'corrected': '我喜歡咖啡。',
            'pinyin': 'Wǒ xǐhuān kāfēi.',
            'already_correct': True,
            'changes': [],
        })
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test'}), \
                mock.patch(
                    'student.sentence_correction.requests.post',
                    return_value=fake):
            response = self._post_json('sentence_free_build_check', {
                'words': ['我', '喜歡', '咖啡'],
                'category_id': self.category.id,
            })
        data = response.json()
        self.assertTrue(data['checked'])
        self.assertTrue(data['already_correct'])
        self.assertEqual(data['corrected'], '我喜歡咖啡。')
        self.assertEqual(data['corrected'], data['original'])
        self.assertEqual(data['changes'], [])

    def test_check_ai_failure_keeps_the_students_sentence(self):
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test'}), \
                mock.patch(
                    'student.sentence_correction.requests.post',
                    side_effect=requests.ConnectionError('down')):
            response = self._post_json('sentence_free_build_check', {
                'words': ['咖啡', '喜歡', '我'],
                'category_id': self.category.id,
            })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data['checked'])
        self.assertEqual(data['original'], '咖啡喜歡我。')
        self.assertEqual(data['corrected'], '咖啡喜歡我。')
        self.assertIn('unavailable', data['note'])
        self.assertFalse(AIConversationUsage.objects.exists())

    def test_check_daily_cap_skips_the_ai_call(self):
        for _ in range(SENTENCE_CHECK_DAILY_LIMIT):
            AIConversationUsage.objects.create(
                student=self.user, kind='sentence_check')
        with mock.patch(
                'student.sentence_correction.requests.post') as post:
            response = self._post_json('sentence_free_build_check', {
                'words': ['我', '喜歡', '咖啡'],
                'category_id': self.category.id,
            })
        data = response.json()
        self.assertFalse(data['checked'])
        self.assertEqual(data['corrected'], '我喜歡咖啡。')
        self.assertIn("today's sentence checks", data['note'])
        self.assertFalse(post.called)

    def test_check_rejects_too_many_words(self):
        response = self._post_json('sentence_free_build_check', {
            'words': ['咖啡'] * 31,
            'category_id': self.category.id,
        })
        self.assertEqual(response.status_code, 400)

    def test_check_rejects_words_that_are_not_chips(self):
        response = self._post_json('sentence_free_build_check', {
            'words': ['我', '外星人'],
            'category_id': self.category.id,
        })
        self.assertEqual(response.status_code, 400)

    def test_check_rejects_overlong_sentence(self):
        Vocabulary.objects.create(
            word='四個字詞', pinyin='sì gè zì cí', english_translation='x',
            meaning='x', level='level1', visibility='all')
        response = self._post_json('sentence_free_build_check', {
            'words': ['四個字詞'] * 26,
            'category_id': self.category.id,
        })
        self.assertEqual(response.status_code, 400)

    def test_validate_words_composes_the_sentence(self):
        self.assertEqual(
            validate_words(['我', '喜歡', '咖啡']), '我喜歡咖啡。')
        self.assertIsNone(validate_words([]))
        self.assertIsNone(validate_words('我喜歡咖啡'))


class FreeBuildSaveTests(FreeBuildSetup):
    def test_save_stores_attempt_and_correction(self):
        response = self._post_json('sentence_free_build_save', {
            'original_text': '咖啡喜歡我。',
            'corrected_text': '我喜歡咖啡。',
            'corrected_pinyin': 'Wǒ xǐhuān kāfēi.',
            'changes': ['Moved 「咖啡」 to after 「喜歡」'],
            'category_id': self.category.id,
            'words': ['咖啡', '喜歡', '我'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '我喜歡咖啡。')
        self.assertEqual(saved.composed_pinyin, 'Wǒ xǐhuān kāfēi.')
        self.assertEqual(saved.original_text, '咖啡喜歡我。')
        self.assertEqual(saved.corrected_text, '我喜歡咖啡。')
        self.assertEqual(
            saved.correction_notes, ['Moved 「咖啡」 to after 「喜歡」'])
        self.assertEqual(saved.category, self.category)
        self.assertEqual(saved.fillers, ['咖啡', '喜歡', '我'])

    def test_saved_pair_shows_attempt_and_correction_in_my_sentences(self):
        self._post_json('sentence_free_build_save', {
            'original_text': '咖啡喜歡我。',
            'corrected_text': '我喜歡咖啡。',
            'corrected_pinyin': 'Wǒ xǐhuān kāfēi.',
            'changes': ['Moved 「咖啡」 to after 「喜歡」'],
            'category_id': self.category.id,
            'words': ['咖啡', '喜歡', '我'],
        })
        response = self.client.get(reverse('sentence_patterns'))
        self.assertContains(response, '我喜歡咖啡。')
        self.assertContains(response, 'You wrote:')
        self.assertContains(response, '咖啡喜歡我。')
        self.assertContains(response, 'Moved 「咖啡」 to after 「喜歡」')
        self.assertContains(response, 'Situation: Food and Dining')

    def test_save_requires_a_corrected_sentence(self):
        response = self._post_json('sentence_free_build_save', {
            'original_text': '咖啡喜歡我。',
            'corrected_text': '',
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(StudentSentence.objects.exists())


class FreeBuildGatingTests(FreeBuildSetup):
    def test_anonymous_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(
            reverse('sentence_free_build_words'),
            {'category_id': self.category.id})
        self.assertEqual(response.status_code, 302)
        response = self._post_json('sentence_free_build_check', {
            'words': ['我'], 'category_id': self.category.id})
        self.assertEqual(response.status_code, 302)

    def test_unsubscribed_is_sent_to_plans(self):
        free = _user('builder-free@example.com', subscribed=False)
        self.client.force_login(free)
        response = self.client.get(
            reverse('sentence_free_build_words'),
            {'category_id': self.category.id})
        self.assertRedirects(
            response, reverse('subscription_plans'),
            fetch_redirect_response=False)
        response = self._post_json('sentence_free_build_check', {
            'words': ['我'], 'category_id': self.category.id})
        self.assertRedirects(
            response, reverse('subscription_plans'),
            fetch_redirect_response=False)
        response = self._post_json('sentence_free_build_save', {
            'original_text': '我。', 'corrected_text': '我。'})
        self.assertRedirects(
            response, reverse('subscription_plans'),
            fetch_redirect_response=False)
        self.assertFalse(StudentSentence.objects.exists())


class SentencePatternGatingTests(TestCase):
    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_unsubscribed_is_sent_to_plans(self):
        user = _user('free@example.com', subscribed=False)
        self.client.force_login(user)
        response = self.client.get(reverse('sentence_patterns'))
        self.assertRedirects(
            response, reverse('subscription_plans'), fetch_redirect_response=False)

    def test_save_requires_subscription(self):
        user = _user('free2@example.com', subscribed=False)
        self.client.force_login(user)
        response = self.client.post(reverse('save_student_sentence'), {
            'pattern_id': 1, 'vocabulary_id': 1})
        self.assertRedirects(
            response, reverse('subscription_plans'), fetch_redirect_response=False)
        self.assertFalse(StudentSentence.objects.exists())


def _card_html(response, pattern_id):
    """The rendered HTML of one pattern card on the patterns page:
    from the card's opening tag to the next card (or to the My
    Sentences section that follows the pattern groups)."""
    content = response.content.decode()
    marker = f'data-pattern-card="{pattern_id}"'
    start = content.index(marker)
    ends = [pos for pos in (
        content.find('data-pattern-card="', start + len(marker)),
        content.find('mySentencesAccordion', start),
    ) if pos != -1]
    return content[start:min(ends) if ends else len(content)]


class PatternListingValidityTests(TestCase):
    """Cece, Dec 19, 2026: the composer's 'Start from a pattern'
    dropdown led with '…………' — a frame of nothing but slots —
    followed by other bare fragments with no meaning or example.
    A pattern is listed only when its frame anchors on real words
    AND a real sentence attests it; entries are labelled with a
    meaning or an example, curated patterns first."""

    def setUp(self):
        self.user = _user('listing@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Wishes')
        self.example = _sentence(
            '祝你今天愉快。', 'Zhù nǐ jīntiān yúkuài.', 'Have a nice day.',
            self.category)

    def _listed_ids(self, response):
        return [p['id'] for p in response.context['composer_patterns']]

    def test_degenerate_frame_excluded_from_composer_pattern_list(self):
        junk = SentencePattern.objects.create(
            frame='…………', level='level1', source='derived')
        junk.examples.add(self.example)
        good = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='derived',
            pinyin='Zhù nǐ … yúkuài!')
        good.examples.add(self.example)
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        ids = self._listed_ids(response)
        self.assertIn(good.id, ids)
        self.assertNotIn(junk.id, ids)
        # The junk frame appears nowhere on the page — no card
        # for it either (the row itself is hidden, not deleted).
        self.assertNotContains(response, '…………')
        self.assertTrue(SentencePattern.objects.filter(id=junk.id).exists())

    def test_pattern_without_examples_is_not_listed(self):
        orphan = SentencePattern.objects.create(
            frame='我想…', level='level1', source='manual',
            meaning='I want …')
        response = self.client.get(reverse('sentence_patterns'))
        self.assertNotIn(orphan.id, self._listed_ids(response))

    def test_dropdown_labels_carry_meaning_or_example(self):
        curated = SentencePattern.objects.create(
            frame='我喜歡…', level='level1', source='seed',
            meaning='I like …')
        curated.examples.add(self.example)
        derived = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='derived')
        derived.examples.add(self.example)
        response = self.client.get(reverse('sentence_patterns'))
        labels = {p['id']: p['label']
                  for p in response.context['composer_patterns']}
        self.assertEqual(labels[curated.id], '我喜歡… — I like …')
        self.assertEqual(
            labels[derived.id], '祝你…愉快 — Have a nice day.')
        self.assertContains(response, '祝你…愉快 — Have a nice day.')

    def test_curated_patterns_come_first_in_dropdown(self):
        # 他 (U+4ED6) sorts before 祝 (U+795D), so plain frame
        # order would put the derived pattern first; the curated
        # seed still leads the dropdown.
        derived = SentencePattern.objects.create(
            frame='他喜歡…', level='level1', source='derived')
        derived.examples.add(self.example)
        seed = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='seed')
        seed.examples.add(self.example)
        response = self.client.get(reverse('sentence_patterns'))
        ids = self._listed_ids(response)
        self.assertLess(ids.index(seed.id), ids.index(derived.id))


class DegenerateDerivationTests(TestCase):
    """Derivation must not create the junk frames in the first
    place: a sentence that is only a time word, and sentence
    alignments that differ in (nearly) every content position."""

    def setUp(self):
        self.category = SentenceCategory.objects.create(
            category_name='Daily Conversation')

    def test_time_word_only_sentence_makes_no_pattern(self):
        _sentence('今天。', 'Jīntiān.', 'Today.', self.category)
        derive_patterns()
        self.assertFalse(
            SentencePattern.objects.filter(frame='…').exists())

    def test_sentences_differing_everywhere_make_no_all_slot_frame(self):
        def vocab(word, pinyin):
            return Vocabulary.objects.create(
                word=word, pinyin=pinyin, english_translation=word,
                meaning=word, level='level1', visibility='all')

        for word, pinyin in [('我', 'wǒ'), ('他', 'tā'),
                             ('喜歡', 'xǐhuān'), ('討厭', 'tǎoyàn'),
                             ('咖啡', 'kāfēi'), ('音樂', 'yīnyuè'),
                             ('嗎', 'ma')]:
            vocab(word, pinyin)
        _sentence('我喜歡咖啡。', 'Wǒ xǐhuān kāfēi.', 'I like coffee.',
                  self.category)
        _sentence('他討厭音樂。', 'Tā tǎoyàn yīnyuè.',
                  'He dislikes music.', self.category)
        _sentence('我喜歡咖啡嗎。', 'Wǒ xǐhuān kāfēi ma?',
                  'Do I like coffee?', self.category)
        _sentence('他討厭音樂嗎。', 'Tā tǎoyàn yīnyuè ma?',
                  'Does he dislike music?', self.category)
        derive_multi_segment_patterns()
        frames = set(
            SentencePattern.objects.values_list('frame', flat=True))
        # The all-slot frame and the slots-plus-particle frame the
        # alignment would otherwise have produced.
        self.assertNotIn('………', frames)
        self.assertNotIn('………嗎', frames)
        for frame in frames:
            self.assertTrue(frame_is_valid(frame), frame)


class SingleOptionSlotTests(TestCase):
    """Cece, Dec 19, 2026: on the 祝你…愉快 card, attestation left
    今天 as the time slot's only option, yet the card still
    presented 今天 as a tappable word with a single 今天 chip
    under it — 'there is no other words to tap and replace 今天'.
    A one-option slot is fixed text, in the drill card and in the
    substitution-table composer alike."""

    def setUp(self):
        self.user = _user('fixed@example.com')
        self.client.force_login(self.user)
        self.category = SentenceCategory.objects.create(
            category_name='Wishes')
        self.today = _sentence(
            '祝你今天愉快。', 'Zhù nǐ jīntiān yúkuài.', 'Have a nice day.',
            self.category)
        self.pattern = SentencePattern.objects.create(
            frame='祝你…愉快', level='level1', source='derived',
            pinyin='Zhù nǐ … yúkuài!')
        PatternOption.objects.create(
            pattern=self.pattern, text='今天', pinyin='jīntiān',
            source_sentence=self.today)
        self.pattern.examples.add(self.today)

    def test_drill_payload_marks_single_option_segment_fixed(self):
        payload = pattern_payload(self.pattern)
        segment = payload['segments'][0]
        self.assertTrue(segment['fixed'])
        self.assertEqual(segment['fixed_text'], '今天')
        self.assertFalse(payload['has_interactive'])

    def test_card_renders_fixed_word_without_chips_but_keeps_listen(self):
        response = self.client.get(reverse('sentence_patterns'))
        self.assertEqual(response.status_code, 200)
        card = _card_html(response, self.pattern.id)
        # 今天 is ordinary sentence text now — not highlighted,
        # not tappable, and no single chip beneath it.
        self.assertIn('<span class="drill-fixed">今天</span>', card)
        self.assertNotIn('drill-chip', card)
        self.assertNotIn('data-drill-slot', card)
        self.assertNotIn('Try it', card)
        # The card is a static example, but it still speaks.
        self.assertIn('data-drill-listen', card)

    def test_composer_payload_marks_single_option_segment_fixed(self):
        payload = composer_payload_for_pattern(self.pattern, [])
        self.assertTrue(payload['segments'][0]['fixed'])

    def test_multi_option_slot_stays_interactive(self):
        ensure_sentence_patterns()
        busy = SentencePattern.objects.get(frame='…我很忙')
        payload = pattern_payload(busy)
        self.assertFalse(payload['segments'][0]['fixed'])
        self.assertTrue(payload['has_interactive'])
        composer = composer_payload_for_pattern(busy, [])
        self.assertFalse(composer['segments'][0]['fixed'])
        response = self.client.get(reverse('sentence_patterns'))
        card = _card_html(response, busy.id)
        self.assertIn('drill-chip', card)
        self.assertIn('data-drill-slot="0"', card)
        self.assertIn('Try it', card)
