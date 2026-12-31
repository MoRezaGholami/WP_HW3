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
class AccessControlTests(TestCase):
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

    def image_url(self, ad):
        return f'/api/ads/{ad.id}/images/{ad.images.get().id}/'

    def assert_hidden_from(self, client, ad):
        self.assertEqual(client.get(f'/api/ads/{ad.id}/').status_code, 404)
        self.assertEqual(client.get(self.image_url(ad)).status_code, 404)

    def assert_visible_to(self, client, ad):
        detail = client.get(f'/api/ads/{ad.id}/')
        image = client.get(self.image_url(ad))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(len(detail.data['images']), 1)

    def test_pending_ad_matches_access_table_on_detail_image_and_lists(self):
        ad = self.make_ad()
        guest = APIClient()
        self.assert_hidden_from(guest, ad)

        self.auth(self.other_token)
        self.assert_hidden_from(self.client, ad)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/favorite/').status_code, 404)

        self.auth(self.owner_token)
        self.assert_visible_to(self.client, ad)

        self.auth(self.admin_token)
        self.assert_visible_to(self.client, ad)
        public = guest.get('/api/ads/')
        self.assertEqual(public.data['count'], 0)
        pending = self.client.get('/api/ads/', {'status': 'pending'})
        self.assertEqual([item['id'] for item in pending.data['results']], [ad.id])

    def test_rejected_archived_and_expired_ads_stay_private(self):
        ads = [
            self.make_ad(title='rejected', status=Ad.Status.REJECTED),
            self.make_ad(title='archived', status=Ad.Status.ARCHIVED),
            self.make_ad(
                title='expired',
                status=Ad.Status.EXPIRED,
                published_at=self.now - timedelta(days=31),
                expires_at=self.now - timedelta(days=1),
            ),
        ]
        guest = APIClient()
        self.auth(self.other_token)
        other = self.client
        for ad in ads:
            self.assert_hidden_from(guest, ad)
            self.assert_hidden_from(other, ad)
            self.auth(self.owner_token)
            self.assert_visible_to(self.client, ad)
            self.auth(self.admin_token)
            self.assert_visible_to(self.client, ad)
            self.auth(self.other_token)

        public_ids = [item['id'] for item in guest.get('/api/ads/').data['results']]
        self.assertEqual(public_ids, [])

    def test_swapping_ad_id_on_edit_is_rejected_and_neither_ad_changes(self):
        own = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        other_owner_ad = self.make_ad(
            owner=self.other,
            title='other bike',
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.auth(self.owner_token)
        response = self.client.patch(
            f'/api/ads/{own.id}/',
            {'id': other_owner_ad.id, 'title': 'hijacked'},
            format='json',
        )
        self.assertEqual(response.status_code, 403)
        own.refresh_from_db()
        other_owner_ad.refresh_from_db()
        self.assertEqual(own.title, 'bike for sale')
        self.assertEqual(other_owner_ad.title, 'other bike')

    def test_edit_archive_and_special_are_owner_only(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.auth(self.other_token)
        self.assertEqual(
            self.client.patch(f'/api/ads/{ad.id}/', {'title': 'nope'}, format='json').status_code,
            403,
        )
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/archive/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/special/').status_code, 403)
        ad.refresh_from_db()
        self.assertEqual(ad.title, 'bike for sale')
        self.assertEqual(ad.status, Ad.Status.PUBLISHED)
        self.assertIsNone(ad.special_until)

    def test_delete_is_allowed_for_owner_or_admin_only(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.auth(self.other_token)
        self.assertEqual(self.client.delete(f'/api/ads/{ad.id}/').status_code, 403)
        self.assertTrue(Ad.objects.filter(pk=ad.id).exists())

        self.auth(self.admin_token)
        self.assertEqual(self.client.delete(f'/api/ads/{ad.id}/').status_code, 204)
        self.assertFalse(Ad.objects.filter(pk=ad.id).exists())

    def test_moderation_and_reports_are_admin_only(self):
        ad = self.make_ad()
        self.auth(self.other_token)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/accept/').status_code, 403)
        self.assertEqual(
            self.client.post(f'/api/ads/{ad.id}/deny/', {'reason': 'no'}, format='json').status_code,
            403,
        )
        self.assertEqual(self.client.get('/api/reports/').status_code, 403)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PENDING)

    def test_public_list_excludes_hidden_ads_before_pagination(self):
        visible = self.make_ad(
            title='visible bike',
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        for index in range(10):
            self.make_ad(title=f'pending {index}')
        guest = APIClient().get('/api/ads/', {'page': 1, 'page_size': 1})
        self.assertEqual(guest.status_code, 200)
        self.assertEqual(guest.data['count'], 1)
        self.assertEqual(guest.data['results'][0]['id'], visible.id)
