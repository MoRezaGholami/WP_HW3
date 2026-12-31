from datetime import timedelta
from decimal import Decimal
import tempfile

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.models import Ad, AdImage, Category, City, Favorite, Report
from ads.test_api import make_image


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class CommunityAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username='owner',
            password='StrongPass123',
            display_name='Owner',
            contact_info='09120000000',
        )
        self.other = User.objects.create_user(
            username='other',
            password='StrongPass123',
            display_name='Other',
        )
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
            display_name='Admin',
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
            'status': Ad.Status.PUBLISHED,
            'published_at': self.now,
            'expires_at': self.now + timedelta(days=10),
        }
        data.update(overrides)
        ad = Ad.objects.create(**data)
        uploaded = make_image()
        image = AdImage(ad=ad, size_bytes=uploaded.size, sort_order=0)
        image.image.save(uploaded.name, uploaded, save=True)
        return ad

    def test_user_can_report_someone_elses_published_ad_once(self):
        ad = self.make_ad()
        self.auth(self.other_token)
        created = self.client.post(
            f'/api/ads/{ad.id}/reports/',
            {'reason': 'spam', 'description': 'Duplicate listing'},
            format='json',
        )
        duplicate = self.client.post(
            f'/api/ads/{ad.id}/reports/',
            {'reason': 'spam again'},
            format='json',
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data['reporter_id'], self.other.id)
        self.assertEqual(duplicate.status_code, 409)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.PUBLISHED)
        self.assertEqual(Report.objects.count(), 1)

    def test_report_rejects_own_ad_pending_ad_and_missing_ad(self):
        own = self.make_ad()
        pending = self.make_ad(title='pending bike', status=Ad.Status.PENDING)
        self.auth(self.owner_token)
        self.assertEqual(
            self.client.post(
                f'/api/ads/{own.id}/reports/',
                {'reason': 'spam'},
                format='json',
            ).status_code,
            400,
        )
        self.auth(self.other_token)
        self.assertEqual(
            self.client.post(
                f'/api/ads/{pending.id}/reports/',
                {'reason': 'spam'},
                format='json',
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                '/api/ads/999999/reports/',
                {'reason': 'spam'},
                format='json',
            ).status_code,
            404,
        )

    def test_admin_can_filter_reports_and_mark_them_reviewed(self):
        ad = self.make_ad()
        Report.objects.create(ad=ad, reporter=self.other, reason='spam')
        self.auth(self.other_token)
        self.assertEqual(self.client.get('/api/reports/').status_code, 403)

        self.auth(self.admin_token)
        listed = self.client.get('/api/reports/', {'status': 'open', 'ad_id': ad.id})
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.data), 1)
        report_id = listed.data[0]['id']
        reviewed = self.client.patch(
            f'/api/reports/{report_id}/',
            {'status': 'reviewed'},
            format='json',
        )
        self.assertEqual(reviewed.status_code, 200)
        self.assertEqual(reviewed.data['status'], 'reviewed')
        self.assertEqual(
            self.client.get('/api/reports/', {'status': 'open'}).data,
            [],
        )

    def test_favorite_is_idempotent_and_private_to_each_user(self):
        ad = self.make_ad()
        self.auth(self.other_token)
        first = self.client.post(f'/api/ads/{ad.id}/favorite/')
        second = self.client.post(f'/api/ads/{ad.id}/favorite/')
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(Favorite.objects.count(), 1)

        Favorite.objects.create(user=self.owner, ad=ad)
        removed = self.client.delete(f'/api/ads/{ad.id}/favorite/')
        self.assertEqual(removed.status_code, 204)
        self.assertTrue(Favorite.objects.filter(user=self.owner, ad=ad).exists())
        self.assertTrue(Ad.objects.filter(pk=ad.id).exists())
        self.assertEqual(self.client.get('/api/favorites/').data, [])

        self.auth(self.owner_token)
        owner_favorites = self.client.get('/api/favorites/')
        self.assertEqual([item['id'] for item in owner_favorites.data], [ad.id])

    def test_hidden_ads_disappear_from_favorites_but_relation_remains(self):
        ad = self.make_ad()
        Favorite.objects.create(user=self.other, ad=ad)
        ad.status = Ad.Status.ARCHIVED
        ad.save(update_fields=['status'])

        self.auth(self.other_token)
        self.assertEqual(self.client.get('/api/favorites/').data, [])
        self.assertTrue(Favorite.objects.filter(user=self.other, ad=ad).exists())
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/favorite/').status_code, 404)

    def test_profile_update_and_public_profile_do_not_leak_private_data(self):
        published = self.make_ad()
        self.make_ad(title='pending bike', status=Ad.Status.PENDING)
        self.auth(self.owner_token)
        updated = self.client.patch(
            '/api/auth/profile/',
            {'display_name': 'Owner Two', 'contact_info': '09121111111'},
            format='json',
        )
        role_change = self.client.patch(
            '/api/auth/profile/',
            {'role': 'admin'},
            format='json',
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data['display_name'], 'Owner Two')
        self.assertEqual(updated.data['contact_info'], '09121111111')
        self.assertEqual(role_change.status_code, 400)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.role, User.Role.USER)

        public = APIClient().get(f'/api/users/{self.owner.id}/')
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public.data['display_name'], 'Owner Two')
        self.assertNotIn('contact_info', public.data)
        self.assertNotIn('username', public.data)
        self.assertNotIn('email', public.data)
        self.assertNotIn('favorites', public.data)
        self.assertNotIn('reports', public.data)
        self.assertEqual([item['id'] for item in public.data['ads']], [published.id])
        self.assertIsNone(public.data['ads'][0].get('contact'))
