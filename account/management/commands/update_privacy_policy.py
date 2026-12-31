"""One-off content update for the live Privacy Policy (Cece, 2026-12-31).

Two changes, both idempotent:
1. Section 7 ("Information We Do Not Sell") is strengthened from
   "does not sell your personal information for money" to an explicit
   never-sell-to-third-parties commitment covering email addresses
   and birthdays.
2. A "Birthday and Age Information" section is inserted before the
   Contact section: students' birthdays are used only to derive the
   age used as a Study Buddy pairing indicator; the age is never
   displayed to other users and age matching can be turned off.

Run with --commit to write; without it, only reports what would change.
"""
from django.core.management.base import BaseCommand

from account.models import PrivacyPolicy

OLD_SELL_LINE = 'PandaSpeak does not sell your personal information for money.'
NEW_SELL_LINE = (
    'PandaSpeak never sells your personal information to third parties. '
    'We do not sell, rent, or trade your email address, birthday, or any '
    'other personal information, and we never share it with third parties '
    'for their own marketing.'
)
SECTION_MARKER = 'Birthday and Age Information'
NEW_SECTION = (
    'Birthday and Age Information\n'
    'Students provide their birthday when registering. PandaSpeak uses it '
    'only to work out the student\u2019s age, which is one of the indicators '
    'used to match students with a suitable Study Buddy. Your age is never '
    'displayed to other users, and you can turn age-based matching off at '
    'any time in your Study Buddy settings. Like all personal information '
    'on PandaSpeak, your birthday is stored securely in PandaSpeak\u2019s '
    'private database and is never sold to third parties.'
)
CONTACT_ANCHOR = '15. Contact Us'


class Command(BaseCommand):
    help = 'Strengthen the Privacy Policy never-sell wording and add the birthday/age section.'

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true',
                            help='Write the changes (default is a dry run).')

    def handle(self, *args, **options):
        policy = PrivacyPolicy.objects.first()
        if policy is None:
            self.stdout.write('No PrivacyPolicy record found; nothing to do.')
            return
        content = policy.content or ''
        changed = False

        if OLD_SELL_LINE in content:
            content = content.replace(OLD_SELL_LINE, NEW_SELL_LINE)
            changed = True
            self.stdout.write('Section 7 never-sell wording: would update.')
        elif NEW_SELL_LINE in content:
            self.stdout.write('Section 7 never-sell wording: already updated.')
        else:
            self.stdout.write('Section 7 sell line not found; left as-is.')

        if SECTION_MARKER in content:
            self.stdout.write('Birthday/age section: already present.')
        elif CONTACT_ANCHOR in content:
            content = content.replace(
                CONTACT_ANCHOR, NEW_SECTION + '\n\n' + CONTACT_ANCHOR, 1)
            changed = True
            self.stdout.write('Birthday/age section: would insert before Contact.')
        else:
            content = content.rstrip() + '\n\n' + NEW_SECTION
            changed = True
            self.stdout.write('Birthday/age section: would append at the end.')

        if not changed:
            self.stdout.write('Nothing to change.')
            return
        if options['commit']:
            policy.content = content
            policy.save(update_fields=['content', 'last_updated'])
            self.stdout.write('COMMITTED: Privacy Policy updated.')
        else:
            self.stdout.write('DRY RUN — nothing written.')
