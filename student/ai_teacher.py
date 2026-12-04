"""Panda AI Teacher video classes.

Cece's feature (2026-12-04): a panda AI teacher teaches a short
(~1 minute) video class for each level. Students pick a level, a content
type (words / sentences / expressions) and a topic; with no choices the
system generates a default class for the day. Each video introduces a
small set of items from the chosen topic and ends with a quiz segment;
the same quiz is playable on the page under the video.

Classes are generated once per (level, type, topic, date, visibility)
combination and cached on disk + in the AITeacherClass model, so every
student who would see the same items reuses the same MP4.

Video pipeline (mirrors the PandaSpeak history-video pattern): PIL
slides (CJK font — the Noto Sans CJK TC bundled in static/fonts/,
since production EC2 has no system CJK font; never generative image
AI for Chinese text), Mandarin TTS sentence-by-sentence, one segment
per slide, concatenated with ffmpeg (project-local bin/ build or
PATH; libx264 crf 26, AAC, -shortest, +faststart). Narration is
paced to fill 55-65 seconds: the script targets ~190 chars/minute and a
measured atempo correction pass brings the total into range.

TTS backend order: the site's OpenAI TTS is primary whenever
OPENAI_API_KEY is configured (its presence in production is confirmed —
AI Conversation uses it); edge-tts (zh-TW-HsiaoChenNeural) is the
fallback, and the primary when no key is configured. EVERY backend call
runs under hard timeouts: edge-tts gets a per-line asyncio timeout plus
a thread-level overall timeout, because its websocket can stall
indefinitely without raising (observed 2026-12-04: a class stuck on
"preparing" forever). A whole generation also has an overall deadline,
so no failure mode can leave a record in "generating" with a live
thread that never finishes.
"""
import asyncio
import hashlib
import io
import logging
import os
import platform
import random
import shutil
import subprocess
import tempfile
import threading
import time

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

logger = logging.getLogger(__name__)

from teacher.models import Idiom, Sentence, Vocabulary

from .bopomofo import pinyin_to_zhuyin

LEVELS = [
    ('level1', 'Level 1 · Beginner'),
    ('level2', 'Level 2 · Intermediate'),
    ('level3', 'Level 3 · Advanced'),
]
LEVEL_VALUES = [value for value, _label in LEVELS]
# Same cumulative level semantics as the learning-material category
# pages: a Level 2 class may draw on Level 1 + Level 2 + All-Level
# items, and so on.
LEVEL_FILTER = {
    'level1': ['level1', 'all'],
    'level2': ['level1', 'level2', 'all'],
    'level3': ['level1', 'level2', 'level3', 'all'],
}
CONTENT_TYPES = [
    ('words', 'Words'),
    ('sentences', 'Sentences'),
    ('expressions', 'Expressions'),
]
TYPE_VALUES = [value for value, _label in CONTENT_TYPES]
TYPE_MODELS = {'words': Vocabulary, 'sentences': Sentence, 'expressions': Idiom}
PAGE_SIZE = {'words': 4, 'sentences': 3, 'expressions': 4}
TARGET_SECONDS = 60.0
MIN_SECONDS = 55.0
MAX_SECONDS = 65.0
TTS_VOICE = 'zh-TW-HsiaoChenNeural'
# Hard timeouts (seconds). edge-tts can stall forever without raising,
# so its per-line timeout is backed by a thread-level overall timeout.
EDGE_TTS_LINE_TIMEOUT = 30
EDGE_TTS_TOTAL_TIMEOUT = 120
OPENAI_TTS_LINE_TIMEOUT = 45
# One whole generation (slides + TTS + ffmpeg) must finish within this.
GENERATION_DEADLINE_SECONDS = 240
# Automatic generation attempts per record before the failure is
# final (the view layer's claim/retry logic uses the same cap; a
# manual "Try again" resets the counter). When the final attempt
# fails, the full diagnostics are emailed to the support inbox once
# per record — see notify_failure().
MAX_GENERATION_ATTEMPTS = 2
FAILURE_REPORT_RECIPIENT = 'pandaspeaksupport@gmail.com'
FAILURE_REPORT_SUBJECT = '[PandaSpeak] AI Teacher generation failed'

_ORDINALS = ['一', '二', '三', '四', '五', '六']


# ---------------------------------------------------------------------------
# Selection: topics, items, defaults
# ---------------------------------------------------------------------------

def visible_queryset(user, model):
    """Items of ``model`` the student may see (same rule as search)."""
    return model.objects.filter(
        Q(visibility='all') |
        Q(visibility='groups', allowed_groups__students=user)
    ).distinct()


def topic_key(category_id, subcategory):
    return '{}::{}'.format(category_id or 0, subcategory or '')


def parse_topic_key(key):
    if not key or '::' not in key:
        return None, ''
    cid, subcategory = key.split('::', 1)
    try:
        category_id = int(cid) or None
    except ValueError:
        category_id = None
    return category_id, subcategory


def topic_options(user, level, content_type):
    """Topics (category + subcategory sets) with enough visible items."""
    model = TYPE_MODELS[content_type]
    needed = PAGE_SIZE[content_type]
    rows = (
        visible_queryset(user, model)
        .filter(level__in=LEVEL_FILTER[level])
        .values('category_id', 'category__category_name', 'subcategory')
        .annotate(n=Count('id'))
        .order_by('category__category_name', 'subcategory')
    )
    options = []
    for row in rows:
        if row['n'] < needed:
            continue
        category_name = row['category__category_name'] or 'General'
        subcategory = row['subcategory'] or ''
        label = '{} · {}'.format(category_name, subcategory) if subcategory else category_name
        options.append({
            'key': topic_key(row['category_id'], subcategory),
            'category_id': row['category_id'],
            'category_name': category_name,
            'subcategory': subcategory,
            'label': label,
            'count': row['n'],
        })
    return options


