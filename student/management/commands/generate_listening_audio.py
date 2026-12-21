"""Generate the Listening Practice dialogue audio files.

For every ListeningDialogue (seeded from student/listening_data.py),
each script line is synthesized in its speaker's voice and the lines are
joined with short pauses into one MP3 per dialogue:

    student/static/student/listening/<slug>.mp3

Backends, in the site's usual order:
  * openai — OpenAI TTS with the speaker's assigned voice, speed and
    age/style instruction plus the standard-Mandarin rule (the pattern
    of `generate_dialogue_audio`); Traditional text is converted to
    Simplified for the engine only.
  * edge   — edge-tts with the speaker's zh-TW voice (the meeting
    audio fallback), honouring the sandbox proxy/CA setup.
  * gtts   — Google Translate TTS (zh-TW); the second speaker's lines
    are pitch-shifted by the speaker's `gtts_pitch` so the two voices
    are clearly different people.

`--backend auto` (default) uses OpenAI when OPENAI_API_KEY is set, then
edge-tts, then gTTS. The measured duration of every file is printed and
stored on the dialogue (duration_seconds). Idempotent: existing files
are skipped unless --force.

OpenAI speech speed is set per level (Cece, 2026-12-21: Level 1 slowest
and clearest, Level 2 moderate, Level 3 natural native pace):
LEVEL_SPEEDS = {1: 0.85, 2: 0.92, 3: 1.0}. `--speed` overrides the
per-level pace for every dialogue when given.

Usage:
    python manage.py generate_listening_audio [--only SLUG ...]
                                              [--backend auto|openai|edge|gtts]
                                              [--speed 0.9]
                                              [--force]
"""
import asyncio
import subprocess
import tempfile
import time
from pathlib import Path

import requests
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from student import listening_data
from student.ai_conversation_views import MANDARIN_SPEECH_CONVERTER, _api_key
from student.listening_views import ensure_listening_dialogues
from student.models import ListeningDialogue

LEVEL_SPEEDS = {1: 0.85, 2: 0.92, 3: 1.0}
MANDARIN_RULE = (
    'Read the supplied Chinese text verbatim in Standard Mandarin Chinese '
    '(Putonghua / 標準國語) pronunciation. The language is Mandarin Chinese, '
    'not Cantonese. Use standard Mandarin phonology and tones for every '
    'Chinese character. Do NOT use Cantonese pronunciation, Cantonese '
    'readings, Cantonese particles, Taiwanese Hokkien, or any other regional '
    'reading. Do not translate, paraphrase, add, omit, or explain any words.'
)
PAUSE_SECONDS = 0.35
STATIC_DIR = Path(settings.BASE_DIR) / 'student' / 'static' / 'student' / 'listening'


def _openai_tts(text, speaker, model, api_key, speed=0.9):
    instructions = (f"You are {speaker.get('style', 'a native Mandarin speaker')}. "
                    'Speak naturally, like a real person in a conversation, with '
                    'lively, expressive intonation — engaged and warm, never flat '
                    'or robotic. Let questions rise and reactions sound genuine, '
                    'and pause briefly at punctuation. ' + MANDARIN_RULE)
    payload = {
        'model': model,
        'voice': speaker.get('voice', 'coral'),
        'input': MANDARIN_SPEECH_CONVERTER.convert(text),
        'instructions': instructions,
        'response_format': 'mp3',
        'speed': speed,
    }
    last_error = None
    for attempt in range(3):
        try:
            r = requests.post(
                'https://api.openai.com/v1/audio/speech',
                headers={'Authorization': f'Bearer {api_key}',
                         'Content-Type': 'application/json'},
                json=payload, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f'OpenAI TTS failed: {last_error}')


