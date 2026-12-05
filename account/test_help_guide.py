import json

from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from . import help_guide


def _answers(goal, branch_value, style):
    branch = help_guide.BRANCH_QUESTION[goal]
    return {'goal': goal, branch: branch_value, 'style': style}


class GuideTreeIntegrityTests(TestCase):
    def test_tree_shape(self):
        tree = help_guide.GUIDE_TREE
        questions = tree['questions']
        self.assertEqual(tree['start'], 'goal')
        self.assertEqual(set(questions), {'goal', 'trip', 'level', 'interest', 'style'})
        for question_id, node in questions.items():
            self.assertTrue(node['text'])
            self.assertGreaterEqual(len(node['options']), 3)
            self.assertLessEqual(len(node['options']), 5)
            for option in node['options']:
                if question_id == 'style':
                    self.assertIsNone(option['next'])
                else:
                    self.assertIn(option['next'], questions)

    def test_every_path_reaches_a_known_suggestion(self):
        questions = help_guide.GUIDE_TREE['questions']
        combos = 0
        for goal_option in questions['goal']['options']:
            goal = goal_option['value']
            branch = help_guide.BRANCH_QUESTION[goal]
            for branch_option in questions[branch]['options']:
                for style_option in questions['style']['options']:
                    answers = _answers(goal, branch_option['value'], style_option['value'])
                    primary, runner = help_guide.suggestion_for(answers)
                    self.assertIn(primary, help_guide.SUGGESTIONS)
                    if runner is not None:
                        self.assertIn(runner, help_guide.SUGGESTIONS)
                        self.assertNotEqual(runner, primary)
                    combos += 1
        # 5 goals x 3 branch answers x 4 styles
        self.assertEqual(combos, 60)

    def test_suggestion_copy_rules(self):
        for suggestion_id, suggestion in help_guide.SUGGESTIONS.items():
            body = suggestion['body']
            self.assertIn('](/', body, suggestion_id)  # every suggestion links somewhere
            self.assertNotIn('free trial', body.lower(), suggestion_id)
            self.assertNotIn('complimentary', body.lower(), suggestion_id)
            if '$15' in body:
                self.assertIn('$15/year', body, suggestion_id)
            if '$4.99' in body:
                self.assertIn('$4.99/month', body, suggestion_id)


class SuggestionMappingTests(TestCase):
    def primary(self, goal, branch_value, style):
        return help_guide.suggestion_for(_answers(goal, branch_value, style))

    def test_travel_speak_talking_gets_ai_conversation(self):
        primary, runner = self.primary('travel', 'speak', 'talking')
        self.assertEqual(primary, 'ai_conversation')
        self.assertEqual(runner, 'materials')

    def test_travel_getby_steps_gets_materials(self):
        primary, _ = self.primary('travel', 'getby', 'steps')
        self.assertEqual(primary, 'materials')

    def test_travel_explore_videos_gets_famous_spots(self):
        primary, _ = self.primary('travel', 'explore', 'videos')
        self.assertEqual(primary, 'famous_spots')

    def test_culture_stories_videos_gets_history(self):
        primary, runner = self.primary('culture', 'stories', 'videos')
        self.assertEqual(primary, 'history')
        self.assertEqual(runner, 'culture_insights')

    def test_culture_stories_games_gets_treasure_hunt(self):
        primary, runner = self.primary('culture', 'stories', 'games')
        self.assertEqual(primary, 'treasure_hunt')
        self.assertEqual(runner, 'history')

    def test_culture_everyday_gets_culture_insights(self):
        primary, _ = self.primary('culture', 'everyday', 'steps')
        self.assertEqual(primary, 'culture_insights')

    def test_culture_language_steps_gets_materials_and_bopomofo(self):
        primary, runner = self.primary('culture', 'language', 'steps')
        self.assertEqual(primary, 'materials')
        self.assertEqual(runner, 'bopomofo')

    def test_know_a_little_gets_placement_test(self):
        for goal in ('work', 'family', 'fun'):
            primary, _ = self.primary(goal, 'little', 'games')
            self.assertEqual(primary, 'placement', goal)

    def test_work_beginner_steps_runner_is_tutoring(self):
        primary, runner = self.primary('work', 'beginner', 'steps')
        self.assertEqual(primary, 'materials')
        self.assertEqual(runner, 'tutoring')

    def test_beginner_games_gets_treasure_hunt(self):
        primary, _ = self.primary('fun', 'beginner', 'games')
        self.assertEqual(primary, 'treasure_hunt')

    def test_beginner_steps_gets_materials(self):
        primary, runner = self.primary('family', 'beginner', 'steps')
        self.assertEqual(primary, 'materials')
        self.assertEqual(runner, 'bopomofo')

    def test_converse_videos_gets_panda_teacher(self):
        primary, runner = self.primary('fun', 'converse', 'videos')
        self.assertEqual(primary, 'panda_teacher')
        self.assertEqual(runner, 'history')

    def test_validate_answers_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            help_guide.validate_answers({'goal': 'nope', 'level': 'beginner', 'style': 'steps'})
        with self.assertRaises(ValueError):
            help_guide.validate_answers({'goal': 'travel', 'level': 'beginner', 'style': 'steps'})
        with self.assertRaises(ValueError):
            help_guide.validate_answers({'goal': 'travel', 'trip': 'speak'})
        with self.assertRaises(ValueError):
            help_guide.validate_answers('not a dict')
        cleaned = help_guide.validate_answers(
            {'goal': 'travel', 'trip': 'speak', 'style': 'talking', 'extra': 'ignored'})
        self.assertEqual(cleaned, {'goal': 'travel', 'trip': 'speak', 'style': 'talking'})