def learned_item_ids(user, content_type):
    """Pks of items of this type the student marked learned ("I've got
    this"). Learned items are never taught to that student again."""
    from .models import AITeacherLearnedItem
    return set(AITeacherLearnedItem.objects.filter(
        student=user, item_type=content_type).values_list('item_id', flat=True))


def viewed_item_ids(user, content_type):
    """Pks of items of this type taught in classes the student already
    finished (the completion records' snapshots). Used to prefer fresh
    items so the daily class does not re-serve yesterday's content."""
    from .models import AITeacherCompletion
    ids = set()
    snapshots = AITeacherCompletion.objects.filter(
        student=user, class_record__content_type=content_type,
    ).values_list('class_record__snapshot', flat=True)
    for snapshot in snapshots:
        for item in (snapshot or {}).get('items', []):
            if item.get('id') is not None:
                ids.add(item['id'])
    return ids


def _daily_window(pool, needed, on_date):
    """A stable daily rotation window of ``needed`` items from pool."""
    if len(pool) <= needed:
        return list(pool)
    start = on_date.toordinal() % len(pool)
    window = pool[start:start + needed]
    if len(window) < needed:
        window += pool[:needed - len(window)]
    return window


def select_items(user, level, content_type, category_id, subcategory, on_date):
    """The class's items: a stable daily rotation through the topic.

    Per-student no-repeat rules (Cece, 2026-12-04): items the student
    marked learned are excluded entirely; items already taught in a
    class the student finished are used only when not enough unseen
    items remain. Returns [] when every visible item in the topic is
    learned, so the caller can say so instead of repeating content.
    """
    model = TYPE_MODELS[content_type]
    qs = visible_queryset(user, model).filter(level__in=LEVEL_FILTER[level])
    if category_id:
        qs = qs.filter(category_id=category_id)
    else:
        qs = qs.filter(category_id__isnull=True)
    qs = qs.filter(subcategory=subcategory or '')
    items = list(qs.order_by('id').select_related('category'))
    learned = learned_item_ids(user, content_type)
    fresh = [item for item in items if item.pk not in learned]
    if not fresh:
        return []
    needed = PAGE_SIZE[content_type]
    if len(fresh) <= needed:
        return fresh
    viewed = viewed_item_ids(user, content_type)
    unviewed = [item for item in fresh if item.pk not in viewed]
    if len(unviewed) >= needed:
        return _daily_window(unviewed, needed, on_date)
    if unviewed:
        seen = [item for item in fresh if item.pk in viewed]
        return unviewed + seen[:needed - len(unviewed)]
    return _daily_window(fresh, needed, on_date)


def topics_with_unlearned(user, level, content_type, topics):
    """Filter topic_options entries to topics that still hold at least
    one item this student has not marked learned."""
    learned = learned_item_ids(user, content_type)
    if not learned:
        return topics
    model = TYPE_MODELS[content_type]
    rows = (
        visible_queryset(user, model)
        .filter(level__in=LEVEL_FILTER[level])
        .exclude(pk__in=learned)
        .values('category_id', 'subcategory')
    )
    available = {topic_key(row['category_id'], row['subcategory'] or '')
                 for row in rows}
    return [topic for topic in topics if topic['key'] in available]


def default_selection(user, on_date):
    """The system-generated class: the student's level, a content type
    rotated by day, and a topic rotated by day. Returns a dict with
    level/content_type/topic (a topic_options entry) or None when no
    class can be built at any level."""
    start_level = user.learning_level if getattr(user, 'learning_level', '') in LEVEL_VALUES else 'level1'
    level_order = [start_level] + [lv for lv in LEVEL_VALUES if lv != start_level]
    ordinal = on_date.toordinal()
    type_order = [TYPE_VALUES[(ordinal + i) % len(TYPE_VALUES)] for i in range(len(TYPE_VALUES))]
    for level in level_order:
        for content_type in type_order:
            # Skip topics the student has fully learned: the default
            # class moves on to another topic with new items instead
            # of repeating content.
            topics = topics_with_unlearned(
                user, level, content_type,
                topic_options(user, level, content_type))
            if topics:
                return {
                    'level': level,
                    'content_type': content_type,
                    'topic': topics[ordinal % len(topics)],
                    'is_default': True,
                }
    return None


def visibility_signature(user):
    group_ids = sorted(user.groups_joined.values_list('id', flat=True))
    if not group_ids:
        return 'all'
    return hashlib.sha256(','.join(str(g) for g in group_ids).encode()).hexdigest()[:16]


def make_cache_key(user, on_date, level, content_type, topic, items):
    item_part = ','.join(str(item.pk) for item in items)
    raw = '|'.join([
        on_date.isoformat(), level, content_type,
        str(topic['category_id']), topic['subcategory'],
        visibility_signature(user), item_part,
    ])
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# Snapshot: taught items, narration script, quiz
# ---------------------------------------------------------------------------

def _zhuyin(pinyin):
    if not pinyin:
        return ''
    try:
        return pinyin_to_zhuyin(pinyin)
    except Exception:
        return ''


def _short_english(text, limit=90):
    text = (text or '').strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0]
    return (cut or text[:limit]).rstrip(' ,;') + '…'


