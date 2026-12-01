"""Tests for Study Buddy: opt-in, invitations, messaging, team hunts,
weekly rankings, block and report."""
import json
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from account.models import CustomUser
from student.models import (
    BuddyBlock, BuddyInvitation, BuddyMessage, BuddyPair, BuddyReport,
    StudyBuddyProfile, TreasureHuntProgress, WeeklyTeamPoints,
)
from student.study_buddy import add_team_points, current_pair, identity_image
from subscription.models import Subscription
from teacher.models import Idiom, Vocabulary


def _subscriber(email, first='Pat', level='level1'):
    user = CustomUser.objects.create_user(
        email=email, password='<redacted>', first_name=first, last_name='Student')
    user.learning_level = level
    user.save()
    Subscription.objects.create(
        user=user, subscription_plan='Base', subscription_cost=Decimal('15.00'),
        is_active=True)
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


def _opt_in(client):
    return client.post(reverse('study_buddy_opt_in'), {'opted_in': '1'})


def _pair_up(client_a, client_b, user_a, user_b):
    """A invites B; B accepts. Returns the created BuddyPair."""
    client_a.post(reverse('study_buddy_invite', args=[user_b.pk]))
    invite = BuddyInvitation.objects.get(sender=user_a, receiver=user_b)
    client_b.post(reverse('study_buddy_invite_respond', args=[invite.pk]),
                  {'action': 'accept'})
    return BuddyPair.objects.get()


class StudyBuddyOptInTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.client.force_login(self.alice)

    def test_opted_out_students_are_not_listed(self):
        _opt_in(self.client)
        response = self.client.get(reverse('study_buddy'))
        self.assertEqual(response.status_code, 200)
        # Bob never opted in, so he must not be discoverable.
        self.assertNotContains(response, 'Bob')

    def test_opted_in_students_are_listed(self):
        _opt_in(self.client)
        bob_client = Client()
        bob_client.force_login(self.bob)
        _opt_in(bob_client)
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'Bob')

    def test_not_opted_in_sees_no_finder(self):
        response = self.client.get(reverse('study_buddy'))
        self.assertNotContains(response, 'Find a study buddy')

    def test_anonymous_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(reverse('study_buddy'))
        self.assertEqual(response.status_code, 302)


class StudyBuddyInvitationTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.dan = _subscriber('dan@example.com', first='Dan', level='level2')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)
        self.carol_client = Client()
        self.carol_client.force_login(self.carol)
        _opt_in(self.carol_client)

    def test_invite_accept_creates_primary_pair(self):
        self.client.post(reverse('study_buddy_invite', args=[self.bob.pk]))
        invite = BuddyInvitation.objects.get(sender=self.alice, receiver=self.bob)
        self.assertEqual(invite.status, 'pending')
        self.bob_client.post(
            reverse('study_buddy_invite_respond', args=[invite.pk]),
            {'action': 'accept'})
        invite.refresh_from_db()
        self.assertEqual(invite.status, 'accepted')
        pair = current_pair(self.alice)
        self.assertIsNotNone(pair)
        self.assertEqual(pair.other(self.alice), self.bob)
        self.assertEqual(current_pair(self.bob), pair)
        self.assertEqual(pair.level, 'level1')

    def test_invite_decline_creates_no_pair(self):
        self.client.post(reverse('study_buddy_invite', args=[self.bob.pk]))
        invite = BuddyInvitation.objects.get(sender=self.alice, receiver=self.bob)
        self.bob_client.post(
            reverse('study_buddy_invite_respond', args=[invite.pk]),
            {'action': 'decline'})
        invite.refresh_from_db()
        self.assertEqual(invite.status, 'declined')
        self.assertIsNone(current_pair(self.alice))
        self.assertIsNone(current_pair(self.bob))

    def test_invite_requires_same_level(self):
        dan_client = Client()
        dan_client.force_login(self.dan)
        _opt_in(dan_client)
        self.client.post(reverse('study_buddy_invite', args=[self.dan.pk]))
        self.assertFalse(BuddyInvitation.objects.filter(
            sender=self.alice, receiver=self.dan).exists())

    def test_one_primary_buddy_rule(self):
        _pair_up(self.client, self.bob_client, self.alice, self.bob)
        # Alice already has a buddy: she cannot invite Carol.
        self.client.post(reverse('study_buddy_invite', args=[self.carol.pk]))
        self.assertFalse(BuddyInvitation.objects.filter(
            sender=self.alice, receiver=self.carol).exists())
        # Carol cannot invite Alice either (Alice is taken), and Bob
        # cannot accept a second pairing.
        self.carol_client.post(reverse('study_buddy_invite', args=[self.alice.pk]))
        self.assertFalse(BuddyInvitation.objects.filter(
            sender=self.carol, receiver=self.alice).exists())

    def test_sender_can_cancel_pending_invite(self):
        self.client.post(reverse('study_buddy_invite', args=[self.bob.pk]))
        invite = BuddyInvitation.objects.get(sender=self.alice, receiver=self.bob)
        self.client.post(reverse('study_buddy_invite_cancel', args=[invite.pk]))
        invite.refresh_from_db()
        self.assertEqual(invite.status, 'cancelled')
        self.assertIsNone(current_pair(self.alice))

    def test_end_buddy(self):
        _pair_up(self.client, self.bob_client, self.alice, self.bob)
        self.bob_client.post(reverse('study_buddy_end'))
        self.assertIsNone(current_pair(self.alice))
        self.assertIsNone(current_pair(self.bob))


class StudyBuddyMessageTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)
        _pair_up(self.client, self.bob_client, self.alice, self.bob)

    def test_buddies_can_exchange_messages(self):
        self.client.post(reverse('study_buddy_message'),
                         {'body': '你好！我們一起練習吧！'})
        self.assertEqual(BuddyMessage.objects.count(), 1)
        response = self.bob_client.get(reverse('study_buddy'))
        self.assertContains(response, '你好！我們一起練習吧！')
        self.bob_client.post(reverse('study_buddy_message'), {'body': '好啊！'})
        self.assertEqual(BuddyMessage.objects.count(), 2)

    def test_non_buddy_cannot_message(self):
        carol_client = Client()
        carol_client.force_login(self.carol)
        carol_client.post(reverse('study_buddy_message'), {'body': 'hello?'})
        self.assertEqual(BuddyMessage.objects.count(), 0)


class StudyBuddySafetyTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)
        _pair_up(self.client, self.bob_client, self.alice, self.bob)

    def test_block_ends_pair_and_prevents_invitations(self):
        self.client.post(reverse('study_buddy_block', args=[self.bob.pk]))
        self.assertTrue(BuddyBlock.objects.filter(
            blocker=self.alice, blocked=self.bob).exists())
        self.assertIsNone(current_pair(self.alice))
        # Neither direction can invite after a block.
        self.client.post(reverse('study_buddy_invite', args=[self.bob.pk]))
        self.assertFalse(BuddyInvitation.objects.filter(
            sender=self.alice, receiver=self.bob, status='pending').exists())
        self.bob_client.post(reverse('study_buddy_invite', args=[self.alice.pk]))
        self.assertFalse(BuddyInvitation.objects.filter(
            sender=self.bob, receiver=self.alice, status='pending').exists())

    def test_report_creates_record(self):
        self.client.post(reverse('study_buddy_report', args=[self.bob.pk]),
                         {'reason': 'Spam messages'})
        report = BuddyReport.objects.get(reporter=self.alice, reported=self.bob)
        self.assertEqual(report.reason, 'Spam messages')


