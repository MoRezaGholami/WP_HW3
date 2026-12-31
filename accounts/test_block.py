from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, RatePause, User


class UserBlockTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='sara', password='StrongPass123')
        self.other = User.objects.create_user(username='reza', password='StrongPass123')
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.second_admin = User.objects.create_user(
            username='moderator',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.user_token = AuthToken.issue_for_user(self.user)
        self.admin_token = AuthToken.issue_for_user(self.admin)
        self.now = timezone.now()
        self.blocked_until = self.now + timedelta(minutes=10)

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')

    def block(self, user_id, blocked_until=None, token=None):
        if token is not None:
            self.auth(token)
        return self.client.post(
            f'/api/users/{user_id}/block/',
            {'blocked_until': (blocked_until or self.blocked_until).isoformat()},
            format='json',
        )

    def test_admin_block_revokes_tokens_and_rejects_login_until_end(self):
        response = self.block(self.user.id, token=self.admin_token)
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.blocked_until, self.blocked_until)
        self.user_token.refresh_from_db()
        self.assertIsNotNone(self.user_token.revoked_at)

        self.auth(self.user_token)
        self.assertEqual(self.client.get('/api/auth/session/').status_code, 401)

        self.client.credentials()
        blocked_login = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'StrongPass123'},
            format='json',
        )
        self.assertEqual(blocked_login.status_code, 403)
        self.assertFalse(
            AuthToken.objects.filter(user=self.user, revoked_at__isnull=True).exists()
        )

    def test_after_block_ends_old_token_is_rejected_and_login_works(self):
        self.block(self.user.id, token=self.admin_token)
        later = self.blocked_until + timedelta(seconds=1)
        with patch('accounts.clock.now', return_value=later):
            self.auth(self.user_token)
            self.assertEqual(self.client.get('/api/auth/session/').status_code, 401)

            self.client.credentials()
            login = self.client.post(
                '/api/auth/login/',
                {'username': 'sara', 'password': 'StrongPass123'},
                format='json',
            )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.data['token'])

    def test_regular_user_cannot_block_anyone(self):
        response = self.block(self.other.id, token=self.user_token)
        self.assertEqual(response.status_code, 403)
        self.other.refresh_from_db()
        self.assertIsNone(self.other.blocked_until)

    def test_admin_cannot_block_self_or_another_admin(self):
        self_block = self.block(self.admin.id, token=self.admin_token)
        other_admin = self.block(self.second_admin.id, token=self.admin_token)
        self.assertEqual(self_block.status_code, 403)
        self.assertEqual(other_admin.status_code, 403)
        self.admin.refresh_from_db()
        self.second_admin.refresh_from_db()
        self.assertIsNone(self.admin.blocked_until)
        self.assertIsNone(self.second_admin.blocked_until)

    def test_past_end_time_is_rejected_and_account_is_unchanged(self):
        response = self.block(
            self.user.id,
            blocked_until=self.now - timedelta(minutes=1),
            token=self.admin_token,
        )
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.blocked_until)
        self.user_token.refresh_from_db()
        self.assertIsNone(self.user_token.revoked_at)

    def test_pause_and_admin_block_are_independent_on_login(self):
        pause_until = self.now + timedelta(seconds=60)
        RatePause.objects.create(
            kind=RatePause.Kind.USER,
            key=str(self.user.id),
            blocked_until=pause_until,
        )
        RatePause.objects.create(
            kind=RatePause.Kind.IP,
            key='127.0.0.1',
            blocked_until=pause_until,
        )
        self.user.blocked_until = self.now + timedelta(minutes=10)
        self.user.save(update_fields=['blocked_until'])

        paused_login = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'StrongPass123'},
            format='json',
        )
        self.assertEqual(paused_login.status_code, 429)

        after_pause = pause_until + timedelta(seconds=1)
        with patch('accounts.clock.now', return_value=after_pause):
            blocked_login = self.client.post(
                '/api/auth/login/',
                {'username': 'sara', 'password': 'StrongPass123'},
                format='json',
            )
        self.assertEqual(blocked_login.status_code, 403)

        RatePause.objects.all().delete()
        self.user.refresh_from_db()
        self.assertEqual(self.user.blocked_until, self.now + timedelta(minutes=10))

    def test_guest_cannot_block_a_user(self):
        response = self.block(self.user.id)
        self.assertEqual(response.status_code, 401)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.blocked_until)
