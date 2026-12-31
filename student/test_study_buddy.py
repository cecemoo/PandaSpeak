"""Tests for Study Buddy: opt-in, invitations, messaging, team hunts,
weekly rankings, block and report."""
import json
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from account.models import CustomUser
from student.models import (
    BuddyBlock, BuddyHighFive, BuddyInvitation, BuddyMessage, BuddyPair,
    BuddyReport, StudyBuddyProfile, TreasureHuntProgress, WeeklyTeamPoints,
)
from student.meetings import participant_identity
from student.study_buddy import (
    add_student_points, add_team_points, current_pair, identity_image,
    identity_is_set, pair_between, total_progress_leaderboard,
)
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


def _make_pair(user_a, user_b):
    """Opt both students in and pair them up; returns the BuddyPair.

    (Does not use _pair_up: that helper fetches BuddyPair.objects.get(),
    which only works when a single pair exists.)
    """
    client_a, client_b = Client(), Client()
    client_a.force_login(user_a)
    client_b.force_login(user_b)
    _opt_in(client_a)
    _opt_in(client_b)
    client_a.post(reverse('study_buddy_invite', args=[user_b.pk]))
    invite = BuddyInvitation.objects.get(sender=user_a, receiver=user_b)
    client_b.post(reverse('study_buddy_invite_respond', args=[invite.pk]),
                  {'action': 'accept'})
    return pair_between(user_a, user_b)


class StudyBuddyLeaderboardTests(TestCase):
    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.dan = _subscriber('dan@example.com', first='Dan')
        self.erin = _subscriber('erin@example.com', first='Erin')
        self.pair = _make_pair(self.alice, self.bob)
        self.pair2 = _make_pair(self.dan, self.erin)
        self.carol_client = Client()
        self.carol_client.force_login(self.carol)

    def test_pair_counted_once_with_combined_total(self):
        add_team_points(self.pair, 300)
        add_student_points(self.alice, 50)
        add_student_points(self.bob, 20)
        add_student_points(self.carol, 100)
        board = total_progress_leaderboard()
        # Two pairs + Carol = 3 entries; the scoreless pair is listed too.
        self.assertEqual(len(board), 3)
        top = board[0]
        self.assertEqual(top['pair'], self.pair)
        # Team points + both members' solo points, counted once each.
        self.assertEqual(top['points'], 370)
        self.assertEqual(top['rank'], 1)
        self.assertEqual(set(top['user_ids']), {self.alice.pk, self.bob.pk})
        solo_entries = [e for e in board if e['pair'] is None]
        self.assertEqual(len(solo_entries), 1)
        self.assertEqual(solo_entries[0]['user_ids'], [self.carol.pk])
        self.assertEqual(solo_entries[0]['points'], 100)
        self.assertEqual(solo_entries[0]['rank'], 2)
        # Paired students never appear again as solo entries.
        all_ids = [uid for e in board for uid in e['user_ids']]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_dashboard_shows_everyone_in_progress_order(self):
        add_team_points(self.pair2, 500)
        add_team_points(self.pair, 300)
        add_student_points(self.alice, 70)
        add_student_points(self.carol, 100)
        response = self.carol_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Study Buddy Progress Leaderboard')
        content = response.content.decode()
        dan_erin = content.find('Dan Student &amp; Erin Student')
        alice_bob = content.find('Alice Student &amp; Bob Student')
        carol = content.find('Carol Student')
        self.assertTrue(0 < dan_erin < alice_bob < carol)

    def test_leaderboard_shows_nicknames(self):
        bob_client = Client()
        bob_client.force_login(self.bob)
        bob_client.post(reverse('study_buddy_identity'),
                        {'nickname': 'PandaPal', 'nickname_only': '1'})
        add_team_points(self.pair, 300)
        response = self.carol_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'PandaPal')
        self.assertNotContains(response, 'Bob Student')


