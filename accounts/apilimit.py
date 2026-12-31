import json
import math
import re
from datetime import timedelta

from django.db import transaction
from django.http import JsonResponse

from accounts import clock
from accounts.models import ApiHit, AuthToken, RatePause, User
from accounts.ratelimit import client_ip

API_LIMIT = 5
API_WINDOW_SECONDS = 10
PAUSE_SECONDS = 60
IMAGE_PATH = re.compile(r'^/api/ads/\d+/images/\d+/?$')
LOGIN_PATHS = {'/api/auth/login', '/api/auth/login/'}


def retry_after_seconds(until, now):
    remaining = (until - now).total_seconds()
    return max(1, math.ceil(remaining))


def is_exempt(request):
    if request.method == 'OPTIONS':
        return True
    path = request.path
    if path.startswith('/api/docs') or path.startswith('/api/schema'):
        return True
    if path.startswith('/static/') or path.startswith('/media/'):
        return True
    if request.method == 'GET' and IMAGE_PATH.match(path):
        return True
    return False


def is_login_request(request):
    return request.method == 'POST' and request.path in LOGIN_PATHS


def token_user(request, active_only=True):
    header = request.META.get('HTTP_AUTHORIZATION', '')
    parts = header.split()
    if len(parts) != 2 or parts[0] != 'Bearer':
        return None
    token = AuthToken.objects.select_related('user').filter(key=parts[1]).first()
    if token is None:
        return None
    if active_only and (not token.is_active or not token.user.is_active):
        return None
    return token.user


def login_username(request):
    if not is_login_request(request):
        return None
    content_type = request.META.get('CONTENT_TYPE', '')
    if 'application/json' in content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        username = payload.get('username') if isinstance(payload, dict) else None
    else:
        username = request.POST.get('username')
    if username in (None, ''):
        return None
    return str(username)


def active_pause_until(kind, key, now):
    pause = RatePause.objects.filter(kind=kind, key=key, blocked_until__gt=now).first()
    if pause is None:
        return None
    return pause.blocked_until


def pause_retry_after(request, user, now):
    waits = []
    ip_until = active_pause_until(RatePause.Kind.IP, client_ip(request), now)
    if ip_until is not None:
        waits.append(retry_after_seconds(ip_until, now))

    paused_users = []
    if user is not None:
        paused_users.append(user)
    username = login_username(request)
    if username:
        login_user = User.objects.filter(username=username).first()
        if login_user is not None:
            paused_users.append(login_user)

    for paused_user in paused_users:
        user_until = active_pause_until(RatePause.Kind.USER, str(paused_user.id), now)
        if user_until is not None:
            waits.append(retry_after_seconds(user_until, now))

    if not waits:
        return None
    return max(waits)


def counted_hits(user, ip_address, now):
    window_start = now - timedelta(seconds=API_WINDOW_SECONDS)
    if user is None:
        return ApiHit.objects.filter(
            user__isnull=True,
            ip_address=ip_address,
            created_at__gt=window_start,
        )
    return ApiHit.objects.filter(user=user, created_at__gt=window_start)


def start_pause(kind, key, now):
    blocked_until = now + timedelta(seconds=PAUSE_SECONDS)
    pause, created = RatePause.objects.get_or_create(
        kind=kind,
        key=key,
        defaults={'blocked_until': blocked_until},
    )
    if not created and pause.blocked_until < blocked_until:
        pause.blocked_until = blocked_until
        pause.save(update_fields=['blocked_until'])
    return pause.blocked_until


def too_many_requests(retry_after):
    response = JsonResponse({'detail': 'Too many requests.'}, status=429)
    response['Retry-After'] = str(retry_after)
    return response


def enforce_api_limit(request):
    if is_exempt(request):
        return None

    now = clock.now()
    ip_address = client_ip(request)
    login_request = is_login_request(request)
    pause_user = None if login_request else token_user(request, active_only=False)
    user = None if login_request else token_user(request, active_only=True)

    with transaction.atomic():
        retry_after = pause_retry_after(request, pause_user, now)
        if retry_after is not None:
            return too_many_requests(retry_after)

        hits = counted_hits(user, ip_address, now)
        if hits.count() >= API_LIMIT:
            until_values = [start_pause(RatePause.Kind.IP, ip_address, now)]
            if user is not None:
                until_values.append(start_pause(RatePause.Kind.USER, str(user.id), now))
                AuthToken.revoke_all_for_user(user)
            retry_after = max(retry_after_seconds(until, now) for until in until_values)
            return too_many_requests(retry_after)

        ApiHit.objects.create(
            user=user,
            ip_address=ip_address,
            created_at=now,
        )
    return None


def clear_api_limits():
    ApiHit.objects.all().delete()
    RatePause.objects.all().delete()
