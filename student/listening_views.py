"""Listening Practice 聽力練習: dashboard card -> dialogue list -> listen & quiz.

Content is stored in the ListeningDialogue / ListeningQuestion models
and seeded from student/listening_data.py (see
`ensure_listening_dialogues`). Access is the base subscription, like
the other learning materials (the views are wrapped in
subscription_required in student/urls.py).

Flow: the practice page plays the dialogue audio and shows the quiz
WITHOUT the transcript. Only after the student submits answers (which
records a ListeningAttempt and shows the score) is the full transcript
revealed, with BoPoMoFo + Pinyin for every line.
"""
from django.db import transaction
from django.shortcuts import get_object_or_404, render

from . import listening_data
from .bopomofo import pinyin_to_zhuyin
from .models import ListeningAttempt, ListeningDialogue, ListeningQuestion

LEVEL_LABELS = {1: 'Level 1', 2: 'Level 2', 3: 'Level 3'}
TARGET_SECONDS = listening_data.TARGET_SECONDS

_CATEGORIES = {c['slug']: c for c in listening_data.CATEGORIES}


def ensure_listening_dialogues():
    """Sync the seed dialogues/questions from listening_data into the DB.

    Idempotent (update_or_create by slug / by dialogue+order), so it is
    safe to call on every list-page view; it only writes when something
    is missing or changed. Mirrors the lazy ensure pattern used by the
    sentence patterns.
    """
    if not listening_data.DIALOGUES:
        return
    existing = {d.slug: d for d in ListeningDialogue.objects.all()}
    seed_slugs = {d['slug'] for d in listening_data.DIALOGUES}

    def _in_sync(data):
        row = existing.get(data['slug'])
        if row is None:
            return False
        expected_script = [
            {'speaker': speaker, 'text': text, 'pinyin': pinyin}
            for speaker, text, pinyin in data['lines']
        ]
        seed_duration = data.get('duration_seconds')
        if seed_duration is None or row.duration_seconds is None:
            duration_ok = seed_duration is None and row.duration_seconds is None
        else:
            duration_ok = abs(float(row.duration_seconds) - float(seed_duration)) < 0.05
        return (
            row.title_en == data['title_en']
            and row.category == data['category']
            and row.level == data['level']
            and (row.script or []) == expected_script
            and row.questions.count() == len(data['questions'])
            and duration_ok
        )

    if seed_slugs <= set(existing) and all(
            _in_sync(d) for d in listening_data.DIALOGUES):
        return
    with transaction.atomic():
        for index, data in enumerate(listening_data.DIALOGUES):
            dialogue, _ = ListeningDialogue.objects.update_or_create(
                slug=data['slug'],
                defaults={
                    'title_en': data['title_en'],
                    'title_zh': data.get('title_zh', ''),
                    'category': data['category'],
                    'level': data['level'],
                    'setting': data.get('setting', ''),
                    'speakers': data.get('speakers', {}),
                    'script': [
                        {'speaker': speaker, 'text': text, 'pinyin': pinyin}
                        for speaker, text, pinyin in data['lines']
                    ],
                    'is_active': True,
                    'sort_order': index,
                    'duration_seconds': data.get('duration_seconds'),
                })
            for q_order, question in enumerate(data['questions']):
                ListeningQuestion.objects.update_or_create(
                    dialogue=dialogue, order=q_order,
                    defaults={
                        'question_text': question['q'],
                        'options': question['options'],
                        'correct_index': question['answer'],
                        'explanation': question.get('explanation', ''),
                    })


def _best_scores(user):
    """{dialogue_id: (correct, total)} of the student's best attempt."""
    best = {}
    attempts = (ListeningAttempt.objects.filter(student=user)
                .order_by('dialogue_id', '-correct_count', '-created_at'))
    for attempt in attempts:
        if attempt.dialogue_id not in best:
            best[attempt.dialogue_id] = (attempt.correct_count, attempt.total_questions)
    return best


def listening_home(request):
    ensure_listening_dialogues()
    level_filter = request.GET.get('level', '')
    if level_filter not in ('1', '2', '3'):
        level_filter = ''
    dialogues = ListeningDialogue.objects.filter(is_active=True).prefetch_related('questions')
    if level_filter:
        dialogues = dialogues.filter(level=int(level_filter))
    best = _best_scores(request.user)
    groups = []
    for category in listening_data.CATEGORIES:
        items = []
        for dialogue in dialogues:
            if dialogue.category != category['slug']:
                continue
            score = best.get(dialogue.id)
            items.append({
                'dialogue': dialogue,
                'best_correct': score[0] if score else None,
                'best_total': score[1] if score else None,
                'completed': bool(score and score[1] and score[0] == score[1]),
            })
        if items:
            groups.append({**category, 'items': items})
    return render(request, 'student/listening_home.html', {
        'listening_groups': groups,
        'level_filter': level_filter,
        'level_labels': LEVEL_LABELS,
        'total_dialogues': sum(len(g['items']) for g in groups),
    })


def _transcript_lines(dialogue):
    speakers = dialogue.speakers or {}
    lines = []
    for line in dialogue.script or []:
        speaker = speakers.get(line.get('speaker'), {})
        pinyin = line.get('pinyin', '')
        lines.append({
            'label': speaker.get('label', ''),
            'text': line.get('text', ''),
            'pinyin': pinyin,
            'zhuyin': pinyin_to_zhuyin(pinyin),
        })
    return lines


def listening_dialogue(request, pk):
    ensure_listening_dialogues()
    dialogue = get_object_or_404(ListeningDialogue, pk=pk, is_active=True)
    questions = list(dialogue.questions.all())
    category = _CATEGORIES.get(dialogue.category, {})
    context = {
        'dialogue': dialogue,
        'questions': questions,
        'category': category,
        'level_label': LEVEL_LABELS.get(dialogue.level, ''),
        'attempted': False,
        'results': None,
        'transcript': None,
    }
    if request.method == 'POST':
        answers = {}
        correct = 0
        results = []
        for question in questions:
            raw = request.POST.get(f'q{question.id}')
            try:
                chosen = int(raw) if raw is not None else None
            except (TypeError, ValueError):
                chosen = None
            answers[str(question.id)] = chosen
            is_correct = chosen is not None and chosen == question.correct_index
            if is_correct:
                correct += 1
            results.append({
                'question': question,
                'chosen': chosen,
                'is_correct': is_correct,
            })
        attempt = ListeningAttempt.objects.create(
            student=request.user, dialogue=dialogue,
            correct_count=correct, total_questions=len(questions),
            answers=answers)
        context.update({
            'attempted': True,
            'results': results,
            'attempt': attempt,
            'transcript': _transcript_lines(dialogue),
        })
    return render(request, 'student/listening_practice.html', context)