class TeamTreasureHuntTests(TestCase):
    def setUp(self):
        _seed_materials()
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)
        self.pair = _pair_up(self.client, self.bob_client, self.alice, self.bob)

    def _team_state(self, client):
        return client.get(reverse('treasure_hunt_state') + '?mode=team').json()

    def _solve(self, client, slug, types=None):
        """Solve challenges of the given types (default: all) for a stop
        in team mode using that client's own session answer key."""
        response = client.get(reverse('treasure_hunt_challenges')
                              + f'?mode=team&stop={slug}')
        self.assertEqual(response.status_code, 200)
        answers = client.session[f'treasure_hunt:team:level1:{slug}']
        last = None
        for cid, entry in answers.items():
            if types and entry['type'] not in types:
                continue
            last = client.post(
                reverse('treasure_hunt_answer'),
                data=json.dumps({'level': 'level1', 'mode': 'team', 'stop': slug,
                                 'challenge_id': cid, 'choice': entry['answer']}),
                content_type='application/json')
            self.assertEqual(last.status_code, 200)
            self.assertTrue(last.json()['correct'])
        return last.json() if last else None

    def test_team_hunt_shares_progress_and_points(self):
        # Alice solves one challenge type; the points land on the team.
        result = self._solve(self.client, 'great-wall', types={'vocab'})
        self.assertEqual(result['points'], 100)
        team = TreasureHuntProgress.objects.get(mode='team', team_pair=self.pair)
        self.assertEqual(team.total_score, 100)
        # Bob sees Alice's points in the shared state.
        state = self._team_state(self.bob_client)
        self.assertEqual(state['mode'], 'team')
        self.assertEqual(state['score'], 100)
        # Bob solves the remaining three types — paid once each, and the
        # shared solved record completes the stop for the team.
        result = self._solve(self.bob_client, 'great-wall',
                             types={'pronunciation', 'conversation', 'idiom'})
        self.assertTrue(result['stop_completed'])
        team.refresh_from_db()
        self.assertEqual(team.total_score, 400)
        self.assertEqual(team.completed_stops, ['great-wall'])
        self.assertEqual(len(team.treasures), 1)
        # Alice now sees the stop completed too.
        state = self._team_state(self.client)
        self.assertEqual(state['stops'][0]['status'], 'completed')
        self.assertEqual(state['treasures_collected'], 1)

    def test_team_points_paid_once_per_type(self):
        self._solve(self.client, 'great-wall', types={'vocab'})
        # Bob answers the same type in his own session: correct, but the
        # team is not paid twice.
        result = self._solve(self.bob_client, 'great-wall', types={'vocab'})
        self.assertEqual(result['points'], 0)
        team = TreasureHuntProgress.objects.get(mode='team', team_pair=self.pair)
        self.assertEqual(team.total_score, 100)

    def test_team_hunt_is_separate_from_solo(self):
        self._solve(self.client, 'great-wall', types={'vocab'})
        solo_state = self.client.get(reverse('treasure_hunt_state')).json()
        self.assertEqual(solo_state['score'], 0)
        self.assertFalse(TreasureHuntProgress.objects.filter(
            student=self.alice, mode='solo', total_score__gt=0).exists())

    def test_weekly_rankings_and_goal_update(self):
        self._solve(self.client, 'great-wall',
                    types={'vocab', 'pronunciation', 'conversation', 'idiom'})
        weekly = WeeklyTeamPoints.objects.get(pair=self.pair)
        self.assertEqual(weekly.points, 400)
        response = self.bob_client.get(reverse('study_buddy'))
        self.assertContains(response, 'Alice')
        self.assertContains(response, '400')
        self.assertContains(response, "this week's rankings")

    def test_treasure_hunt_page_offers_team_toggle(self):
        response = self.client.get(reverse('treasure_hunt'))
        self.assertContains(response, 'Team Hunt with Bob')
        response = self.client.get(reverse('treasure_hunt') + '?mode=team')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'points, treasures and clues are shared')

    def test_team_mode_requires_a_buddy(self):
        carol = _subscriber('carol@example.com', first='Carol')
        carol_client = Client()
        carol_client.force_login(carol)
        state = carol_client.get(reverse('treasure_hunt_state') + '?mode=team').json()
        # No buddy -> silently solo.
        self.assertEqual(state['mode'], 'solo')
        self.assertEqual(state['score'], 0)


class StudyBuddyNicknameTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)

    def _set_identity(self, client, **data):
        return client.post(reverse('study_buddy_identity'), data)

    def _bob_profile(self):
        return StudyBuddyProfile.objects.get(student=self.bob)

    def test_saving_a_nickname(self):
        self._set_identity(self.bob_client, nickname='PandaPal')
        profile = self._bob_profile()
        self.assertEqual(profile.nickname, 'PandaPal')
        self.assertFalse(profile.nickname_only)
        # Bob's own page shows the identity section with it pre-filled.
        response = self.bob_client.get(reverse('study_buddy'))
        self.assertContains(response, 'Your Study Buddy identity')
        self.assertContains(response, 'value="PandaPal"')

    def test_nickname_only_without_nickname_is_rejected(self):
        self._set_identity(self.bob_client, nickname='', nickname_only='1')
        profile = self._bob_profile()
        self.assertFalse(profile.nickname_only)
        self.assertEqual(profile.nickname, '')
        # Whitespace-only nicknames count as empty too.
        self._set_identity(self.bob_client, nickname='   ', nickname_only='1')
        profile = self._bob_profile()
        self.assertFalse(profile.nickname_only)

    def test_identity_section_only_for_opted_in_students(self):
        carol = _subscriber('carol@example.com', first='Carol')
        carol_client = Client()
        carol_client.force_login(carol)
        response = carol_client.get(reverse('study_buddy'))
        self.assertNotContains(response, 'Your Study Buddy identity')
        _opt_in(carol_client)
        response = carol_client.get(reverse('study_buddy'))
        self.assertContains(response, 'Your Study Buddy identity')
        self.assertContains(response, 'Other students see you as')
        self.assertContains(response, 'Carol Student')

    def test_nickname_only_student_appears_by_nickname_in_finder(self):
        self._set_identity(self.bob_client, nickname='PandaPal',
                           nickname_only='1')
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'PandaPal')
        self.assertNotContains(response, 'Bob Student')

    def test_nickname_set_but_not_only_shows_real_name(self):
        self._set_identity(self.bob_client, nickname='PandaPal')
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'Bob Student')

    def test_nickname_appears_in_invitations(self):
        self._set_identity(self.bob_client, nickname='PandaPal',
                           nickname_only='1')
        # Bob invites Alice: her received list shows the nickname only.
        self.bob_client.post(reverse('study_buddy_invite', args=[self.alice.pk]))
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'PandaPal')
        self.assertNotContains(response, 'Bob Student')
        invite = BuddyInvitation.objects.get(sender=self.bob, receiver=self.alice)
        self.client.post(reverse('study_buddy_invite_respond', args=[invite.pk]),
                         {'action': 'decline'})
        # Alice invites Bob: her sent list also shows the nickname only.
        self.client.post(reverse('study_buddy_invite', args=[self.bob.pk]))
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'PandaPal')
        self.assertNotContains(response, 'Bob Student')

    def test_nickname_on_buddy_dashboard_and_message_labels(self):
        self._set_identity(self.bob_client, nickname='PandaPal',
                           nickname_only='1')
        _pair_up(self.client, self.bob_client, self.alice, self.bob)
        self.bob_client.post(reverse('study_buddy_message'),
                             {'body': '你好！一起練習吧！'})
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'Your Study Buddy:')
        self.assertContains(response, 'PandaPal')
        self.assertContains(response, '你好！一起練習吧！')
        self.assertNotContains(response, 'Bob Student')

    def test_rankings_use_public_names(self):
        self._set_identity(self.bob_client, nickname='PandaPal',
                           nickname_only='1')
        pair = _pair_up(self.client, self.bob_client, self.alice, self.bob)
        add_team_points(pair, 400)
        # Alice sees her own real name and Bob's nickname.
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'Alice Student')
        self.assertContains(response, 'PandaPal')
        self.assertNotContains(response, 'Bob Student')
        # Bob sees his own real name and Alice's real name.
        response = self.bob_client.get(reverse('study_buddy'))
        self.assertContains(response, 'Alice Student')
        self.assertContains(response, 'Bob Student')

    def test_own_identity_section_shows_current_preference(self):
        self._set_identity(self.bob_client, nickname='PandaPal',
                           nickname_only='1')
        response = self.bob_client.get(reverse('study_buddy'))
        self.assertContains(response, 'value="PandaPal"')
        self.assertContains(response, 'Other students see you as')
        self.assertContains(response, 'PandaPal')
        self.assertContains(response, 'sb-nickname-only" checked')


class StudyBuddyIdentityImageTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.client.force_login(self.alice)
        _opt_in(self.client)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        _opt_in(self.bob_client)

    def _bob_profile(self):
        return StudyBuddyProfile.objects.get(student=self.bob)

    def _medallion_fragment(self, profile, size):
        img = identity_image(profile)
        return (f'--sbsize:{size}px;background:{img["gradient"]}" '
                f'aria-hidden="true">{img["emoji"]}')

    def test_picker_renders_for_opted_in_students(self):
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, 'Upload a picture')
        self.assertContains(response, 'Choose an avatar')
        self.assertContains(response, 'Choose an animal')
        self.assertContains(response, 'value="avatar:cool"')
        self.assertContains(response, 'value="animal:fox"')
        self.assertContains(response, 'name="image_file"')
        # A student who has not opted in gets no picker.
        carol = _subscriber('carol@example.com', first='Carol')
        carol_client = Client()
        carol_client.force_login(carol)
        response = carol_client.get(reverse('study_buddy'))
        self.assertNotContains(response, 'Choose an avatar')

    def test_default_medallion_shows_when_nothing_chosen(self):
        response = self.client.get(reverse('study_buddy'))
        # Bob appears in Alice's finder with the default panda medallion.
        self.assertContains(response, self._medallion_fragment(
            self._bob_profile(), 40))
        self.assertContains(response, '🐼')

    def test_avatar_choice_persists_and_renders_for_others(self):
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_choice': 'avatar:cool'})
        profile = self._bob_profile()
        self.assertEqual(profile.image_type, 'avatar')
        self.assertEqual(profile.image_key, 'cool')
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, self._medallion_fragment(profile, 40))

    def test_animal_choice_persists_and_renders_for_others(self):
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_choice': 'animal:fox'})
        profile = self._bob_profile()
        self.assertEqual(profile.image_type, 'animal')
        self.assertEqual(profile.image_key, 'fox')
        response = self.client.get(reverse('study_buddy'))
        self.assertContains(response, self._medallion_fragment(profile, 40))

    def test_switch_back_to_default(self):
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_choice': 'avatar:cool'})
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_choice': 'default'})
        profile = self._bob_profile()
        self.assertEqual(profile.image_type, 'animal')
        self.assertEqual(profile.image_key, 'panda')

    def test_uploaded_image_is_stored_and_resized(self):
        import io
        import os
        import tempfile

        from PIL import Image

        buffer = io.BytesIO()
        Image.new('RGB', (600, 300), (200, 30, 30)).save(buffer, 'PNG')
        upload = SimpleUploadedFile('me.png', buffer.getvalue(),
                                    content_type='image/png')
        media_root = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media_root):
            self.bob_client.post(reverse('study_buddy_identity'),
                                 {'image_file': upload})
            profile = self._bob_profile()
            self.assertEqual(profile.image_type, 'upload')
            self.assertTrue(profile.image_upload)
            stored_path = profile.image_upload.path
            self.assertTrue(os.path.exists(stored_path))
            with Image.open(stored_path) as stored:
                # Center-cropped square, capped at 256x256.
                self.assertEqual(stored.size, (256, 256))
            # Alice sees the uploaded picture in her finder.
            response = self.client.get(reverse('study_buddy'))
            self.assertContains(response, 'sb-avatar-img')
            self.assertContains(response, '/media/study_buddy/')

    def test_non_image_upload_is_rejected(self):
        upload = SimpleUploadedFile('notes.txt', b'just some text',
                                    content_type='text/plain')
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_file': upload})
        profile = self._bob_profile()
        self.assertEqual(profile.image_type, 'animal')
        self.assertFalse(profile.image_upload)

    def test_identity_image_shows_on_buddy_dashboard(self):
        self.bob_client.post(reverse('study_buddy_identity'),
                             {'image_choice': 'animal:owl'})
        _pair_up(self.client, self.bob_client, self.alice, self.bob)
        response = self.client.get(reverse('study_buddy'))
        # The buddy dashboard header shows Bob's owl at the large size.
        self.assertContains(response, self._medallion_fragment(
            self._bob_profile(), 64))
