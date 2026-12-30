"""Delete past class time slots that were never booked (Cece, 2026-12-30).

Cece's rule: "Delete all classes in the past from the system and only
keep the ones booked." A time slot counts as past once its end time has
passed. Any past slot that has at least one booking record (any status)
is kept, together with its bookings — deleting a slot would cascade to
its bookings. Future slots and the courses themselves are never touched.

Dry-run by default: pass --commit to actually delete.
"""

from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone

from course.models import TimeSlot


class Command(BaseCommand):
    help = "Delete past time slots with no bookings (dry-run unless --commit)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--commit",
            action="store_true",
            help="Actually delete. Without this flag, only counts are printed.",
        )

    def handle(self, *args, **options):
        now = timezone.now()
        past_slots = TimeSlot.objects.filter(end_time__lt=now).annotate(
            booking_count=Count("bookings")
        )
        kept = past_slots.filter(booking_count__gt=0)
        deletable = past_slots.filter(booking_count=0)

        self.stdout.write(f"Past time slots (ended before {now.isoformat()}): {past_slots.count()}")
        self.stdout.write(f"  kept (have bookings): {kept.count()}")
        self.stdout.write(f"  deletable (never booked): {deletable.count()}")

        if not options["commit"]:
            self.stdout.write("DRY RUN — nothing deleted. Re-run with --commit to delete.")
            return

        deleted_count, _ = deletable.delete()
        self.stdout.write(f"DELETED {deleted_count} time slot(s).")
