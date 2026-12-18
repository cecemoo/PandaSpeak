"""Tests for the redesigned Sentence section: patterns, situations,
substitution drills, and the make-your-own-sentence builder."""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from student.models import LearnedItem, StudentSentence
from subscription.models import Subscription
from teacher.models import (
    Sentence, SentenceCategory, SentencePattern, Vocabulary,
    VocabularyCategory,
)
from teacher.sentence_patterns import (
    compose, compose_pinyin, compose_multi, compose_pinyin_multi,
    composer_payload_for_sentence, derive_multi_segment_patterns,
    derive_patterns, ensure_sentence_patterns, pattern_payload,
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
        LearnedItem.objects.create(student=self.user, vocabulary=self.coffee)
        response = self.client.get(reverse('sentence_patterns'))
        self.assertContains(response, 'ㄎㄚ ㄈㄟ')
        self.assertContains(response, 'kāfēi')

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
    def test_sentence_payload_offers_time_set_and_category_words(self):
        payload = composer_payload_for_sentence(self.s1, [])
        by_original = {s['original']: s for s in payload['segments']}
        self.assertEqual(payload['frame'], '…我喜歡…')
        time_options = {o['text'] for o in by_original['今天']['options']}
        self.assertTrue({'今天', '昨天', '明天', '最近'} <= time_options)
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
        LearnedItem.objects.create(student=self.user, vocabulary=self.milk)
        response = self.client.get(
            reverse('sentence_composer_data'), {'pattern_id': pattern.id})
        payload = response.json()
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
        self._save(
            source_sentence_id=self.s1.id,
            selections=json.dumps([
                {'segment': 0, 'text': '昨天'},
                {'segment': 1, 'text': '牛奶'},
            ]))
        saved = StudentSentence.objects.get(student=self.user)
        self.assertEqual(saved.composed_text, '昨天我喜歡牛奶')
        self.assertEqual(saved.fillers, ['昨天', '牛奶'])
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