def item_snapshot(item, content_type):
    if content_type == 'sentences':
        return {
            'id': item.pk,
            'text': item.text,
            'pinyin': item.pinyin or '',
            'bopomofo': _zhuyin(item.pinyin or ''),
            'english': _short_english(item.translation),
            'meaning': '',
            'example': '',
            'example_pinyin': '',
            'example_translation': '',
        }
    text = item.word if content_type == 'words' else item.idiom
    return {
        'id': item.pk,
        'text': text,
        'pinyin': item.pinyin or '',
        'bopomofo': _zhuyin(item.pinyin or ''),
        # Expressions are taught by their implied meaning, never a
        # word-for-word rendering (Cece's translation rule, 2026-11-19):
        # the meaning field carries the implication; english_translation
        # is the short gloss shown alongside it.
        'english': _short_english(item.english_translation or item.meaning),
        'meaning': _short_english(item.meaning, 140),
        'example': item.example_sentence or '',
        'example_pinyin': item.example_pinyin or '',
        'example_translation': _short_english(item.example_translation),
    }


def _seeded_rng(*parts):
    digest = hashlib.sha256('|'.join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:12], 16))


def _options_with_answer(rng, correct, pool):
    options = []
    for value in pool:
        if value and value != correct and value not in options:
            options.append(value)
    options = options[:3]
    if len(options) < 2:
        return None
    options.append(correct)
    rng.shuffle(options)
    return {'options': options, 'answer': options.index(correct)}


def build_quiz(items, content_type, on_date):
    """3-4 multiple-choice questions drawn only from the taught items."""
    rng = _seeded_rng('quiz', on_date.isoformat(), *[i['id'] for i in items])
    quiz = []
    if not items:
        return quiz
    first = items[0]
    built = _options_with_answer(
        rng, first['english'], [i['english'] for i in items[1:]])
    if built:
        quiz.append(dict(
            question='What does 「{}」 mean?'.format(first['text']), **built))
    if len(items) > 1:
        second = items[1]
        built = _options_with_answer(
            rng, second['text'], [i['text'] for i in items if i is not second])
        if built:
            quiz.append(dict(
                question='Which one means “{}”?'.format(second['english']), **built))
    if len(items) > 2:
        third = items[2]
        built = _options_with_answer(
            rng, third['pinyin'], [i['pinyin'] for i in items if i is not third])
        if built:
            quiz.append(dict(
                question='What is the correct Pinyin for 「{}」?'.format(third['text']), **built))
    if content_type != 'sentences' and len(items) > 3:
        fourth = items[3]
        built = _options_with_answer(
            rng, fourth['bopomofo'], [i['bopomofo'] for i in items if i is not fourth])
        if built:
            quiz.append(dict(
                question='What is the correct BoPoMoFo for 「{}」?'.format(fourth['text']), **built))
    return quiz


def build_narration(items, content_type, topic, quiz):
    """The teacher's spoken script, one line per slide. Paced for
    ~180-200 chars/minute: short lines, the first item also gets its
    example read aloud."""
    type_zh = {'words': '詞語', 'sentences': '句子', 'expressions': '表達'}[content_type]
    spoken_topic = topic['subcategory'] or topic['category_name']
    lines = [
        '大家好！我是熊貓老師。今天我們來學{}的{}，準備好了嗎？'.format(spoken_topic, type_zh),
    ]
    for idx, item in enumerate(items):
        if content_type == 'sentences':
            line = '第{}個句子：{}。意思是：{}。'.format(
                _ORDINALS[idx], item['text'].rstrip('。！？'), item['english'])
        else:
            line = '第{}個：{}，{}。意思是：{}。'.format(
                _ORDINALS[idx], item['text'], item['pinyin'], item['english'])
            if idx == 0 and item['example']:
                line += '例句：{}'.format(item['example'])
                if not item['example'].endswith(('。', '！', '？')):
                    line += '。'
        lines.append(line)
    lines.append('現在來小測驗！想一想，剛才學的內容是什麼意思。看完影片，在下面回答問題，看看你記住了多少！')
    return lines


def build_snapshot(items, content_type, topic, on_date):
    item_dicts = [item_snapshot(item, content_type) for item in items]
    quiz = build_quiz(item_dicts, content_type, on_date)
    narration = build_narration(item_dicts, content_type, topic, quiz)
    return {
        'content_type': content_type,
        'topic_label': topic['label'],
        'category_name': topic['category_name'],
        'subcategory': topic['subcategory'],
        'items': item_dicts,
        'quiz': quiz,
        'narration': narration,
    }


# ---------------------------------------------------------------------------
# Slides (PIL + system CJK font; never generative AI for Chinese text)
# ---------------------------------------------------------------------------

_FONT_DIRS = [
    '/usr/share/fonts',
    '/usr/local/share/fonts',
    os.path.expanduser('~/.fonts'),
    os.path.expanduser('~/.local/share/fonts'),
]

# Well-known CJK font file names, most preferred first. The
# Traditional Chinese subset (NotoSansCJKtc) leads: it is the font
# bundled with the repo under static/fonts/ (production EC2 has no
# system CJK font — confirmed by the 2026-12-04 preflight report),
# and its glyphs are the Traditional variants the site teaches.
_FONT_PREFERRED = {
    False: ['NotoSansCJKtc-Regular.otf',
            'NotoSansCJK-Regular.ttc', 'NotoSansCJK-Regular.otf',
            'NotoSerifCJK-Regular.ttc', 'NotoSerifCJK-Regular.otf'],
    True: ['NotoSansCJKtc-Bold.otf',
           'NotoSansCJK-Bold.ttc', 'NotoSansCJK-Bold.otf',
           'NotoSerifCJK-Bold.ttc', 'NotoSerifCJK-Bold.otf'],
}
# Name fragments of other CJK-capable fonts (WenQuanYi, AR PL, Droid,
# Source Han, per-language Noto) accepted when no NotoSansCJK exists.
_FONT_GENERIC_PATTERNS = [
    '*CJK*', '*cjk*', '*WenQuanYi*', '*wqy*', '*uming*', '*ukai*',
    '*DroidSansFallback*', '*SourceHan*', '*NotoSansSC*', '*NotoSansTC*',
    '*NotoSansHK*', '*NotoSansJP*', '*NotoSansKR*',
]


