"""Content tests for the public Home, About Us, and FAQ pages.

The pages must describe the current feature set (Panda Teacher,
Treasure Hunt Adventure, Study Buddy, Famous Spots & Food Map, and
the other recent dashboard features) — added 2026-12-04 when the
pages were updated for the recently added functionalities.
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

    def test_about_describes_new_features(self):
        html = self._get('about')
        for name in ('Panda Teacher', 'Treasure Hunt Adventure',
                     'Famous Spots &amp; Food', 'Study Buddy',
                     'Word Drop', 'My Weekly Adventure',
                     "I've got this", '學中文很快樂'):
            self.assertIn(name, html)

    def test_about_describes_cash_referral_program(self):
        html = self._get('about')
        for text in ('Grow Together, Earn Together', 'Refer &amp; Earn',
                     '$1 on', 'every', 'payment they make',
                     'connect your own Stripe account', 'minimum payout $10'):
            self.assertIn(text, html)

    def test_faq_describes_cash_referral_program(self):
        html = self._get('faq')
        for text in ('What is the Refer &amp; Earn cash referral program?',
                     'How much do I earn from referrals, and when?',
                     'How and when do I get paid my referral earnings?',
                     'Does Refer &amp; Earn replace the free Plus month referral reward?',
                     'Where do I find my referral link and my earnings?',
                     '$10 minimum payout', 'renewals earn $1 too'):
            self.assertIn(text, html)

    def test_faq_describes_new_features_and_plus(self):
        html = self._get('faq')
        for name in ('Panda Teacher', 'Treasure Hunt Adventure',
                     'Study Buddy', 'Famous Spots &amp; Food Map',
                     'Word Drop', 'Create Your Own Bingo',
                     'Dialogue listening', 'My Weekly Adventure',
                     '60-Second Chinese Challenge', 'PandaSpeak Plus',
                     '$4.99 per month', '$15 per year'):
            self.assertIn(name, html)
