from django.test import TestCase

from accounts.models import User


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
