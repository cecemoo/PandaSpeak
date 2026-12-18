"""Seed Cece's sentence patterns and derive more from saved sentences.

Usage: python manage.py derive_sentence_patterns [--force]

Seeds are always applied (idempotent). Derivation groups real saved
sentences that share a frame — including multi-slot frames whose
sentences differ in two or three words at once — and is re-run only
with --force once derived patterns exist.
"""
from django.core.management.base import BaseCommand

from teacher.sentence_patterns import ensure_sentence_patterns


class Command(BaseCommand):
    help = 'Seed and derive sentence patterns from saved sentences.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force', action='store_true',
            help='Re-run derivation even if derived patterns already exist.')

    def handle(self, *args, **options):
        ensure_sentence_patterns(force_derive=options['force'])
        self.stdout.write(self.style.SUCCESS(
            'Sentence patterns are seeded and derived.'))
