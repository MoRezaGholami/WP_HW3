from datetime import timedelta
from decimal import Decimal
import tempfile

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.models import Ad, AdImage, Category, City
from ads.test_api import make_image


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class AdModerationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='StrongPass123')
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.owner_token = AuthToken.issue_for_user(self.owner)
        self.admin_token = AuthToken.issue_for_user(self.admin)
        self.city = City.objects.create(name='تهران')
        self.category = Category.objects.create(name='دوچرخه')
        self.now = timezone.now()

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')

    def make_ad(self, **overrides):
        data = {
            'owner': self.owner,
            'category': self.category,
            'city': self.city,
            'title': 'bike for sale',
            'description': 'used bike',
            'price': Decimal('100'),
            'neighborhood': 'Vanak',
            'status': Ad.Status.PENDING,
        }
        data.update(overrides)
        ad = Ad.objects.create(**data)
        uploaded = make_image()
        image = AdImage(ad=ad, size_bytes=uploaded.size, sort_order=0)
        image.image.save(uploaded.name, uploaded, save=True)
        return ad

    def test_admin_can_find_pending_ads_and_accept_them(self):
        ad = self.make_ad()
        self.auth(self.admin_token)
        pending = self.client.get('/api/ads/', {'status': 'pending'})
        self.assertEqual(pending.status_code, 200)
        self.assertEqual([item['id'] for item in pending.data['results']], [ad.id])

        accepted = self.client.post(f'/api/ads/{ad.id}/accept/')
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.data['status'], 'published')
        self.assertIsNotNone(accepted.data['published_at'])
        self.assertIsNotNone(accepted.data['expires_at'])

        public = APIClient().get('/api/ads/')
        self.assertEqual([item['id'] for item in public.data['results']], [ad.id])
        self.assertEqual(APIClient().get(f'/api/ads/{ad.id}/').status_code, 200)

    def test_reaccept_after_edit_keeps_original_expiry(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now - timedelta(days=29),
            expires_at=self.now + timedelta(days=1),
        )
        self.auth(self.owner_token)
        edited = self.client.patch(
            f'/api/ads/{ad.id}/',
            {'price': '90'},
            format='json',
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.data['status'], 'pending')

        self.auth(self.admin_token)
        accepted = self.client.post(f'/api/ads/{ad.id}/accept/')
        self.assertEqual(accepted.status_code, 200)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PUBLISHED)
        self.assertEqual(ad.published_at, self.now - timedelta(days=29))
        self.assertEqual(ad.expires_at, self.now + timedelta(days=1))

    def test_deny_requires_reason_and_owner_can_see_and_fix_it(self):
        ad = self.make_ad()
        self.auth(self.admin_token)
        empty = self.client.post(f'/api/ads/{ad.id}/deny/', {'reason': '   '}, format='json')
        self.assertEqual(empty.status_code, 400)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PENDING)

        denied = self.client.post(
            f'/api/ads/{ad.id}/deny/',
            {'reason': 'Photos do not match the description.'},
            format='json',
        )
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(denied.data['status'], 'rejected')

        self.auth(self.owner_token)
        mine = self.client.get('/api/my-ads/')
        rejected = next(item for item in mine.data if item['id'] == ad.id)
        self.assertEqual(rejected['rejection_reason'], 'Photos do not match the description.')

        image_id = ad.images.get().id
        fixed = self.client.patch(
            f'/api/ads/{ad.id}/',
            {'images': [make_image(name='fixed.jpg')], 'remove_image_ids': str(image_id)},
            format='multipart',
        )
        self.assertEqual(fixed.status_code, 200)
        self.assertEqual(fixed.data['status'], 'pending')
        self.assertEqual(len(fixed.data['images']), 1)

    def test_regular_user_cannot_accept_or_deny(self):
        ad = self.make_ad()
        self.auth(self.owner_token)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/accept/').status_code, 403)
        self.assertEqual(
            self.client.post(
                f'/api/ads/{ad.id}/deny/',
                {'reason': 'nope'},
                format='json',
            ).status_code,
            403,
        )
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PENDING)

    def test_accept_or_deny_non_pending_ad_returns_409(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.auth(self.admin_token)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/accept/').status_code, 409)
        self.assertEqual(
            self.client.post(
                f'/api/ads/{ad.id}/deny/',
                {'reason': 'too late'},
                format='json',
            ).status_code,
            409,
        )

    def test_admin_can_delete_ad_in_any_status(self):
        ad = self.make_ad(status=Ad.Status.ARCHIVED)
        self.auth(self.admin_token)
        response = self.client.delete(f'/api/ads/{ad.id}/')
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Ad.objects.filter(pk=ad.id).exists())
