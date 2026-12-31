from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import ApiHit, AuthToken, RatePause, User


class ApiRateLimitTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='sara', password='StrongPass123')
        self.other = User.objects.create_user(username='reza', password='StrongPass123')
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.token = AuthToken.issue_for_user(self.user)
        self.second_token = AuthToken.issue_for_user(self.user)
        self.now = timezone.now()

    def call(self, seconds=0, path='/api/health/', method='get', token=None, ip='127.0.0.1', data=None):
        client = APIClient()
        if token is not None:
            client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')
        with patch('accounts.clock.now', return_value=self.now + timedelta(seconds=seconds)):
            handler = getattr(client, method)
            if data is None:
                return handler(path, REMOTE_ADDR=ip)
            return handler(path, data, format='json', REMOTE_ADDR=ip)

    def test_sixth_authenticated_request_pauses_account_and_revokes_tokens(self):
        for seconds in range(5):
            response = self.call(seconds, path='/api/auth/session/', token=self.token)
            self.assertEqual(response.status_code, 200)

        blocked = self.call(5, path='/api/cities/', token=self.second_token)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked['Retry-After'], '60')
        self.assertEqual(ApiHit.objects.filter(user=self.user).count(), 5)

        self.token.refresh_from_db()
        self.second_token.refresh_from_db()
        self.assertIsNotNone(self.token.revoked_at)
        self.assertIsNotNone(self.second_token.revoked_at)

        paused = self.call(6, path='/api/auth/session/', token=self.token, ip='10.0.0.9')
        self.assertEqual(paused.status_code, 429)
        self.assertEqual(ApiHit.objects.filter(user=self.user).count(), 5)

        login_from_other_ip = self.call(
            6,
            path='/api/auth/login/',
            method='post',
            ip='10.0.0.9',
            data={'username': 'sara', 'password': 'StrongPass123'},
        )
        self.assertEqual(login_from_other_ip.status_code, 429)

        still_paused = self.call(64, path='/api/auth/session/', token=self.token, ip='10.0.0.9')
        self.assertEqual(still_paused.status_code, 429)

        recovered = self.call(
            66,
            path='/api/auth/login/',
            method='post',
            data={'username': 'sara', 'password': 'StrongPass123'},
        )
        self.assertEqual(recovered.status_code, 200)
        old_token = self.call(66, path='/api/auth/session/', token=self.token)
        self.assertEqual(old_token.status_code, 401)

    def test_guest_limit_is_per_ip_and_pauses_only_that_ip(self):
        for seconds in range(5):
            self.assertEqual(self.call(seconds, ip='10.0.0.4').status_code, 200)
        blocked = self.call(5, ip='10.0.0.4')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked['Retry-After'], '60')
        self.assertFalse(RatePause.objects.filter(kind=RatePause.Kind.USER).exists())

        other_ip = self.call(5, ip='10.0.0.5')
        self.assertEqual(other_ip.status_code, 200)
        paused_again = self.call(6, ip='10.0.0.4')
        self.assertEqual(paused_again.status_code, 429)
        self.assertEqual(
            ApiHit.objects.filter(user__isnull=True, ip_address='10.0.0.4').count(),
            5,
        )

    def test_limit_is_shared_across_paths_methods_and_tokens(self):
        self.assertEqual(self.call(0, path='/api/health/', token=self.token).status_code, 200)
        self.assertEqual(self.call(1, path='/api/cities/', token=self.second_token).status_code, 200)
        self.assertEqual(self.call(2, path='/api/categories/', token=self.token).status_code, 200)
        self.assertEqual(
            self.call(3, path='/api/auth/profile/', token=self.second_token).status_code,
            200,
        )
        self.assertEqual(self.call(4, path='/api/my-ads/', token=self.token).status_code, 200)
        blocked = self.call(5, path='/api/favorites/', token=self.second_token)
        self.assertEqual(blocked.status_code, 429)

    def test_admin_is_subject_to_the_same_account_limit(self):
        admin_token = AuthToken.issue_for_user(self.admin)
        for seconds in range(5):
            self.assertEqual(
                self.call(seconds, path='/api/auth/session/', token=admin_token).status_code,
                200,
            )
        blocked = self.call(5, path='/api/reports/', token=admin_token)
        self.assertEqual(blocked.status_code, 429)

    def test_login_is_counted_by_ip_before_user_identification(self):
        for seconds in range(5):
            response = self.call(
                seconds,
                path='/api/auth/login/',
                method='post',
                data={'username': 'sara', 'password': 'wrong-password'},
            )
            self.assertEqual(response.status_code, 400)
        blocked = self.call(
            5,
            path='/api/auth/login/',
            method='post',
            data={'username': 'sara', 'password': 'StrongPass123'},
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()['detail'], 'Too many requests.')
        self.token.refresh_from_db()
        self.assertIsNone(self.token.revoked_at)

    def test_exempt_paths_do_not_count_or_trigger_pause(self):
        for seconds in range(6):
            self.assertEqual(self.call(seconds, path='/api/docs/').status_code, 200)
            self.assertEqual(self.call(seconds, path='/api/schema/').status_code, 200)
            options = self.client.options('/api/health/')
            self.assertIn(options.status_code, (200, 204))
        self.assertEqual(ApiHit.objects.count(), 0)
        self.assertEqual(self.call(0).status_code, 200)

    def test_failed_request_still_counts_toward_the_limit(self):
        for seconds in range(5):
            response = self.call(seconds, path='/api/auth/session/')
            self.assertEqual(response.status_code, 401)
        blocked = self.call(5, path='/api/auth/session/')
        self.assertEqual(blocked.status_code, 429)

    def test_pause_requests_are_not_counted_and_do_not_extend_pause(self):
        for seconds in range(5):
            self.call(seconds, ip='10.0.0.7')
        first = self.call(5, ip='10.0.0.7')
        self.assertEqual(first.status_code, 429)
        pause = RatePause.objects.get(kind=RatePause.Kind.IP, key='10.0.0.7')
        blocked_until = pause.blocked_until

        later = self.call(20, ip='10.0.0.7')
        self.assertEqual(later.status_code, 429)
        self.assertEqual(later['Retry-After'], '45')
        pause.refresh_from_db()
        self.assertEqual(pause.blocked_until, blocked_until)
        self.assertEqual(
            ApiHit.objects.filter(user__isnull=True, ip_address='10.0.0.7').count(),
            5,
        )


class ConcurrentApiRateLimitTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='sara', password='StrongPass123')
        self.token = AuthToken.issue_for_user(self.user)
        now = timezone.now()
        for _ in range(4):
            ApiHit.objects.create(user=self.user, ip_address='127.0.0.1', created_at=now)

    def test_two_concurrent_requests_allow_only_one_past_the_limit(self):
        def send(_suffix):
            connections.close_all()
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.token.key}')
            response = client.get('/api/health/')
            connections.close_all()
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(send, ['a', 'b']))

        self.assertEqual(sorted(statuses), [200, 429])
        self.assertEqual(ApiHit.objects.filter(user=self.user).count(), 5)
        self.token.refresh_from_db()
        self.assertIsNotNone(self.token.revoked_at)
        self.assertTrue(
            RatePause.objects.filter(kind=RatePause.Kind.USER, key=str(self.user.id)).exists()
        )
