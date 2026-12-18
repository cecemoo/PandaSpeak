"""Tests for the redesigned Sentence section: patterns, situations,
substitution drills, and the make-your-own-sentence builder."""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from student.models import LearnedItem, StudentSentence
from subscription.models import Subscription
from teacher.models import Sentence, SentenceCategory, SentencePattern, Vocabulary
from teacher.sentence_patterns import (
    compose, compose_pinyin, derive_patterns, ensure_sentence_patterns,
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
