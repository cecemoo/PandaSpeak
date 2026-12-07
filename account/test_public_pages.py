"""Content tests for the public Home, About Us, and FAQ pages.

The Home and FAQ pages describe the current feature set (Panda
Teacher, Treasure Hunt Adventure, Study Buddy, Famous Spots & Food
Map, and the other recent dashboard features). The About Us page is
the deliberate exception: since 2026-12-07 it uses a leading,
curiosity-first tone that teases what PandaSpeak offers without
describing or itemising the features, keeping only a one-line
Refer & Earn mention.
"""
from django.test import TestCase
from django.urls import reverse


class PublicPageContentTests(TestCase):
    def _get(self, url_name):
        response = self.client.get(reverse(url_name))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_home_describes_new_features(self):
        html = self._get('home')
        for name in ('Panda Teacher', 'Treasure Hunt Adventure',
                     'Study Buddy', 'Famous Spots &amp; Food',
                     'Create Your Own Bingo', 'Word Drop',
                     'Dialogue Listening', 'Cultural Insights',
                     'Chinese History', 'My Weekly Adventure',
                     '60-Second Chinese Challenge'):
            self.assertIn(name, html)

    def test_about_teases_without_describing_features(self):
        # Cece's 2026-12-07 direction: the About page leads the reader
        # with curiosity and must NOT describe or itemise the offerings.
        html = self._get('about')
        for name in ('Panda Teacher', 'Treasure Hunt Adventure',
                     'Famous Spots &amp; Food', 'Study Buddy',
                     'Word Drop', 'My Weekly Adventure',
                     "I've got this", '學中文很快樂'):
            self.assertNotIn(name, html)
        for text in ("What's Inside? Come and See",
                     'better discovered than described'):
            self.assertIn(text, html)

    def test_about_keeps_one_line_cash_referral_mention(self):
        # The About page keeps a single short Refer & Earn line; the
        # full program details live in the FAQ and Terms pages.
        html = self._get('about')
        for text in ('Refer &amp; Earn', '$1 on', 'every payment'):
            self.assertIn(text, html)
        for text in ('Grow Together, Earn Together',
                     'connect your own Stripe account',
                     'minimum payout $10'):
            self.assertNotIn(text, html)

    def test_faq_describes_cash_referral_program(self):
        html = self._get('faq')
        for text in ('What is the Refer &amp; Earn cash referral program?',
                     'How much do I earn from referrals, and when?',
                     'How and when do I get paid my referral earnings?',
                     'Does Refer &amp; Earn replace the free Plus month referral reward?',
                     'Where do I find my referral link and my earnings?',
                     '$10 minimum payout', 'renewals earn $1 too'):
            self.assertIn(text, html)

    def test_terms_describe_cash_referral_program(self):
        html = self._get('terms')
        for text in ('Refer &amp; Earn Cash Referral Program',
                     'staff accounts are not eligible',
                     'referring yourself',
                     '$1 for each base subscription payment ($15 per year)',
                     '$1 for each PandaSpeak Plus payment ($4.99 per month)',
                     'A payment of $0 is not a payment and earns nothing',
                     'the last touch',
                     'Once a referral is recorded, it is permanent',
                     'Stripe Connect Express account',
                     'on the 1st of the month',
                     '$10 minimum payout',
                     'carries over to the following month',
                     'refunded or disputed, the $1 earned from that payment '
                     'is reversed',
                     'Referral rewards stop while an account is blocked',
                     'you earn no new referral rewards and no referral '
                     'payout will be transferred to you',
                     'it is not paid out and not deleted',
                     'PandaSpeak may change or end the Refer &amp; Earn '
                     'program at any time'):
            self.assertIn(text, html)

    def test_terms_describe_block_rules(self):
        html = self._get('terms')
        for text in ('If you dispute a PandaSpeak charge, your account '
                     'will be blocked',
                     'blocked (deactivated) as soon as the dispute is '
                     'recorded',
                     'The block is permanent',
                     'whether the dispute is won, lost, or closed',
                     'manual decision by PandaSpeak',
                     'cannot be activated under a school or group '
                     'subscription',
                     'Account Blocking and Suspension',
                     'receive no notifications about Panda Teacher virtual '
                     'meetings',
                     'cannot opt in to a virtual meeting',
                     'cannot enter a meeting room',
                     'Blocking also freezes',
                     'no referral payouts are transferred to them',
                     'not paid out and not deleted',
                     'pandaspeaksupport@gmail.com'):
            self.assertIn(text, html)
        # The pre-2026-12-05 discretionary wording is gone: a dispute no
        # longer merely risks deletion after termination.
        self.assertNotIn('may delete the associated student account', html)

    def test_faq_referral_program_is_complete(self):
        html = self._get('faq')
        for text in ('staff accounts cannot earn referral rewards',
                     'referring yourself does not count',
                     'the last touch',
                     'the referral is permanent',
                     'a $0 payment earns nothing',
                     'on the 1st of the month'):
            self.assertIn(text, html)

    def test_faq_describes_block_rules(self):
        html = self._get('faq')
        for text in ('blocked (deactivated) as soon as the dispute is '
                     'recorded',
                     'The block is permanent',
                     'won, lost, or closed',
                     "I've been blocked — can I get my account back?",
                     'no automatic reinstatement',
                     'your Refer &amp; Earn rewards and cash transfers are '
                     'blocked too',
                     'no referral payouts are transferred to you',
                     'not paid out and not deleted',
                     'Can blocked users join virtual meetings?',
                     'receive no notifications about Panda Teacher virtual '
                     'meetings',
                     'cannot opt in to a meeting',
                     'cannot enter a meeting room'):
            self.assertIn(text, html)
        self.assertNotIn('may be terminated and deleted', html)

    def test_faq_describes_new_features_and_plus(self):
        html = self._get('faq')
        for name in ('Panda Teacher', 'Treasure Hunt Adventure',
                     'Study Buddy', 'Famous Spots &amp; Food Map',
                     'Word Drop', 'Create Your Own Bingo',
                     'Dialogue listening', 'My Weekly Adventure',
                     '60-Second Chinese Challenge', 'PandaSpeak Plus',
                     '$4.99 per month', '$15 per year'):
            self.assertIn(name, html)