class BuddyHighFiveTests(TestCase):
    """High-fives are earned by moving UP the total-progress
    leaderboard: each move-up event makes one high-five available to
    each member of the pair."""

    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.dan = _subscriber('dan@example.com', first='Dan')
        self.erin = _subscriber('erin@example.com', first='Erin')
        self.frank = _subscriber('frank@example.com', first='Frank')
        self.grace = _subscriber('grace@example.com', first='Grace')
        self.pair = _make_pair(self.alice, self.bob)
        self.pair2 = _make_pair(self.dan, self.erin)
        self.pair3 = _make_pair(self.frank, self.grace)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)

    def _baseline(self):
        """Run one leaderboard computation so every pair's baseline
        rank is recorded (first sight never triggers a high-five)."""
        total_progress_leaderboard()

    def test_no_high_five_without_a_move_up(self):
        add_team_points(self.pair, 300)  # Rank 1 from the very start.
        self._baseline()
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'High-five Bob Student')
        self.alice_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 0)

    def test_move_up_makes_high_five_available_and_partner_sees_it(self):
        add_team_points(self.pair2, 500)
        add_team_points(self.pair, 300)  # Alice & Bob start 2nd.
        self._baseline()
        self.alice_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 0)
        # The pair overtakes Dan & Erin: a move-up event.
        add_team_points(self.pair, 300)
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'moved up to #1')
        self.assertContains(response, 'High-five Bob Student')
        self.alice_client.post(reverse('study_buddy_high_five'))
        high_five = BuddyHighFive.objects.get()
        self.assertEqual(high_five.pair, self.pair)
        self.assertEqual(high_five.sender, self.alice)
        self.assertEqual(high_five.receiver, self.bob)
        # Bob's dashboard tells him about it, and Bob still has his
        # own high-five available for the same event.
        response = self.bob_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'high-fived you today')
        self.assertContains(response, 'High-five Alice Student')
        # Alice's dashboard now shows the sent state, not the button.
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'High-five sent for reaching #1')
        self.assertNotContains(response, 'High-five Bob Student')

    def test_high_five_once_per_member_per_move_up(self):
        add_team_points(self.pair3, 900)
        add_team_points(self.pair2, 500)
        add_team_points(self.pair, 300)  # Alice & Bob start 3rd.
        self._baseline()
        # Move up to 2nd: one high-five each.
        add_team_points(self.pair, 300)
        self.alice_client.post(reverse('study_buddy_high_five'))
        self.alice_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 1)
        # Bob's availability is independent of Alice's.
        self.bob_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 2)
        # A further move up (to 1st) makes a new high-five available.
        add_team_points(self.pair, 400)
        self.alice_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 3)
        high_fives = BuddyHighFive.objects.filter(sender=self.alice)
        self.assertEqual(high_fives.count(), 2)

    def test_unpaired_student_cannot_high_five(self):
        add_student_points(self.carol, 500)
        carol_client = Client()
        carol_client.force_login(self.carol)
        carol_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 0)

    def test_high_five_goes_only_to_the_partner(self):
        add_team_points(self.pair, 900)
        add_team_points(self.pair2, 300)  # Dan & Erin start 2nd.
        self._baseline()
        add_team_points(self.pair2, 300)  # Still 2nd: no move-up yet.
        dan_client = Client()
        dan_client.force_login(self.dan)
        dan_client.post(reverse('study_buddy_high_five'))
        self.assertEqual(BuddyHighFive.objects.count(), 0)
        add_team_points(self.pair2, 400)  # Now 1st: move-up event.
        dan_client.post(reverse('study_buddy_high_five'))
        high_five = BuddyHighFive.objects.get()
        self.assertEqual(high_five.sender, self.dan)
        self.assertEqual(high_five.receiver, self.erin)
        # Nobody outside the pair received anything.
        self.assertFalse(BuddyHighFive.objects.filter(
            receiver=self.alice).exists())
        response = self.bob_client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'high-fived you today')


