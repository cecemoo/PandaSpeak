"""Sync the Listening Practice seed content into the database.

Creates/updates ListeningDialogue and ListeningQuestion rows from
student/listening_data.py (the same sync the list view performs lazily
via ensure_listening_dialogues). Run `generate_listening_audio`
afterwards to produce/attach the audio files.

Usage:
    python manage.py seed_listening_practice
"""
from django.core.management.base import BaseCommand

from student.listening_views import ensure_listening_dialogues
from student.models import ListeningDialogue


class Command(BaseCommand):
    help = 'Seed Listening Practice dialogues and questions from student/listening_data.py.'

    def handle(self, *args, **options):
        ensure_listening_dialogues()
        count = ListeningDialogue.objects.count()
        self.stdout.write(self.style.SUCCESS(
            f'Listening Practice seeded: {count} dialogues in the database.'))
