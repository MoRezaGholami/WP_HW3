from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, LoginAttempt, User


class LoginRateLimitTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='sara', password='StrongPass123')
        self.now = timezone.now()

    def login(self, seconds=0, username='sara', password='wrong-password', ip='127.0.0.1'):
        with patch('accounts.clock.now', return_value=self.now + timedelta(seconds=seconds)):
            return self.client.post(
                '/api/auth/login/',
                {'username': username, 'password': password},
                format='json',
                REMOTE_ADDR=ip,
            )

    def test_sixth_username_attempt_is_rejected_with_retry_after(self):
        for seconds in (0, 8, 16, 24, 32):
            response = self.login(seconds)
            self.assertEqual(response.status_code, 400)

        blocked = self.login(40)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked['Retry-After'], '20')
        self.assertEqual(LoginAttempt.objects.filter(username='sara').count(), 5)

        still_blocked = self.login(40)
        self.assertEqual(still_blocked.status_code, 429)
        self.assertEqual(still_blocked['Retry-After'], '20')
        self.assertEqual(LoginAttempt.objects.filter(username='sara').count(), 5)

        allowed = self.login(60, password='StrongPass123')
        self.assertEqual(allowed.status_code, 200)

    def test_successful_logins_count_toward_the_username_limit(self):
        for index in range(5):
            response = self.login(index * 11, password='StrongPass123')
            self.assertEqual(response.status_code, 200)
        blocked = self.login(55, password='StrongPass123')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.data['detail'], 'Too many login attempts.')

    def test_username_limit_survives_ip_change(self):
        for index in range(5):
            self.assertEqual(self.login(index * 11, ip='10.0.0.1').status_code, 400)
        blocked = self.login(55, ip='10.0.0.2')
        self.assertEqual(blocked.status_code, 429)

    def test_ip_limit_survives_username_change(self):
        for index in range(20):
            User.objects.create_user(username=f'user{index}', password='StrongPass123')
            response = self.login(index * 11, username=f'user{index}', ip='10.0.0.8')
            self.assertEqual(response.status_code, 400)
        User.objects.create_user(username='user20', password='StrongPass123')
        blocked = self.login(220, username='user20', ip='10.0.0.8')
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked['Retry-After']), 1)

    def test_incomplete_login_request_is_not_counted(self):
        for index in range(6):
            with patch('accounts.clock.now', return_value=self.now + timedelta(seconds=index * 11)):
                response = self.client.post(
                    '/api/auth/login/',
                    {'username': 'sara'},
                    format='json',
                )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(LoginAttempt.objects.count(), 0)
        allowed = self.login(66, password='StrongPass123')
        self.assertEqual(allowed.status_code, 200)

    def test_rate_limit_does_not_revoke_existing_tokens(self):
        token = AuthToken.issue_for_user(self.user)
        for index in range(5):
            self.login(index * 11)
        blocked = self.login(55, password='StrongPass123')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.data['detail'], 'Too many login attempts.')

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')
        session = self.client.get('/api/auth/session/')
        self.assertEqual(session.status_code, 200)
        token.refresh_from_db()
        self.assertIsNone(token.revoked_at)
