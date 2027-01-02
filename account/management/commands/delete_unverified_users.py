from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from account.models import CustomUser

# Minutes a new account may stay unverified before it is treated as
# junk. Cece (Jan 2, 2027): activation should happen right away, so
# the window matches the verification link's 30-minute life, and it
# covers teacher signups too — the Jan 2, 2027 bogus registration
# came in as a teacher, which the old 24-hour student-only sweep
# never touched. Change this one number to retune the window.
GRACE_MINUTES = 30


# Relations the system itself creates for a brand-new account at
# signup, before the person has verified or ever signed in. They are
# not user data: every teacher signup gets a Stripe-payout reminder
# notification, which otherwise makes the holds-anything guard below
# skip every unverified teacher forever (found Jan 2, 2027, when the
# bogus teacher registration survived the sweep on exactly this).
# Deleting the user cascades to them.
SYSTEM_CREATED_RELATIONS = {'notifications'}


def _related_record_count(user):
    total = 0
    for rel in user._meta.related_objects:
        if rel.get_accessor_name() in SYSTEM_CREATED_RELATIONS:
            continue
        try:
            related = getattr(user, rel.get_accessor_name())
        except Exception:
            continue
        if related is None:
            continue
        count = getattr(related, 'count', None)
        if callable(count):
            # ForeignKey / ManyToMany reverse manager.
            total += count()
        else:
            # OneToOne reverse relation: the object itself exists.
            total += 1
    return total


class Command(BaseCommand):
    help = ('Delete accounts that registered but never verified their email '
            'within the grace window and hold no data at all.')

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(minutes=GRACE_MINUTES)
        candidates = CustomUser.objects.filter(
            is_active=False,
            last_login__isnull=True,
            is_staff=False,
            is_superuser=False,
            # Verified in time but not yet active = a teacher waiting
            # on the manager's review (Cece, Jan 2, 2027). They did
            # their part; the review clock is ours, not theirs.
            email_verified_at__isnull=True,
            date_joined__lte=cutoff,
        ).values_list('pk', flat=True)
        count = 0
        for pk in candidates.iterator():
            with transaction.atomic():
                user = CustomUser.objects.select_for_update().filter(
                    pk=pk,
                    is_active=False,
                    last_login__isnull=True,
                    is_staff=False,
                    is_superuser=False,
                    email_verified_at__isnull=True,
                    date_joined__lte=cutoff,
                ).first()
                # Never delete an account that holds anything — a school
                # subscription, consent record, activity, payment, anything.
                if user is not None and _related_record_count(user) == 0:
                    user.delete()
                    count += 1
        self.stdout.write(f'Deleted {count} unverified account(s).')
