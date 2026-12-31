from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import AuthToken, User


class UserModelTests(TestCase):
    def test_password_is_hashed_with_django_hasher(self):
        user = User.objects.create_user(
            username='sara',
            password='secret-pass',
            display_name='Sara',
        )
        self.assertNotEqual(user.password, 'secret-pass')
        self.assertTrue(user.check_password('secret-pass'))

    def test_public_registration_defaults_to_regular_user(self):
        user = User.objects.create_user(
            username='reza',
            password='secret-pass',
        )
        self.assertEqual(user.role, User.Role.USER)
        self.assertEqual(user.display_name, 'reza')
        self.assertFalse(user.is_admin)


class AuthAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_register_creates_regular_user_and_returns_201(self):
        response = self.client.post(
            '/api/auth/register/',
            {
                'username': 'sara',
                'password': 'StrongPass123',
                'display_name': 'Sara',
                'role': 'admin',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['role'], 'user')
        user = User.objects.get(username='sara')
        self.assertEqual(user.role, User.Role.USER)
        self.assertTrue(user.check_password('StrongPass123'))

    def test_register_rejects_invalid_data_with_400(self):
        response = self.client.post(
            '/api/auth/register/',
            {'username': '', 'password': '123'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username='').exists())

    def test_login_returns_bearer_token(self):
        User.objects.create_user(username='sara', password='StrongPass123')
        response = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'StrongPass123'},
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['token_type'], 'Bearer')
        self.assertTrue(AuthToken.objects.filter(key=response.data['token']).exists())

    def test_login_rejects_wrong_password(self):
        User.objects.create_user(username='sara', password='StrongPass123')
        response = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'wrong-password'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_session_requires_valid_token(self):
        user = User.objects.create_user(username='sara', password='StrongPass123')
        token = AuthToken.issue_for_user(user)

        unauthorized = self.client.get('/api/auth/session/')
        self.assertEqual(unauthorized.status_code, 401)

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')
        authorized = self.client.get('/api/auth/session/')
        self.assertEqual(authorized.status_code, 200)
        self.assertEqual(authorized.data['username'], 'sara')

        token.revoked_at = token.created_at
        token.save(update_fields=['revoked_at'])
        revoked = self.client.get('/api/auth/session/')
        self.assertEqual(revoked.status_code, 401)

    def test_login_issues_independent_tokens_for_same_account(self):
        User.objects.create_user(username='sara', password='StrongPass123')
        first = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'StrongPass123'},
            format='json',
        )
        second = self.client.post(
            '/api/auth/login/',
            {'username': 'sara', 'password': 'StrongPass123'},
            format='json',
        )
        self.assertNotEqual(first.data['token'], second.data['token'])
        self.assertEqual(AuthToken.objects.filter(user__username='sara').count(), 2)
