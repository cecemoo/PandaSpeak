import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from .models import FamousSpotQuizCompletion
from .places_data import PHOTO_CREDITS, SPOTS

SPOT_SLUGS = {spot['slug'] for spot in SPOTS}


@login_required
def famous_places(request):
    """Famous Spots & Food Map — open to every learning level."""
    return render(request, 'student/famous_places.html', {
        'spots': SPOTS,
        'photo_credits': PHOTO_CREDITS,
    })


@login_required
@require_POST
def famous_places_complete(request):
    """Record that this student finished one stop's quiz.

    The stop quizzes are answered in the browser; the page posts the
    stop's slug here once every question has been answered. Idempotent:
    one completion row per student and stop. Feeds the Weekly
    Adventure "Explore a Famous Spot" mission.
    """
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Bad request.'}, status=400)
    slug = data.get('slug', '')
    if slug not in SPOT_SLUGS:
        return JsonResponse({'error': 'Unknown spot.'}, status=404)
    _completion, created = FamousSpotQuizCompletion.objects.get_or_create(
        student=request.user, spot_slug=slug)
    return JsonResponse({'ok': True, 'recorded': created})