def _font_search_roots():
    """Directories searched for a CJK font: the system font trees plus
    the repo's static dirs — the bundled Noto Sans CJK TC under
    static/fonts/ is found through these roots on servers with no
    system CJK font."""
    roots = list(_FONT_DIRS)
    roots.append(os.path.join(settings.BASE_DIR, 'static'))
    for entry in getattr(settings, 'STATICFILES_DIRS', []) or []:
        roots.append(entry[1] if isinstance(entry, (tuple, list)) else entry)
    return [str(root) for root in roots]


def _find_font_path(bold=False):
    """Path of a usable CJK font, or None. Searches the preferred Noto
    file names first, then any CJK-capable font under the search
    roots; as a last resort the other weight stands in (a regular font
    is better than no bold)."""
    import glob
    roots = _font_search_roots()
    preferred = _FONT_PREFERRED[bold]
    for root in roots:
        for name in preferred:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                return path
    for root in roots:
        if not os.path.isdir(root):
            continue
        for name in preferred:
            matches = sorted(glob.glob(os.path.join(root, '**', name), recursive=True))
            if matches:
                return matches[0]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for pattern in _FONT_GENERIC_PATTERNS:
            for path in sorted(glob.glob(os.path.join(root, '**', pattern), recursive=True)):
                if os.path.isfile(path) and ('Bold' in os.path.basename(path)) == bold:
                    return path
    if bold:
        return _find_font_path(False)
    return None


def _find_font(bold=False):
    path = _find_font_path(bold)
    if path is None:
        raise RuntimeError(
            'No CJK font available for slide rendering (searched: {})'.format(
                ', '.join(_font_search_roots())))
    return path


def _font(size, bold=False):
    from PIL import ImageFont
    return ImageFont.truetype(_find_font(bold), size)


def _wrap(draw, text, font, max_width):
    lines, current = [], ''
    for ch in text:
        trial = current + ch
        if current and draw.textlength(trial, font=font) > max_width:
            lines.append(current)
            current = ch
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _centered(draw, cx, y, text, font, fill):
    # Advance by the measured ink height: CJK TTC fonts carry large
    # internal leading, so font.size alone overlaps the next line.
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    draw.text((cx - width / 2 - bbox[0], y - bbox[1]), text, font=font, fill=fill)
    return y + height + 12


def _panda_image():
    """The site's panda artwork, if present."""
    try:
        from django.contrib.staticfiles import finders
        path = finders.find('assets/img/pandaspeak.png')
    except Exception:
        path = None
    if not path:
        candidate = os.path.join(settings.BASE_DIR, 'static', 'assets', 'img', 'pandaspeak.png')
        path = candidate if os.path.exists(candidate) else None
    if not path:
        return None
    try:
        from PIL import Image
        return Image.open(path).convert('RGBA')
    except Exception:
        return None


SLIDE_W, SLIDE_H = 1280, 720
BG = (255, 249, 238)
TEAL = (13, 110, 100)
DARK = (31, 41, 55)
GRAY = (100, 116, 139)
LIGHT_TEAL = (224, 242, 238)


def _base_slide(title):
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (SLIDE_W, SLIDE_H), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, SLIDE_W, 92], fill=TEAL)
    size = 42
    font = _font(size, bold=True)
    while size > 26 and draw.textlength(title, font=font) > SLIDE_W - 80:
        size -= 2
        font = _font(size, bold=True)
    draw.text((40, 24), title, font=font, fill=(255, 255, 255))
    draw.text((40, SLIDE_H - 44), 'PandaSpeak · pandaspeak.org', font=_font(24), fill=GRAY)
    return img, draw