def _edge_tts_sync(jobs):
    """jobs: list of (text, voice, out_path). Raises on failure."""
    import edge_tts
    from student.ai_teacher import _edge_tts_setup, _proxy_from_env
    _edge_tts_setup()
    proxy = _proxy_from_env()

    async def run():
        for text, voice, out_path in jobs:
            comm = edge_tts.Communicate(
                text, voice, proxy=proxy, connect_timeout=20, receive_timeout=40)
            await comm.save(str(out_path))

    asyncio.run(run())


def _gtts_line(text, speaker, out_path):
    """One line via Google Translate TTS. The endpoint rate-limits
    bursts, so retry with backoff and rotate the Google TLD (each host
    has its own quota); a short pause separates successful calls."""
    from gtts import gTTS, gTTSError
    tlds = ['com', 'com.hk', 'co.uk', 'com.au', 'ca']
    last_error = None
    for attempt in range(6):
        try:
            gTTS(text, lang='zh-TW', tld=tlds[attempt % len(tlds)]).save(str(out_path))
            break
        except gTTSError as exc:
            last_error = exc
            time.sleep(4 * (attempt + 1))
    else:
        raise RuntimeError(f'gTTS failed after retries: {last_error}')
    time.sleep(1.2)
    pitch = float(speaker.get('gtts_pitch', 1.0) or 1.0)
    if pitch != 1.0:
        shifted = out_path.with_suffix('.shift.mp3')
        subprocess.run(
            ['ffmpeg', '-y', '-i', str(out_path),
             '-af', f'asetrate=24000*{pitch},atempo={1 / pitch:.4f},aresample=24000',
             '-c:a', 'libmp3lame', '-b:a', '128k', str(shifted)],
            capture_output=True, check=True)
        shifted.replace(out_path)


def _has(tool):
    return subprocess.run(['which', tool], capture_output=True).returncode == 0


def _join(line_files, out_path):
    if _has('ffmpeg'):
        with tempfile.TemporaryDirectory() as tmp:
            silence = Path(tmp) / 'silence.mp3'
            subprocess.run(
                ['ffmpeg', '-y', '-f', 'lavfi', '-i',
                 'anullsrc=r=24000:cl=mono', '-t', str(PAUSE_SECONDS),
                 '-c:a', 'libmp3lame', '-b:a', '128k', str(silence)],
                capture_output=True, check=True)
            listing = Path(tmp) / 'list.txt'
            entries = []
            for i, f in enumerate(line_files):
                if i:
                    entries.append(f"file '{silence}'")
                entries.append(f"file '{f}'")
            listing.write_text('\n'.join(entries))
            subprocess.run(
                ['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', str(listing),
                 '-c:a', 'libmp3lame', '-b:a', '128k', str(out_path)],
                capture_output=True, check=True)
    else:
        with open(out_path, 'wb') as out:
            for f in line_files:
                out.write(Path(f).read_bytes())


def _duration(path):
    """Best-effort MP3 duration in seconds; None when no probe works.

    The production server has no ffprobe on the SSH PATH, so fall back
    to parsing ffmpeg's banner and then to mutagen before giving up —
    a missing duration must never crash a successful generation run.
    """
    if _has('ffprobe'):
        r = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    if _has('ffmpeg'):
        import re
        r = subprocess.run(['ffmpeg', '-i', str(path)],
                           capture_output=True, text=True)
        m = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', r.stderr)
        if m:
            hours, minutes, seconds = m.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    try:
        from mutagen.mp3 import MP3
        return float(MP3(path).info.length)
    except Exception:
        return None