class BuddyChatTests(TestCase):
    """The dashboard chat section surfaces the existing free-text
    BuddyMessage thread between the two members of a pair."""

    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.dan = _subscriber('dan@example.com', first='Dan')
        self.erin = _subscriber('erin@example.com', first='Erin')
        self.pair = _make_pair(self.alice, self.bob)
        self.pair2 = _make_pair(self.dan, self.erin)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)

    def test_partners_exchange_messages_on_the_dashboard(self):
        self.bob_client.post(reverse('study_buddy_message'),
                             {'body': 'Hi Alice, let us practice!'})
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Chat with Bob Student')
        self.assertContains(response, 'Hi Alice, let us practice!')
        self.assertContains(response, 'Bob Student ·')
        # Alice replies from the dashboard chat box and stays there.
        response = self.alice_client.post(
            reverse('study_buddy_message'),
            {'body': 'Hi Bob!', 'from': 'dashboard'})
        self.assertRedirects(response, reverse('student_dashboard'))
        self.assertEqual(BuddyMessage.objects.count(), 2)
        response = self.bob_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Chat with Alice Student')
        self.assertContains(response, 'Hi Bob!')
        self.assertContains(response, 'Alice Student ·')

    def test_unpaired_student_sees_no_chat(self):
        carol_client = Client()
        carol_client.force_login(self.carol)
        response = carol_client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'Chat with')
        self.assertNotContains(response, 'Message your buddy')
        # And Carol cannot post into any pair's thread.
        carol_client.post(reverse('study_buddy_message'), {'body': 'hello?'})
        self.assertEqual(BuddyMessage.objects.count(), 0)

    def test_other_pairs_cannot_read_the_conversation(self):
        self.bob_client.post(reverse('study_buddy_message'),
                             {'body': 'Our secret practice plan'})
        dan_client = Client()
        dan_client.force_login(self.dan)
        response = dan_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Chat with Erin Student')
        self.assertNotContains(response, 'Our secret practice plan')


