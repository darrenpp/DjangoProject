"""Small monitoring endpoints that never return secrets or database errors."""
from django.db import connection
from django.conf import settings
from django.core.cache import caches
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@require_safe
@never_cache
def live(request):
    return JsonResponse({'status': 'ok'})


@require_safe
@never_cache
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        if getattr(settings, 'AUTH_RATE_LIMIT_ENABLED', False):
            caches['authentication'].get('readiness-cache-check')
    except Exception:
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok'})