def render_slides(snapshot, level_label, type_label):
    """One PNG (as bytes) per narration line: intro, items, quiz."""
    from PIL import Image
    slides = []
    items = snapshot['items']
    quiz = snapshot['quiz']

    # Intro
    img, draw = _base_slide('Panda Teacher 熊貓老師')
    panda = _panda_image()
    if panda is not None:
        panda = panda.copy()
        panda.thumbnail((300, 300))
        img.paste(panda, (SLIDE_W - panda.width - 60, 150), panda)
    y = _centered(draw, 470, 170, '今天的課程', _font(64, bold=True), DARK)
    y = _centered(draw, 470, y + 16, snapshot['topic_label'], _font(46, bold=True), TEAL)
    _centered(draw, 470, y + 20, '{} · {}'.format(level_label, type_label), _font(36), GRAY)
    slides.append(_to_bytes(img))

    # One slide per item
    total = len(items)
    kind_word = {'words': 'Word', 'sentences': 'Sentence',
                 'expressions': 'Expression'}.get(snapshot.get('content_type'), 'Word')
    for idx, item in enumerate(items):
        title = '{} {} / {}'.format(kind_word, idx + 1, total)
        img, draw = _base_slide('{} · {}'.format(title, snapshot['topic_label']))
        if snapshot_is_sentence(snapshot):
            y = 140
            font = _font(60, bold=True)
            for line in _wrap(draw, item['text'], font, SLIDE_W - 160)[:3]:
                y = _centered(draw, SLIDE_W // 2, y, line, font, DARK)
            y += 6
            y = _centered(draw, SLIDE_W // 2, y, item['pinyin'], _font(36), TEAL)
            if item['bopomofo']:
                y = _centered(draw, SLIDE_W // 2, y, item['bopomofo'], _font(32), TEAL)
            _centered(draw, SLIDE_W // 2, y + 10, item['english'], _font(36, bold=True), DARK)
        else:
            chars = item['text']
            size = 128 if len(chars) <= 4 else (96 if len(chars) <= 6 else 72)
            y = _centered(draw, SLIDE_W // 2, 128, chars, _font(size, bold=True), DARK)
            if item['bopomofo']:
                y = _centered(draw, SLIDE_W // 2, y, item['bopomofo'], _font(48), TEAL)
            y = _centered(draw, SLIDE_W // 2, y, item['pinyin'], _font(48), TEAL)
            y = _centered(draw, SLIDE_W // 2, y + 4, item['english'], _font(38, bold=True), DARK)
            if item['meaning'] and item['meaning'] != item['english']:
                for line in _wrap(draw, item['meaning'], _font(28), SLIDE_W - 240)[:2]:
                    y = _centered(draw, SLIDE_W // 2, y, line, _font(28), GRAY)
            if item['example']:
                box_y = min(max(y + 14, 500), SLIDE_H - 200)
                draw.rounded_rectangle([70, box_y, SLIDE_W - 70, box_y + 150], radius=18, fill=LIGHT_TEAL)
                ey = _centered(draw, SLIDE_W // 2, box_y + 16, item['example'], _font(34, bold=True), DARK)
                if item['example_pinyin']:
                    ey = _centered(draw, SLIDE_W // 2, ey, item['example_pinyin'], _font(27), TEAL)
                if item['example_translation']:
                    _centered(draw, SLIDE_W // 2, ey, item['example_translation'], _font(27), GRAY)
        slides.append(_to_bytes(img))

    # Quiz slide (questions only — no answers in the video)
    img, draw = _base_slide('Quiz Time 小測驗')
    y = 130
    for idx, question in enumerate(quiz):
        text = '{}. {}'.format(idx + 1, question['question'])
        for line in _wrap(draw, text, _font(36, bold=True), SLIDE_W - 160)[:2]:
            draw.text((80, y), line, font=_font(36, bold=True), fill=DARK)
            y += 52
        y += 18
    draw.text((80, SLIDE_H - 110), 'Answer the quiz under the video!', font=_font(30), fill=TEAL)
    slides.append(_to_bytes(img))
    return slides


def snapshot_is_sentence(snapshot):
    return bool(snapshot['items']) and 'sentences' == snapshot.get('content_type', '')


def _to_bytes(img):
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


# ---------------------------------------------------------------------------
# TTS
# ---------------------------------------------------------------------------

def _edge_tts_setup():
    """Sandbox/proxy friendliness: honour a CA bundle / proxy from the
    environment when present (no-ops on a direct connection like EC2)."""
    ca = os.environ.get('SSL_CERT_FILE')
    if ca and os.path.exists(ca):
        try:
            import ssl
            import edge_tts.communicate
            import edge_tts.network
            ctx = ssl.create_default_context(cafile=ca)
            edge_tts.network.SSL_CTX = ctx
            edge_tts.communicate.SSL_CTX = ctx
        except Exception:
            pass


def _proxy_from_env():
    for name in ('https_proxy', 'HTTPS_PROXY', 'http_proxy', 'HTTP_PROXY'):
        value = os.environ.get(name)
        if value:
            return value
    return None


async def _edge_synthesize(lines, out_paths):
    import edge_tts
    _edge_tts_setup()
    proxy = _proxy_from_env()
    for text, path in zip(lines, out_paths):
        comm = edge_tts.Communicate(
            text, TTS_VOICE, proxy=proxy, connect_timeout=15, receive_timeout=30)
        # Per-line hard timeout: a stalled stream raises here instead of
        # blocking the generation thread forever.
        await asyncio.wait_for(comm.save(path), timeout=EDGE_TTS_LINE_TIMEOUT)


def _run_with_timeout(func, timeout, label):
    """Run ``func`` in a daemon thread and wait at most ``timeout``
    seconds. Backstop for calls (like the edge-tts websocket) that can
    stall indefinitely without raising and ignore cancellation: the
    caller moves on, the stuck daemon thread is abandoned (it dies with
    the worker and can never write to the class record — results are
    fenced by attempt number in run_generation)."""
    box = {}

    def target():
        try:
            box['result'] = func()
        except BaseException as exc:  # ferried back to the caller
            box['error'] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError('{} did not finish within {}s'.format(label, timeout))
    if 'error' in box:
        raise box['error']
    return box.get('result')


def _edge_synthesize_sync(lines, out_paths, deadline=None):
    _run_with_timeout(
        lambda: asyncio.run(_edge_synthesize(lines, out_paths)),
        EDGE_TTS_TOTAL_TIMEOUT, 'edge-tts')


def _check_deadline(deadline):
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError('TTS exceeded the overall generation deadline')


def _openai_synthesize(lines, out_paths, deadline=None):
    import requests
    key = os.environ.get('OPENAI_API_KEY', '')
    if not key:
        raise RuntimeError('OPENAI_API_KEY is not configured')
    model = os.environ.get('OPENAI_AI_TTS_MODEL', 'gpt-4o-mini-tts')
    instructions = (
        'Read the supplied Chinese text verbatim in Standard Mandarin '
        'Chinese (Putonghua / 標準國語) pronunciation, in a warm, friendly '
        'teaching voice. The language is Mandarin Chinese, not Cantonese. '
        'Do not translate, paraphrase, add, omit, or explain any words.'
    )
    for text, path in zip(lines, out_paths):
        _check_deadline(deadline)
        resp = requests.post(
            'https://api.openai.com/v1/audio/speech',
            headers={'Authorization': 'Bearer {}'.format(key),
                     'Content-Type': 'application/json'},
            json={'model': model, 'voice': 'coral', 'input': text,
                  'instructions': instructions, 'response_format': 'mp3'},
            timeout=OPENAI_TTS_LINE_TIMEOUT)
        if resp.status_code != 200:
            # Carry the API's real error (auth, quota, unknown model…)
            # into the record instead of a bare status line.
            detail = resp.content.decode('utf-8', 'replace').strip()[:300]
            raise RuntimeError('OpenAI TTS HTTP {}: {}'.format(
                resp.status_code, detail or resp.reason))
        with open(path, 'wb') as fh:
            fh.write(resp.content)


def synthesize_lines(lines, workdir, deadline=None):
    """Narrate each line to line-XX.mp3; returns the file paths.

    Backends, in order: OpenAI TTS first when OPENAI_API_KEY is
    configured (confirmed present in production), edge-tts otherwise;
    whichever is not primary is the fallback. Every backend runs under
    hard timeouts, and a backend that fails or produces no audio falls
    through to the next one — a hang can no longer block generation.
    """
    paths = [os.path.join(workdir, 'line-{:02d}.mp3'.format(i)) for i in range(len(lines))]
    if os.environ.get('OPENAI_API_KEY'):
        backends = [('openai', _openai_synthesize), ('edge-tts', _edge_synthesize_sync)]
    else:
        backends = [('edge-tts', _edge_synthesize_sync), ('openai', _openai_synthesize)]
    errors = []
    for name, backend in backends:
        try:
            backend(lines, paths, deadline)
            if all(os.path.exists(p) and os.path.getsize(p) > 0 for p in paths):
                return paths
            raise RuntimeError('{} produced no audio'.format(name))
        except Exception as exc:
            logger.warning('AI Teacher TTS backend %s failed: %s', name, exc)
            errors.append('{}: {}'.format(name, exc))
    raise RuntimeError('All TTS backends failed ({})'.format('; '.join(errors)))


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

def _project_bin_dir():
    """Project-local bin dir (BASE_DIR/bin). The deploy installs a
    static ffmpeg/ffprobe build there when the server has none —
    production EC2 ships neither binary on PATH (confirmed by the
    2026-12-04 preflight report)."""
    return os.path.join(str(settings.BASE_DIR), 'bin')


def _find_binary(name):
    """Resolve an external binary (ffmpeg/ffprobe): the project-local
    bin dir first, then PATH. Returns the full path or None."""
    local = os.path.join(_project_bin_dir(), name)
    if os.path.isfile(local) and os.access(local, os.X_OK):
        return local
    return shutil.which(name)


def _run(cmd, timeout=180):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError('command failed: {}\n{}'.format(' '.join(cmd[:3]), proc.stderr[-800:]))
    return proc


def _duration(path):
    proc = _run([_find_binary('ffprobe'), '-v', 'error', '-show_entries',
                 'format=duration', '-of', 'csv=p=0', path])
    return float(proc.stdout.strip())


def generate_video(snapshot, level_label, type_label, out_path, deadline=None):
    """Render slides + narration into the final MP4. Returns duration.

    ``deadline`` (a time.monotonic() value) is checked between steps so
    a slow step can never stretch the whole generation without bound.
    """
    ffmpeg = _find_binary('ffmpeg')
    if ffmpeg is None or _find_binary('ffprobe') is None:
        raise RuntimeError('ffmpeg/ffprobe not available on the server')
    _check_deadline(deadline)
    snapshot = dict(snapshot)
    snapshot['content_type'] = snapshot.get('content_type', '')
    lines = snapshot['narration']
    slides = render_slides(snapshot, level_label, type_label)
    if len(slides) != len(lines):
        raise RuntimeError('slide/narration mismatch')

    workdir = tempfile.mkdtemp(prefix='ai-teacher-')
    try:
        slide_paths = []
        for idx, png in enumerate(slides):
            path = os.path.join(workdir, 'slide-{:02d}.png'.format(idx))
            with open(path, 'wb') as fh:
                fh.write(png)
            slide_paths.append(path)

        audio_paths = synthesize_lines(lines, workdir, deadline=deadline)
        _check_deadline(deadline)
        durations = [_duration(p) for p in audio_paths]
        pad = 0.35
        total = sum(durations) + pad * len(durations)
        # Measured pacing correction: speed the narration up or slow it
        # down (pitch-preserving) so the class lands on ~60 seconds.
        factor = 1.0
        if total > 63.0 or total < 57.0:
            factor = max(0.72, min(1.35, total / TARGET_SECONDS))

        segment_paths = []
        for idx, (slide, audio, dur) in enumerate(zip(slide_paths, audio_paths, durations)):
            _check_deadline(deadline)
            seg = os.path.join(workdir, 'seg-{:02d}.mp4'.format(idx))
            seg_dur = dur / factor + pad
            audio_filter = 'atempo={:.3f},apad=whole_dur={:.3f}'.format(factor, seg_dur)
            _run([
                ffmpeg, '-y', '-loop', '1', '-i', slide, '-i', audio,
                '-filter:a', audio_filter, '-t', '{:.3f}'.format(seg_dur),
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-r', '30',
                '-c:a', 'aac', '-ar', '44100', '-ac', '2', '-shortest', seg,
            ])
            segment_paths.append(seg)

        list_path = os.path.join(workdir, 'segments.txt')
        with open(list_path, 'w') as fh:
            for seg in segment_paths:
                fh.write("file '{}'\n".format(seg))
        _run([
            ffmpeg, '-y', '-f', 'concat', '-safe', '0', '-i', list_path,
            '-c:v', 'libx264', '-crf', '26', '-c:a', 'aac',
            '-shortest', '-movflags', '+faststart', out_path,
        ])
        final = _duration(out_path)
        if final < MIN_SECONDS:
            # Re-encode once more, holding the quiz slide (clone the
            # last frame + pad the audio) until the class reaches a
            # full minute-ish length.
            padded_path = out_path + '.padded.mp4'
            _run([
                ffmpeg, '-y', '-f', 'concat', '-safe', '0', '-i', list_path,
                '-vf', 'tpad=stop_mode=clone:stop_duration=15',
                '-af', 'apad', '-t', '{:.2f}'.format(MIN_SECONDS + 2),
                '-c:v', 'libx264', '-crf', '26', '-c:a', 'aac',
                '-movflags', '+faststart', padded_path,
            ])
            os.replace(padded_path, out_path)
            final = _duration(out_path)
        if final < MIN_SECONDS:
            raise RuntimeError('generated video too short: {:.1f}s'.format(final))
        if final > MAX_SECONDS + 5:
            raise RuntimeError('generated video too long: {:.1f}s'.format(final))
        return final
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Environment preflight (recorded with every generation so a failure
# names the broken piece instead of a generic "could not prepare")
# ---------------------------------------------------------------------------

def preflight_report():
    """One check per line: ffmpeg, ffprobe, CJK font, media dir, TTS
    backends. Never raises — a failed check is recorded as text."""
    lines = ['arch: {}'.format(platform.machine())]

    ffmpeg = _find_binary('ffmpeg')
    if ffmpeg:
        try:
            proc = subprocess.run([ffmpeg, '-version'], capture_output=True,
                                  text=True, timeout=10)
            first = (proc.stdout or '').splitlines()
            version = first[0].strip() if first else 'no version output'
            lines.append('ffmpeg: {} ({})'.format(ffmpeg, version))
        except Exception as exc:
            lines.append('ffmpeg: {} found but -version failed: {}: {}'.format(
                ffmpeg, type(exc).__name__, exc))
    else:
        lines.append('ffmpeg: NOT FOUND (searched: project bin {}, PATH)'.format(
            _project_bin_dir()))

    ffprobe = _find_binary('ffprobe')
    lines.append('ffprobe: {}'.format(
        ffprobe or 'NOT FOUND (searched: project bin {}, PATH)'.format(
            _project_bin_dir())))

    regular = _find_font_path(False)
    bold = _find_font_path(True)
    if regular:
        lines.append('font: regular={} bold={}'.format(regular, bold or regular))
    else:
        lines.append('font: NONE FOUND (searched: {})'.format(
            ', '.join(_font_search_roots())))

    try:
        directory = cache_dir()
        fd, probe = tempfile.mkstemp(dir=directory, prefix='.preflight-')
        os.close(fd)
        os.remove(probe)
        lines.append('media dir: {} exists and is writable'.format(directory))
    except Exception as exc:
        lines.append('media dir: FAILED: {}: {}'.format(type(exc).__name__, exc))

    key_state = 'set' if os.environ.get('OPENAI_API_KEY') else 'NOT set'
    try:
        import edge_tts  # noqa: F401
        edge_state = 'importable'
    except Exception as exc:
        edge_state = 'NOT importable: {}: {}'.format(type(exc).__name__, exc)
    lines.append('tts: OPENAI_API_KEY={}; edge-tts={}'.format(key_state, edge_state))
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Background generation entry point
# ---------------------------------------------------------------------------

def cache_dir():
    path = os.path.join(settings.MEDIA_ROOT, 'ai_teacher')
    os.makedirs(path, exist_ok=True)
    return path


def _failure_report_body(record):
    """The complete, self-contained diagnostics email body for a
    permanently failed class: everything needed to fix the root cause
    without shelling into the server."""
    snapshot = record.snapshot or {}
    items = snapshot.get('items') or []
    level_label = dict(LEVELS).get(record.level, record.level)
    type_label = dict(CONTENT_TYPES).get(record.content_type,
                                         record.content_type)
    lines = [
        'Panda AI Teacher video generation failed permanently '
        '(automatic attempts exhausted).',
        '',
        'Class record: #{}'.format(record.pk),
        'Cache key: {}'.format(record.cache_key),
        'Date: {}'.format(record.class_date),
        'Level: {} ({})'.format(level_label, record.level),
        'Content type: {} ({})'.format(type_label, record.content_type),
        'Topic: {}'.format(record.topic_label),
        'Category: {} / Subcategory: {}'.format(
            record.category_name, record.subcategory),
        'Items in class: {}'.format(len(items)),
        'Attempts: {}'.format(record.attempts),
        'Created: {}'.format(record.created_at),
        'Last updated: {}'.format(record.updated_at),
        '',
        'Recorded error (full):',
        record.error_message or '(none recorded)',
        '',
        'Environment preflight (full):',
        record.preflight_info or '(none recorded)',
    ]
    return '\n'.join(lines)


def notify_failure(record_id):
    """Email the failure diagnostics for a permanently failed class to
    the support inbox — exactly once per record.

    The send is claimed by atomically flipping
    ``failure_report_sent_at`` from NULL, so concurrent generation
    threads, page loads, status polls and manual retries can never
    send it twice. If the email itself fails, the claim is released
    (so a later final failure can retry) and the email failure is
    recorded on the row's diagnostics. Never raises: a broken mail
    step must not break the error-state flow.
    """
    from django.core.mail import send_mail

    from .models import AITeacherClass
    try:
        claimed = (
            AITeacherClass.objects
            .filter(pk=record_id, status='error',
                    failure_report_sent_at__isnull=True)
            .update(failure_report_sent_at=timezone.now())
        )
        if not claimed:
            return False
        record = AITeacherClass.objects.get(pk=record_id)
        try:
            send_mail(
                FAILURE_REPORT_SUBJECT,
                _failure_report_body(record),
                settings.DEFAULT_FROM_EMAIL,
                [FAILURE_REPORT_RECIPIENT],
                fail_silently=False,
            )
        except Exception as exc:
            logger.exception(
                'AI Teacher failure-report email failed for record %s',
                record_id)
            note = 'failure-report email: FAILED: {}: {}'.format(
                type(exc).__name__, exc)
            preflight = record.preflight_info or ''
            if 'failure-report email: FAILED' not in preflight:
                preflight = (preflight + '\n' + note) if preflight else note
            try:
                AITeacherClass.objects.filter(pk=record_id).update(
                    failure_report_sent_at=None, preflight_info=preflight)
            except Exception:
                logger.exception(
                    'AI Teacher could not record the email failure for '
                    'record %s', record_id)
            return False
        logger.info(
            'AI Teacher failure report emailed for record %s', record_id)
        return True
    except Exception:
        logger.exception(
            'AI Teacher failure report failed for record %s', record_id)
        return False


def notify_failure_async(record_id):
    """Fire notify_failure() on a daemon thread (used from request
    handlers, where an SMTP round-trip must not block the page). Uses
    this module's own threading so view-layer thread patching in tests
    is unaffected."""
    threading.Thread(
        target=notify_failure, args=(record_id,), daemon=True,
    ).start()


def _write_result(record_id, attempt, **fields):
    """Write a generation outcome ONLY if this attempt still owns the
    record (status still 'generating' with the same attempt number).
    A stale thread finishing late — e.g. an abandoned TTS call finally
    returning after a retry took over — must never clobber the newer
    attempt's state. Returns True when the write landed."""
    from .models import AITeacherClass
    fields['updated_at'] = timezone.now()
    updated = (
        AITeacherClass.objects
        .filter(pk=record_id, status='generating', attempts=attempt)
        .update(**fields)
    )
    return bool(updated)


def run_generation(record_id, attempt=None):
    """Generate the video for an AITeacherClass row (background thread).

    Guarantees: every exception in the generation path is recorded on
    the row (status='error' + error text), and the result is written
    only while this attempt still owns the record — so no path can
    leave a record sitting in 'generating' without a live, bounded
    thread behind it (the view layer additionally reclaims records
    whose thread died with the worker).
    """
    from .models import AITeacherClass
    try:
        record = AITeacherClass.objects.get(pk=record_id)
    except AITeacherClass.DoesNotExist:
        logger.warning('AI Teacher generation for missing record %s', record_id)
        return
    except Exception:
        logger.exception('AI Teacher generation could not load record %s', record_id)
        return
    if attempt is None:
        attempt = record.attempts
    # Environment preflight: recorded on the row before any real work,
    # so when generation fails the staff-visible error names the
    # broken piece (missing ffmpeg, no CJK font, unwritable media
    # dir, unconfigured TTS) instead of a generic message.
    try:
        report = preflight_report()
    except Exception as exc:  # preflight itself must never break generation
        report = 'preflight failed: {}: {}'.format(type(exc).__name__, exc)
    try:
        AITeacherClass.objects.filter(
            pk=record_id, status='generating', attempts=attempt,
        ).update(preflight_info=report)
    except Exception:
        logger.exception(
            'AI Teacher could not record preflight for record %s', record_id)
    deadline = time.monotonic() + GENERATION_DEADLINE_SECONDS
    try:
        snapshot = dict(record.snapshot)
        snapshot['content_type'] = record.content_type
        level_label = dict(LEVELS).get(record.level, record.level)
        type_label = dict(CONTENT_TYPES).get(record.content_type, record.content_type)
        out_path = os.path.join(cache_dir(), '{}.mp4'.format(record.cache_key))
        duration = generate_video(snapshot, level_label, type_label, out_path,
                                  deadline=deadline)
        written = _write_result(
            record_id, attempt,
            status='ready',
            video_path='ai_teacher/{}.mp4'.format(record.cache_key),
            duration_seconds=duration,
            error_message='')
        if not written:
            logger.info(
                'AI Teacher record %s attempt %s finished late; result discarded',
                record_id, attempt)
    except Exception as exc:  # surfaced to the student as a friendly state
        logger.warning('AI Teacher generation failed for record %s: %s', record_id, exc)
        one_line = ' | '.join(report.splitlines())
        message = '{} || Preflight: {}'.format(str(exc)[:400], one_line[:700])
        written = False
        try:
            written = _write_result(record_id, attempt, status='error',
                                    error_message=message[:1200])
        except Exception:
            logger.exception(
                'AI Teacher could not record the failure for record %s', record_id)
        if written and attempt >= MAX_GENERATION_ATTEMPTS:
            # Final failure: route the full diagnostics to the support
            # inbox (once per record). Already inside the generation
            # thread, so this runs synchronously; notify_failure never
            # raises and must not disturb the recorded error state.
            try:
                notify_failure(record_id)
            except Exception:
                logger.exception(
                    'AI Teacher failure report failed for record %s',
                    record_id)