class PostSubscriptionIdentityTests(TestCase):
    """After subscribing, a student sets one shared identity —
    nickname + picture — used by meeting rooms, the leaderboard and
    buddy chat. The prompt shows on the subscription success page
    and the dashboard until it is set; it stays editable after."""

    def setUp(self):
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)

    def _profile(self, user):
        return StudyBuddyProfile.objects.filter(student=user).first()

    def test_setup_saves_nickname_and_preset_picture(self):
        response = self.alice_client.post(
            reverse('identity_setup'),
            {'nickname': 'PandaPal', 'image_choice': 'animal:fox'})
        self.assertRedirects(response, reverse('student_dashboard'))
        profile = self._profile(self.alice)
        self.assertEqual(profile.nickname, 'PandaPal')
        self.assertEqual(profile.image_type, 'animal')
        self.assertEqual(profile.image_key, 'fox')
        self.assertTrue(identity_is_set(profile))

    def test_setup_requires_a_nickname(self):
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': '', 'image_choice': 'animal:fox'})
        profile = self._profile(self.alice)
        self.assertEqual(profile.nickname, '')
        self.assertFalse(identity_is_set(profile))
        # Whitespace-only and over-long nicknames are rejected too.
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': '   '})
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': 'x' * 31})
        profile.refresh_from_db()
        self.assertEqual(profile.nickname, '')

    def test_setup_can_edit_identity_later(self):
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': 'PandaPal',
                                'image_choice': 'animal:fox'})
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': 'PandaPro',
                                'image_choice': 'avatar:cool'})
        profile = self._profile(self.alice)
        self.assertEqual(profile.nickname, 'PandaPro')
        self.assertEqual(profile.image_type, 'avatar')
        self.assertEqual(profile.image_key, 'cool')

    def test_setup_upload_picture(self):
        import io
        import os
        import tempfile

        from PIL import Image

        buffer = io.BytesIO()
        Image.new('RGB', (400, 200), (30, 30, 200)).save(buffer, 'PNG')
        upload = SimpleUploadedFile('me.png', buffer.getvalue(),
                                    content_type='image/png')
        media_root = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media_root):
            self.alice_client.post(reverse('identity_setup'),
                                   {'nickname': 'PandaPal',
                                    'image_file': upload})
            profile = self._profile(self.alice)
            self.assertEqual(profile.image_type, 'upload')
            self.assertTrue(profile.image_upload)
            self.assertTrue(os.path.exists(profile.image_upload.path))
            self.assertTrue(identity_is_set(profile))

    def test_dashboard_prompt_only_for_subscribed_without_identity(self):
        # Subscribed, identity not set: the setup prompt shows.
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Set up your PandaSpeak identity')
        # Once set, the prompt becomes the editable identity card.
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': 'PandaPal',
                                'image_choice': 'animal:fox'})
        response = self.alice_client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'Set up your PandaSpeak identity')
        self.assertContains(response, 'Your identity')
        self.assertContains(response, 'PandaPal')
        # A student without a subscription never sees the prompt.
        dave = CustomUser.objects.create_user(
            email='dave@example.com', password='unused-password-123',
            first_name='Dave', last_name='Student')
        dave.learning_level = 'level1'
        dave.save()
        dave_client = Client()
        dave_client.force_login(dave)
        response = dave_client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'Set up your PandaSpeak identity')
        self.assertNotContains(response, 'identity/setup')

    def test_success_page_prompts_for_identity(self):
        from unittest.mock import patch

        subscription = Subscription.objects.get(user=self.alice)
        details = {'custom_id': str(self.alice.pk), 'status': 'ACTIVE'}
        with patch('subscription.paypal_subscription_views.'
                   '_paypal_subscription_details', return_value=details), \
             patch('subscription.paypal_subscription_views.'
                   '_sync_verified_paypal_subscription',
                   return_value=subscription):
            response = self.alice_client.get(
                reverse('subscription_success') + '?subscription_id=TEST123')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Set up your PandaSpeak identity')
        self.assertContains(response, 'identity/setup')

    def test_meeting_room_uses_chosen_identity(self):
        self.alice_client.post(reverse('identity_setup'),
                               {'nickname': 'PandaPal',
                                'image_choice': 'animal:owl'})
        identity = participant_identity(self.alice)
        # A set nickname wins on the meeting nameplate, with the
        # chosen picture — even without the nickname-only toggle.
        self.assertEqual(identity['name'], 'PandaPal')
        self.assertEqual(identity['image']['emoji'], '🦉')

    def test_leaderboard_uses_chosen_nickname_and_picture(self):
        pair = _make_pair(self.alice, self.bob)
        bob_client = Client()
        bob_client.force_login(self.bob)
        bob_client.post(reverse('identity_setup'),
                        {'nickname': 'Bobby', 'nickname_only': '1',
                         'image_choice': 'animal:owl'})
        add_team_points(pair, 100)
        carol_client = Client()
        carol_client.force_login(self.carol)
        response = carol_client.get(reverse('student_dashboard'))
        self.assertContains(response, 'Bobby')
        self.assertContains(
            response,
            '--sbsize:30px;background:linear-gradient(135deg,#e7e5e4,#d6d3d1)'
            '" aria-hidden="true">🦉')


