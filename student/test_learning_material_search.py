"""Regression tests for the student learning-material search.

Cece's requirement: the search must display ALL associated words and
expressions for what a student searches. The search originally missed
associated items when the student typed Pinyin without tone marks, typed a
term that appears only in an item's English translation field, searched by
category name, or typed BoPoMoFo. These tests pin the widened behaviour.

Cece's clarified specification (2026-12-03): "Only show associated words
and expressions. For example, if user types eat, it will display all
materials associated with eat." Results are therefore Vocabulary words and
Chinese Expressions only (no Sentence results), and association includes
topic association: items sharing the directly matched item's topic set
(its subcategory within its category) are shown too.
"""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from account.models import CustomUser
from subscription.models import Subscription
from teacher.models import (
    Idiom, IdiomCategory, Sentence, SentenceCategory, Vocabulary,
    VocabularyCategory,
)


def _subscriber(email):
    user = CustomUser.objects.create_user(
        email=email, password='search-pass-123', first_name='Sam',
        last_name='Student')
    Subscription.objects.create(
        user=user, subscription_plan='Base',
        subscription_cost=Decimal('15.00'), is_active=True)
    return user


class LearningMaterialSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = _subscriber('searcher@example.com')
        vcat = VocabularyCategory.objects.create(category_name='Weather')
        icat = IdiomCategory.objects.create(category_name='Weather')
        scat = SentenceCategory.objects.create(category_name='Daily Life')
        cls.vocab = Vocabulary.objects.create(
            word='創造', pinyin='chuàngzào',
            english_translation='to invent; to create',
            meaning='to bring something new into existence',
            example_sentence='我想創造自己的遊戲。',
            example_pinyin='Wǒ xiǎng chuàngzào zìjǐ de yóuxì.',
            example_translation='I want to create my own game.',
            category=vcat, subcategory='Making Things',
        )
        cls.idiom = Idiom.objects.create(
            idiom='畫龍點睛', pinyin='huà lóng diǎn jīng',
            english_translation='the finishing touch',
            meaning='adding the crucial final detail that brings a work to life',
            example_sentence='這句話為文章畫龍點睛。',
            example_pinyin='Zhè jù huà wèi wénzhāng huà lóng diǎn jīng.',
            example_translation='This sentence brings the essay to life.',
            category=icat,
        )
        cls.idiom_translation_only = Idiom.objects.create(
            idiom='錦上添花', pinyin='jǐn shàng tiān huā',
            english_translation='icing on the cake',
            meaning='to make something already good even better',
            example_sentence='這真是錦上添花。',
            example_pinyin='Zhè zhēnshi jǐn shàng tiān huā.',
            example_translation='This really makes it even better.',
            category=icat,
        )
        cls.sentence = Sentence.objects.create(
            text='今天天氣很好。', pinyin='Jīntiān tiānqì hěn hǎo.',
            translation='The weather is very nice today.',
            category=scat,
        )
        # A group-restricted item the searching student is NOT in: it must
        # stay hidden even though it matches the query text.
        cls.hidden_vocab = Vocabulary.objects.create(
            word='創造力', pinyin='chuàngzàolì',
            english_translation='creativity',
            meaning='creative ability',
            category=vcat, visibility='groups',
        )
        for i in range(30):
            Vocabulary.objects.create(
                word=f'詞{i}', pinyin=f'cí {i}', meaning='a zebra word',
                category=vcat,
            )

    def setUp(self):
        self.client.force_login(self.user)

    def search(self, q):
        response = self.client.get(
            reverse('learning_material_search'), {'q': q})
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_exact_chinese_word_found(self):
        self.assertIn(self.vocab, list(self.search('創造')['vocabularies']))

    def test_tone_marked_pinyin_found(self):
        self.assertIn(
            self.vocab, list(self.search('chuàngzào')['vocabularies']))

    def test_plain_pinyin_without_tones_found(self):
        self.assertIn(
            self.vocab, list(self.search('chuangzao')['vocabularies']))
        self.assertIn(
            self.idiom, list(self.search('hualong')['idioms']))

    def test_plain_pinyin_with_spaces_found(self):
        self.assertIn(
            self.idiom, list(self.search('hua long dian jing')['idioms']))

    def test_english_translation_field_found(self):
        self.assertIn(
            self.vocab, list(self.search('invent')['vocabularies']))
        self.assertIn(
            self.idiom_translation_only,
            list(self.search('icing')['idioms']))

    def test_category_name_finds_associated_items(self):
        ctx = self.search('Weather')
        self.assertIn(self.vocab, list(ctx['vocabularies']))
        self.assertIn(self.idiom, list(ctx['idioms']))

    def test_subcategory_name_found(self):
        self.assertIn(
            self.vocab,
            list(self.search('Making Things')['vocabularies']))

    def test_bopomofo_found(self):
        self.assertIn(
            self.vocab, list(self.search('ㄔㄨㄤˋㄗㄠˋ')['vocabularies']))
        self.assertIn(
            self.idiom, list(self.search('ㄏㄨㄚˋㄌㄨㄥˊ')['idioms']))

    def test_bopomofo_without_tone_marks_found(self):
        self.assertIn(
            self.vocab, list(self.search('ㄔㄨㄤㄗㄠ')['vocabularies']))

    def test_example_pinyin_plain_found(self):
        # 'ziji' appears only in the vocabulary's example Pinyin.
        self.assertIn(
            self.vocab, list(self.search('ziji')['vocabularies']))

    def test_sentences_are_not_a_result_type(self):
        # Cece's clarified spec (2026-12-03): only associated words and
        # expressions are shown. A sentence mentioning the term must no
        # longer appear as its own result.
        response = self.client.get(
            reverse('learning_material_search'), {'q': 'weather'})
        self.assertNotIn('sentences', response.context)
        self.assertNotContains(response, self.sentence.text)

    def test_no_result_cap(self):
        ctx = self.search('zebra')
        self.assertEqual(len(list(ctx['vocabularies'])), 30)

    def test_group_restricted_item_stays_hidden(self):
        ctx = self.search('創造')
        self.assertNotIn(self.hidden_vocab, list(ctx['vocabularies']))
        ctx = self.search('creativity')
        self.assertNotIn(self.hidden_vocab, list(ctx['vocabularies']))

    def test_punctuation_only_query_matches_nothing(self):
        ctx = self.search("''")
        self.assertEqual(list(ctx['vocabularies']), [])
        self.assertEqual(list(ctx['idioms']), [])