@override_settings(ALLOWED_HOSTS=['*'])
class HelpGuideEndpointTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST='localhost')

    def post(self, payload):
        return self.client.post('/help-chat/guide/', data=json.dumps(payload),
                                content_type='application/json', HTTP_HOST='localhost')

    def test_get_returns_tree(self):
        response = self.client.get('/help-chat/guide/', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        tree = response.json()['tree']
        self.assertEqual(tree['start'], 'goal')
        self.assertIn('Why do you want to learn Chinese?',
                      tree['questions']['goal']['text'])

    def test_walkthrough_travel_path(self):
        response = self.post({'answers': {'goal': 'travel', 'trip': 'speak', 'style': 'talking'}})
        self.assertEqual(response.status_code, 200)
        reply = response.json()['reply']
        self.assertIn('AI Conversation Practice', reply)
        self.assertIn('/register/', reply)

    def test_walkthrough_culture_path_gives_different_suggestion(self):
        response = self.post({'answers': {'goal': 'culture', 'interest': 'stories', 'style': 'videos'}})
        self.assertEqual(response.status_code, 200)
        reply = response.json()['reply']
        self.assertIn('Chinese history section', reply)
        self.assertIn('$4.99/month', reply)
        travel = self.post({'answers': {'goal': 'travel', 'trip': 'speak', 'style': 'talking'}})
        self.assertNotEqual(reply, travel.json()['reply'])

    def test_walkthrough_beginner_games_path(self):
        response = self.post({'answers': {'goal': 'fun', 'level': 'beginner', 'style': 'games'}})
        self.assertEqual(response.status_code, 200)
        self.assertIn('Treasure Hunt Adventure', response.json()['reply'])

    def test_invalid_answers_rejected(self):
        response = self.post({'answers': {'goal': 'travel', 'trip': 'speak'}})
        self.assertEqual(response.status_code, 400)
        response = self.post({'answers': {'goal': 'mars', 'style': 'steps'}})
        self.assertEqual(response.status_code, 400)
        response = self.post({})
        self.assertEqual(response.status_code, 400)

    def test_invalid_json_rejected(self):
        response = self.client.post('/help-chat/guide/', data='not json',
                                    content_type='application/json', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 400)

    def test_put_not_allowed(self):
        response = self.client.put('/help-chat/guide/', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 405)


class HelpGuideWidgetRenderingTests(TestCase):
    def test_guide_chip_on_homepage(self):
        response = Client(HTTP_HOST='localhost').get('/', HTTP_HOST='localhost')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-guide-action="start"')
        self.assertContains(response, "I don't know where to start")
        # The guided flow talks to its own endpoint.
        self.assertContains(response, 'help-chat/guide')
        # Existing chips are untouched.
        self.assertContains(response, 'How much does it cost?')
        self.assertContains(response, 'What is the Plus plan?')