class StudyBuddyAgeIndicatorTests(TestCase):
    """Age as a Study Buddy pairing indicator (Cece, 2026-12-31): the
    age comes from the birthday given on the register form; classmates
    at the same level sort by age gap, and anyone within five years is
    flagged as a similar age."""

    def setUp(self):
        import datetime
        self.alice = _subscriber('alice@example.com', first='Alice')
        self.alice.date_of_birth = datetime.date(2000, 6, 15)
        self.alice.save()
        self.bob = _subscriber('bob@example.com', first='Bob')
        self.bob.date_of_birth = datetime.date(2002, 6, 15)  # 2 years apart
        self.bob.save()
        self.carol = _subscriber('carol@example.com', first='Carol')
        self.carol.date_of_birth = datetime.date(1980, 6, 15)  # 20 years apart
        self.carol.save()
        self.dan = _subscriber('dan@example.com', first='Dan')  # no birthday
        self.client.force_login(self.alice)
        _opt_in(self.client)
        for user in (self.bob, self.carol, self.dan):
            other = Client()
            other.force_login(user)
            _opt_in(other)

    def test_discover_flags_similar_age_and_sorts_by_age_gap(self):
        response = self.client.get(reverse('study_buddy'))
        discover = response.context['discover']
        names = [entry['name'] for entry in discover]
        self.assertEqual(names, ['Bob Student', 'Carol Student', 'Dan Student'])
        by_name = {entry['name']: entry for entry in discover}
        self.assertTrue(by_name['Bob Student']['close_age'])
        self.assertEqual(by_name['Bob Student']['age_diff'], 2)
        self.assertFalse(by_name['Carol Student']['close_age'])
        self.assertEqual(by_name['Carol Student']['age_diff'], 20)
        self.assertIsNone(by_name['Dan Student']['age_diff'])
        self.assertContains(response, 'Similar age')
        # Privacy (Cece, 2026-12-31): nobody's exact age is ever shown.
        self.assertNotContains(response, f'Age {self.bob.current_age}')
        self.assertNotContains(response, f'Age {self.carol.current_age}')
        for entry in discover:
            self.assertNotIn('age', entry)

    def test_age_matching_opt_out_hides_and_unmatches(self):
        profile = self.carol.study_buddy_profile
        profile.use_age_for_matching = False
        profile.save(update_fields=['use_age_for_matching'])
        response = self.client.get(reverse('study_buddy'))
        discover = response.context['discover']
        by_name = {entry['name']: entry for entry in discover}
        # Carol opted out: no age signal for her at all.
        self.assertIsNone(by_name['Carol Student']['age_diff'])
        self.assertFalse(by_name['Carol Student']['close_age'])
        self.assertNotContains(response, f'Age {self.carol.current_age}')

    def test_student_without_birthday_can_pair_with_anyone(self):
        # Cece (2026-12-31): a student who never registered an age can
        # be paired with anyone — no birthday on file never blocks an
        # invitation or a pairing; age only orders the finder.
        dan_client = Client()
        dan_client.force_login(self.dan)
        pair = _pair_up(self.client, dan_client, self.alice, self.dan)
        self.assertIsNotNone(pair)
        self.assertEqual(current_pair(self.alice), pair)

    def test_age_matching_checkbox_saves_from_identity_form(self):
        self.client.post(reverse('identity_setup'), {
            'nickname': 'Al', 'date_of_birth': '2000-06-15',
            'age_matching_present': '1'})
        profile = self.alice.study_buddy_profile
        profile.refresh_from_db()
        self.assertFalse(profile.use_age_for_matching)
        self.client.post(reverse('identity_setup'), {
            'nickname': 'Al', 'date_of_birth': '2000-06-15',
            'age_matching_present': '1', 'use_age_for_matching': '1'})
        profile.refresh_from_db()
        self.assertTrue(profile.use_age_for_matching)

    def test_identity_setup_saves_birthday(self):
        import datetime
        self.client.post(reverse('identity_setup'), {
            'nickname': 'Al', 'date_of_birth': '1999-03-02'})
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.date_of_birth, datetime.date(1999, 3, 2))

    def test_buddy_identity_saves_birthday(self):
        import datetime
        self.client.post(reverse('study_buddy_identity'), {
            'nickname': 'Al', 'date_of_birth': '1998-04-05'})
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.date_of_birth, datetime.date(1998, 4, 5))

    def test_future_birthday_rejected_on_identity_form(self):
        import datetime
        self.client.post(reverse('identity_setup'), {
            'nickname': 'Al', 'date_of_birth': '2999-01-01'})
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.date_of_birth, datetime.date(2000, 6, 15))