class AssociatedSearchEatScenarioTests(TestCase):
    """End-to-end check of Cece's example: typing "eat" displays all
    materials associated with eat — and only those."""

    @classmethod
    def setUpTestData(cls):
        cls.user = _subscriber('eater@example.com')
        vcat = VocabularyCategory.objects.create(
            category_name='Food and Dining')
        icat = IdiomCategory.objects.create(category_name='Food and Dining')
        # (Category named so it cannot itself contain the substring
        # "eat" — e.g. "Weather" would direct-match via category name.)
        wcat = VocabularyCategory.objects.create(category_name='Nature')
        scat = SentenceCategory.objects.create(category_name='Daily Life')
        topic = 'Eating & Appetite'
        # Direct match: "eat" appears in its English translation.
        cls.eat = Vocabulary.objects.create(
            word='吃', pinyin='chī', english_translation='to eat',
            meaning='to consume food',
            example_sentence='我吃米飯。', example_pinyin='Wǒ chī mǐfàn.',
            example_translation='I consume rice.',
            category=vcat, subcategory=topic)
        # Topic set-mates: no "eat" text anywhere, same category +
        # subcategory, so they can only appear via topic association.
        cls.restaurant = Vocabulary.objects.create(
            word='餐廳', pinyin='cāntīng', english_translation='restaurant',
            meaning='a place where meals are served',
            category=vcat, subcategory=topic)
        cls.hungry = Vocabulary.objects.create(
            word='餓', pinyin='è', english_translation='hungry',
            meaning='feeling the need for food',
            category=vcat, subcategory=topic)
        cls.feast = Idiom.objects.create(
            idiom='大快朵頤', pinyin='dà kuài duǒ yí',
            english_translation='to feast heartily',
            meaning='enjoying a hearty feast to the full',
            category=icat, subcategory=topic)
        # Same topic set but group-restricted: the searching student is
        # not in the group, so topic association must not leak it.
        cls.hidden_kitchen = Vocabulary.objects.create(
            word='廚房', pinyin='chúfáng', english_translation='kitchen',
            meaning='a room for cooking',
            category=vcat, subcategory=topic, visibility='groups')
        # Unrelated topic, no "eat" text: must stay out.
        cls.rain = Vocabulary.objects.create(
            word='下雨', pinyin='xià yǔ', english_translation='to rain',
            meaning='water falling from clouds',
            category=wcat, subcategory='Rain')
        # A standalone sentence mentioning eating: no longer a result.
        cls.sentence = Sentence.objects.create(
            text='我喜歡吃飯。', pinyin='Wǒ xǐhuan chī fàn.',
            translation='I like to eat rice.', category=scat)

    def setUp(self):
        self.client.force_login(self.user)

    def test_eat_shows_all_and_only_associated_materials(self):
        response = self.client.get(
            reverse('learning_material_search'), {'q': 'eat'})
        self.assertEqual(response.status_code, 200)
        vocabularies = list(response.context['vocabularies'])
        idioms = list(response.context['idioms'])
        # Direct match and topic set-mates (words and expressions).
        self.assertIn(self.eat, vocabularies)
        self.assertIn(self.restaurant, vocabularies)
        self.assertIn(self.hungry, vocabularies)
        self.assertIn(self.feast, idioms)
        # Only associated materials: unrelated topic stays out, the
        # group-restricted set-mate stays hidden, and the sentence is
        # not shown as a result anywhere on the page.
        self.assertNotIn(self.rain, vocabularies)
        self.assertNotIn(self.hidden_kitchen, vocabularies)
        self.assertNotIn('sentences', response.context)
        self.assertNotContains(response, self.sentence.text)
