import math
from datetime import timedelta

from django.utils import timezone

from accounts.models import LoginAttempt

USERNAME_LIMIT = 5
USERNAME_WINDOW_SECONDS = 60
IP_LIMIT = 20
IP_WINDOW_SECONDS = 300


def current_time(at=None):
    return at or timezone.now()


def client_ip(request):
    return request.META.get('REMOTE_ADDR') or '0.0.0.0'


def reached_credential_check(data):
    username = data.get('username')
    password = data.get('password')
    return username not in (None, '') and password not in (None, '')


def _retry_after(attempts, window_seconds, now):
    oldest = attempts[0].created_at
    remaining = (oldest + timedelta(seconds=window_seconds) - now).total_seconds()
    return max(1, math.ceil(remaining))


def login_retry_after(username, ip_address, at=None):
    now = current_time(at)
    waits = []

    username_attempts = list(
        LoginAttempt.objects.filter(
            username=username,
            created_at__gt=now - timedelta(seconds=USERNAME_WINDOW_SECONDS),
        ).order_by('created_at')
    )
    if len(username_attempts) >= USERNAME_LIMIT:
        waits.append(_retry_after(username_attempts, USERNAME_WINDOW_SECONDS, now))

    ip_attempts = list(
        LoginAttempt.objects.filter(
            ip_address=ip_address,
            created_at__gt=now - timedelta(seconds=IP_WINDOW_SECONDS),
        ).order_by('created_at')
    )
    if len(ip_attempts) >= IP_LIMIT:
        waits.append(_retry_after(ip_attempts, IP_WINDOW_SECONDS, now))

    if not waits:
        return None
    return max(waits)


def record_login_attempt(username, ip_address, at=None):
    return LoginAttempt.objects.create(
        username=username,
        ip_address=ip_address,
        created_at=current_time(at),
    )
