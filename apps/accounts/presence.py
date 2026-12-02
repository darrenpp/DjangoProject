"""Staff presence derived from authenticated sessions, shared across LAN interfaces."""
from datetime import datetime, timezone as datetime_timezone
import math

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

ONLINE_SECONDS = 120


def staff_presence(now=None):
    now = now or timezone.now()
    sessions = []
    for session in Session.objects.filter(expire_date__gt=now).iterator():
        data = session.get_decoded()
        try:
            uid = int(data.get('_auth_user_id', ''))
            activity = float(data.get('last_activity', 0))
        except (TypeError, ValueError, OverflowError):
            continue
        if (not math.isfinite(activity) or activity > now.timestamp()
                or now.timestamp() - activity >= settings.SESSION_COOKIE_AGE
                or data.get('_auth_user_backend') not in settings.AUTHENTICATION_BACKENDS):
            continue
        sessions.append((uid, activity, data.get('_auth_user_hash', '')))
    users = get_user_model().objects.filter(pk__in={row[0] for row in sessions}, is_active=True, is_staff=True)
    users = {user.pk: user for user in users}
    latest = {}
    for uid, activity, auth_hash in sessions:
        user = users.get(uid)
        if user and isinstance(auth_hash, str) and constant_time_compare(auth_hash, user.get_session_auth_hash()):
            latest[uid] = max(activity, latest.get(uid, 0))
    rows = []
    for uid, activity in latest.items():
        user = users[uid]
        department = user.department.strip()
        office = ('medical' if 'medical' in department.lower() else
                  'nursing' if 'nursing' in department.lower() else 'other')
        rows.append({'id': uid, 'name': user.get_full_name(), 'role': user.get_role_display(),
                     'office': office, 'department': department or 'Shared staff',
                     'status': 'online' if now.timestamp() - activity < ONLINE_SECONDS else 'away',
                     'last_active': datetime.fromtimestamp(activity, datetime_timezone.utc).isoformat()})
    rows.sort(key=lambda row: (row['status'] != 'online', row['office'], row['name'].casefold()))
    return {'users': rows, 'online': sum(row['status'] == 'online' for row in rows),
            'counts': {office: sum(row['office'] == office and row['status'] == 'online' for row in rows)
                       for office in ('medical', 'nursing', 'other')},
            'checked_at': now.isoformat(), 'online_seconds': ONLINE_SECONDS}


@never_cache
@require_http_methods(['GET', 'POST'])
def presence_view(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Authentication required.'}, status=401)
    if not request.user.is_active or not request.user.is_staff:
        return JsonResponse({'detail': 'Staff access required.'}, status=403)
    # POST is a heartbeat sent only after browser interaction. GET polling must
    # never refresh last_activity and defeat the existing idle logout.
    if request.method == 'POST':
        return JsonResponse({'status': 'ok'})
    return JsonResponse(staff_presence())