class Command(BaseCommand):
    help = 'Generate Listening Practice audio (one MP3 per dialogue).'

    def add_arguments(self, parser):
        parser.add_argument('--only', nargs='*', default=None,
                            help='Only these dialogue slugs.')
        parser.add_argument('--backend', choices=['auto', 'openai', 'edge', 'gtts'],
                            default='auto')
        parser.add_argument('--speed', type=float, default=None,
                            help='OpenAI TTS speech speed override (0.25–4.0). '
                                 'Default: per level (L1 0.85, L2 0.92, L3 1.0).')
        parser.add_argument('--force', action='store_true',
                            help='Regenerate files that already exist.')

    def _backends(self, requested):
        if requested != 'auto':
            return [requested]
        backends = []
        try:
            _api_key()
            backends.append('openai')
        except Exception:
            pass
        return backends + ['edge', 'gtts']

    def _synthesise_dialogue(self, data, backend, tmp_dir, speed=0.9):
        """Write one MP3 per line into tmp_dir; returns the file list."""
        speakers = data['speakers']
        line_files = []
        if backend == 'edge':
            jobs = []
            for i, (speaker_key, text, _pinyin) in enumerate(data['lines']):
                path = Path(tmp_dir) / f'line{i}.mp3'
                jobs.append((text, speakers[speaker_key].get('edge_voice', 'zh-TW-HsiaoChenNeural'), path))
                line_files.append(path)
            _edge_tts_sync(jobs)
            return line_files
        api_key = None
        model = None
        if backend == 'openai':
            import os
            api_key = _api_key()
            model = os.getenv('OPENAI_AI_TTS_MODEL', 'gpt-4o-mini-tts')
        for i, (speaker_key, text, _pinyin) in enumerate(data['lines']):
            speaker = speakers[speaker_key]
            path = Path(tmp_dir) / f'line{i}.mp3'
            if backend == 'openai':
                path.write_bytes(_openai_tts(text, speaker, model, api_key, speed))
            elif backend == 'gtts':
                _gtts_line(text, speaker, path)
            else:  # pragma: no cover
                raise RuntimeError(f'Unknown backend {backend}')
            line_files.append(path)
        return line_files

    def handle(self, *args, **options):
        ensure_listening_dialogues()
        STATIC_DIR.mkdir(parents=True, exist_ok=True)
        only = options['only']
        backends = self._backends(options['backend'])
        self.stdout.write(f'Backends (in order): {", ".join(backends)}')
        failures = []
        for data in listening_data.DIALOGUES:
            slug = data['slug']
            if only and slug not in only:
                continue
            out_path = STATIC_DIR / f'{slug}.mp3'
            if out_path.exists() and not options['force']:
                duration = _duration(out_path)
                self.stdout.write(f'[skip] {slug}: exists ({duration:.1f}s)' if duration else f'[skip] {slug}: exists')
                self._store_duration(slug, duration)
                continue
            speed = options['speed']
            if speed is None:
                speed = LEVEL_SPEEDS.get(data['level'], 1.0)
            last_error = None
            for backend in backends:
                try:
                    with tempfile.TemporaryDirectory() as tmp:
                        line_files = self._synthesise_dialogue(
                            data, backend, tmp, speed)
                        _join(line_files, out_path)
                    break
                except Exception as exc:  # try the next backend
                    last_error = exc
                    self.stdout.write(f'  [{backend}] {slug}: {exc}')
            else:
                failures.append((slug, last_error))
                self.stdout.write(self.style.ERROR(f'[FAIL] {slug}: {last_error}'))
                continue
            duration = _duration(out_path)
            target = listening_data.TARGET_SECONDS.get(data['level'])
            self._store_duration(slug, duration)
            duration_label = f'{duration:.1f}s' if duration else 'duration unknown'
            self.stdout.write(self.style.SUCCESS(
                f'[ok] {slug} (level {data["level"]}, target {target}s): '
                f'{duration_label} via {backend} at speed {speed}'))
        if failures:
            raise SystemExit(f'{len(failures)} dialogue(s) failed to generate.')
        call_command('collectstatic', '--noinput', verbosity=0)
        self.stdout.write(self.style.SUCCESS('Done; collectstatic refreshed.'))

    @staticmethod
    def _store_duration(slug, duration):
        if duration:
            ListeningDialogue.objects.filter(slug=slug).update(duration_seconds=duration)
