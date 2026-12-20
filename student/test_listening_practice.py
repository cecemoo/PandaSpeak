"""Tests for Listening Practice 聽力練習 (list, practice flow, scoring)."""
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from account.models import CustomUser
from student import listening_data
from student.listening_views import ensure_listening_dialogues
from student.models import ListeningAttempt, ListeningDialogue
from subscription.models import Subscription


def _user(email, subscribed=True):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name='Pat', last_name='Student')
    if subscribed:
        Subscription.objects.create(
            user=user, subscription_plan='Base', subscription_cost=Decimal('15.00'),
            is_active=True)
    return user


class ListeningDataTests(SimpleTestCase):
    def test_thirtysix_dialogues_full_grid(self):
        # Cece's rule (2026-12-20): every category shows at least two
        # scenarios at every level — 6 categories x 3 levels x 2 = 36.
        self.assertEqual(len(listening_data.DIALOGUES), 36)
        for level in (1, 2, 3):
            count = sum(1 for d in listening_data.DIALOGUES if d['level'] == level)
            self.assertEqual(count, 12, f'level {level}')
        for category in listening_data.CATEGORIES:
            count = sum(1 for d in listening_data.DIALOGUES
                        if d['category'] == category['slug'])
            self.assertEqual(count, 6, category['slug'])
            for level in (1, 2, 3):
                cell = sum(1 for d in listening_data.DIALOGUES
                           if d['category'] == category['slug'] and d['level'] == level)
                self.assertGreaterEqual(cell, 2, f"{category['slug']} level {level}")

    def test_slugs_unique_and_categories_valid(self):
        category_slugs = {c['slug'] for c in listening_data.CATEGORIES}
        seen = set()
        for dialogue in listening_data.DIALOGUES:
            self.assertNotIn(dialogue['slug'], seen)
            seen.add(dialogue['slug'])
            self.assertIn(dialogue['category'], category_slugs)

    def test_every_dialogue_fully_formed(self):
        for dialogue in listening_data.DIALOGUES:
            self.assertEqual(len(dialogue['speakers']), 2, dialogue['slug'])
            self.assertGreaterEqual(len(dialogue['lines']), 6, dialogue['slug'])
            for speaker_key, text, pinyin in dialogue['lines']:
                self.assertIn(speaker_key, dialogue['speakers'], dialogue['slug'])
                self.assertTrue(text.strip(), dialogue['slug'])
                self.assertTrue(pinyin.strip(), dialogue['slug'])
            self.assertEqual(len(dialogue['questions']), 3, dialogue['slug'])
            for question in dialogue['questions']:
                self.assertGreaterEqual(len(question['options']), 3, dialogue['slug'])
                self.assertLessEqual(len(question['options']), 4, dialogue['slug'])
                self.assertGreaterEqual(question['answer'], 0)
                self.assertLess(question['answer'], len(question['options']))


class ListeningFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_listening_dialogues()

    def setUp(self):
        self.user = _user('listener@example.com')
        self.client.force_login(self.user)
        self.dialogue = ListeningDialogue.objects.get(slug='new-neighbor')

    def test_ensure_resyncs_stale_script_and_duration(self):
        dialogue = ListeningDialogue.objects.get(slug='new-neighbor')
        dialogue.script = [{'speaker': 'a', 'text': '舊的', 'pinyin': 'jiù de'}]
        dialogue.duration_seconds = None
        dialogue.save()
        ensure_listening_dialogues()
        dialogue.refresh_from_db()
        self.assertNotEqual(dialogue.script[0]['text'], '舊的')
        self.assertEqual(dialogue.duration_seconds, 30.2)

    def test_list_page_renders_all_dialogues(self):
        response = self.client.get(reverse('listening_practice'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Listening Practice')
        self.assertContains(response, 'Meeting the New Neighbor')
        self.assertContains(response, 'Changing a Train Ticket')
        self.assertEqual(ListeningDialogue.objects.filter(is_active=True).count(), 36)

    def test_list_page_filters_by_level(self):
        response = self.client.get(reverse('listening_practice') + '?level=1')
        self.assertContains(response, 'Meeting the New Neighbor')
        self.assertNotContains(response, 'Changing a Train Ticket')
        response = self.client.get(reverse('listening_practice') + '?level=3')
        self.assertContains(response, 'Changing a Train Ticket')
        self.assertNotContains(response, 'Meeting the New Neighbor')

    def test_level_filter_shows_new_dialogues_across_categories(self):
        # The completed grid: each level filter surfaces dialogues from
        # every category (two per category per level in the seed data).
        response = self.client.get(reverse('listening_practice') + '?level=1')
        self.assertContains(response, 'Meeting a Neighbour in the Elevator')
        self.assertContains(response, 'Buying Bread at the Bakery')
        response = self.client.get(reverse('listening_practice') + '?level=2')
        self.assertContains(response, 'Talking About the Weather')
        self.assertContains(response, 'Planning a Picnic')
        response = self.client.get(reverse('listening_practice') + '?level=3')
        self.assertContains(response, 'Buying a New Phone')
        self.assertContains(response, 'Planning a Trip to Taichung')
        self.assertNotContains(response, 'Buying Bread at the Bakery')

    def test_list_page_groups_by_category(self):
        response = self.client.get(reverse('listening_practice'))
        self.assertContains(response, 'Daily Conversation')
        self.assertContains(response, 'Shopping &amp; Money')
        self.assertContains(response, 'At the Pharmacy')

    def test_practice_page_hides_transcript_before_attempt(self):
        response = self.client.get(reverse('listening_dialogue', args=[self.dialogue.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Check Answers')
        # None of the spoken lines may leak before the first submission.
        self.assertNotContains(response, '我是新搬來的鄰居')
        self.assertNotContains(response, 'Transcript')

    def test_perfect_score_records_attempt_and_reveals_transcript(self):
        questions = list(self.dialogue.questions.all())
        data = {f'q{q.id}': str(q.correct_index) for q in questions}
        response = self.client.post(reverse('listening_dialogue', args=[self.dialogue.pk]), data)
        self.assertContains(response, 'You scored 3 / 3')
        self.assertContains(response, 'Transcript')
        self.assertContains(response, '我是新搬來的鄰居')
        self.assertContains(response, 'Nǐ hǎo')  # pinyin in the transcript
        attempt = ListeningAttempt.objects.get(student=self.user, dialogue=self.dialogue)
        self.assertEqual(attempt.correct_count, 3)
        self.assertEqual(attempt.total_questions, 3)
        self.assertEqual(attempt.score_percent, 100)

    def test_wrong_answers_are_marked_and_scored(self):
        questions = list(self.dialogue.questions.all())
        data = {}
        for q in questions:
            wrong = (q.correct_index + 1) % len(q.options)
            data[f'q{q.id}'] = str(wrong)
        response = self.client.post(reverse('listening_dialogue', args=[self.dialogue.pk]), data)
        self.assertContains(response, 'You scored 0 / 3')
        self.assertContains(response, 'Not quite')
        attempt = ListeningAttempt.objects.get(student=self.user, dialogue=self.dialogue)
        self.assertEqual(attempt.correct_count, 0)

    def test_best_score_shows_on_list_page(self):
        questions = list(self.dialogue.questions.all())
        data = {f'q{q.id}': str(q.correct_index) for q in questions}
        self.client.post(reverse('listening_dialogue', args=[self.dialogue.pk]), data)
        response = self.client.get(reverse('listening_practice'))
        self.assertContains(response, '✓ Completed')
        # A partial attempt on another dialogue shows its best score.
        other = ListeningDialogue.objects.get(slug='buying-fruit')
        other_qs = list(other.questions.all())
        partial = {f'q{other_qs[0].id}': str(other_qs[0].correct_index)}
        for q in other_qs[1:]:
            partial[f'q{q.id}'] = str((q.correct_index + 1) % len(q.options))
        self.client.post(reverse('listening_dialogue', args=[other.pk]), partial)
        response = self.client.get(reverse('listening_practice'))
        self.assertContains(response, 'Best: 1/3')

    def test_dashboard_card_present(self):
        response = self.client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Listening Practice')
        self.assertContains(response, reverse('listening_practice'))


class ListeningAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_listening_dialogues()

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse('listening_practice'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_unsubscribed_redirected_to_plans(self):
        user = _user('free@example.com', subscribed=False)
        self.client.force_login(user)
        response = self.client.get(reverse('listening_practice'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response.url)
        dialogue = ListeningDialogue.objects.get(slug='new-neighbor')
        response = self.client.get(reverse('listening_dialogue', args=[dialogue.pk]))
        self.assertEqual(response.status_code, 302)
