from datetime import timedelta
from decimal import Decimal
import tempfile

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.models import Ad, AdImage, Category, City
from ads.services import count_active_ads, publish_ad
from ads.test_api import make_image


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class AdExpiryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='StrongPass123')
        self.other = User.objects.create_user(username='other', password='StrongPass123')
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.owner_token = AuthToken.issue_for_user(self.owner)
        self.other_token = AuthToken.issue_for_user(self.other)
        self.admin_token = AuthToken.issue_for_user(self.admin)
        self.city = City.objects.create(name='تهران')
        self.category = Category.objects.create(name='دوچرخه')
        self.now = timezone.now()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.owner_token.key}')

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

    def test_first_publish_sets_thirty_day_expiry(self):
        ad = self.make_ad()
        publish_ad(ad, at=self.now)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PUBLISHED)
        self.assertEqual(ad.published_at, self.now)
        self.assertEqual(ad.expires_at, self.now + timedelta(days=30))

    def test_republish_after_edit_keeps_original_deadline(self):
        ad = self.make_ad()
        publish_ad(ad, at=self.now)
        later = self.now + timedelta(days=29)
        ad.status = Ad.Status.PENDING
        ad.save(update_fields=['status'])
        publish_ad(ad, at=later)
        ad.refresh_from_db()
        self.assertEqual(ad.published_at, self.now)
        self.assertEqual(ad.expires_at, self.now + timedelta(days=30))
        self.assertEqual(ad.expires_at - later, timedelta(days=1))

    def test_pending_rereview_and_special_ads_expire_on_deadline(self):
        pending = self.make_ad(
            status=Ad.Status.PENDING,
            published_at=self.now - timedelta(days=30),
            expires_at=self.now - timedelta(seconds=1),
            special_until=self.now + timedelta(days=2),
        )
        published = self.make_ad(
            title='special bike',
            status=Ad.Status.PUBLISHED,
            published_at=self.now - timedelta(days=30),
            expires_at=self.now - timedelta(seconds=1),
            special_until=self.now + timedelta(days=2),
        )
        archived = self.make_ad(
            title='archived bike',
            status=Ad.Status.ARCHIVED,
            published_at=self.now - timedelta(days=40),
            expires_at=self.now - timedelta(days=10),
        )

        public = APIClient().get('/api/ads/')
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public.data['count'], 0)

        pending.refresh_from_db()
        published.refresh_from_db()
        archived.refresh_from_db()
        self.assertEqual(pending.status, Ad.Status.EXPIRED)
        self.assertEqual(published.status, Ad.Status.EXPIRED)
        self.assertEqual(archived.status, Ad.Status.ARCHIVED)
        self.assertEqual(count_active_ads(self.owner), 0)

    def test_expired_ad_is_hidden_from_guest_and_visible_to_owner_and_admin(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
        )
        guest = APIClient()
        self.assertEqual(guest.get(f'/api/ads/{ad.id}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/ads/{ad.id}/').status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.admin_token.key}')
        self.assertEqual(self.client.get(f'/api/ads/{ad.id}/').status_code, 200)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.EXPIRED)

    def test_owner_can_renew_expired_ad_without_changing_special_until(self):
        special_until = self.now + timedelta(days=2)
        ad = self.make_ad(
            status=Ad.Status.EXPIRED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
            special_until=special_until,
        )
        response = self.client.post(f'/api/ads/{ad.id}/renew/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'pending')
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PENDING)
        self.assertIsNone(ad.published_at)
        self.assertIsNone(ad.expires_at)
        self.assertEqual(ad.special_until, special_until)

        publish_ad(ad, at=self.now)
        ad.refresh_from_db()
        self.assertEqual(ad.published_at, self.now)
        self.assertEqual(ad.expires_at, self.now + timedelta(days=30))
        self.assertEqual(ad.special_until, special_until)

    def test_renew_requires_expired_status_and_free_active_slot(self):
        published = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.assertEqual(self.client.post(f'/api/ads/{published.id}/renew/').status_code, 409)

        for index in range(10):
            self.make_ad(title=f'active {index}')
        expired = self.make_ad(
            title='expired bike',
            status=Ad.Status.EXPIRED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
        )
        blocked = self.client.post(f'/api/ads/{expired.id}/renew/')
        self.assertEqual(blocked.status_code, 409)
        expired.refresh_from_db()
        self.assertEqual(expired.status, Ad.Status.EXPIRED)

    def test_other_user_cannot_renew_someone_elses_expired_ad(self):
        ad = self.make_ad(
            status=Ad.Status.EXPIRED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.other_token.key}')
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/renew/').status_code, 404)
