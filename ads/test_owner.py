from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
import tempfile

from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.models import Ad, AdImage, Category, City
from ads.services import count_active_ads
from ads.test_api import make_image


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class OwnerAdLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='StrongPass123')
        self.other = User.objects.create_user(username='other', password='StrongPass123')
        self.owner_token = AuthToken.issue_for_user(self.owner)
        self.other_token = AuthToken.issue_for_user(self.other)
        self.city = City.objects.create(name='تهران')
        self.category = Category.objects.create(name='دوچرخه')
        self.now = timezone.now()
        self.auth(self.owner_token)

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
            'latitude': Decimal('35.70'),
            'longitude': Decimal('51.40'),
            'status': Ad.Status.PENDING,
        }
        data.update(overrides)
        ad = Ad.objects.create(**data)
        uploaded = make_image()
        image = AdImage(ad=ad, size_bytes=uploaded.size, sort_order=0)
        image.image.save(uploaded.name, uploaded, save=True)
        return ad

    def publish(self, ad):
        ad.status = Ad.Status.PUBLISHED
        ad.published_at = self.now
        ad.expires_at = self.now + timedelta(days=10)
        ad.save()
        return ad

    def ad_payload(self):
        return {
            'title': 'new bike',
            'description': 'new listing',
            'category_id': self.category.id,
            'city_id': self.city.id,
            'price': '80',
            'neighborhood': 'Vanak',
            'images': [make_image()],
        }

    def test_my_ads_lists_every_status_and_rejection_reason(self):
        pending = self.make_ad(title='pending bike')
        rejected = self.make_ad(
            title='rejected bike',
            status=Ad.Status.REJECTED,
            rejection_reason='Photos do not match the description.',
        )
        archived = self.make_ad(title='archived bike', status=Ad.Status.ARCHIVED)
        response = self.client.get('/api/my-ads/')
        self.assertEqual(response.status_code, 200)
        by_id = {item['id']: item for item in response.data}
        self.assertEqual(set(by_id), {pending.id, rejected.id, archived.id})
        self.assertEqual(
            by_id[rejected.id]['rejection_reason'],
            'Photos do not match the description.',
        )
        self.assertNotIn('rejection_reason', by_id[pending.id])

    def test_owner_can_archive_pending_published_or_rejected_ads(self):
        pending = self.make_ad()
        response = self.client.post(f'/api/ads/{pending.id}/archive/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'archived')

        published = self.publish(self.make_ad(title='published bike'))
        self.assertEqual(
            self.client.post(f'/api/ads/{published.id}/archive/').status_code,
            200,
        )

        rejected = self.make_ad(status=Ad.Status.REJECTED)
        self.assertEqual(
            self.client.post(f'/api/ads/{rejected.id}/archive/').status_code,
            200,
        )

    def test_archived_and_expired_ads_cannot_be_edited_or_archived_again(self):
        archived = self.make_ad(status=Ad.Status.ARCHIVED)
        expired = self.make_ad(
            status=Ad.Status.EXPIRED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
        )
        self.assertEqual(
            self.client.patch(
                f'/api/ads/{archived.id}/',
                {'title': 'changed'},
                format='json',
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(f'/api/ads/{archived.id}/archive/').status_code,
            409,
        )
        self.assertEqual(
            self.client.patch(
                f'/api/ads/{expired.id}/',
                {'title': 'changed'},
                format='json',
            ).status_code,
            409,
        )
        archived.refresh_from_db()
        self.assertEqual(archived.title, 'bike for sale')
        self.assertEqual(archived.status, Ad.Status.ARCHIVED)

    def test_special_lasts_seven_days_and_repeat_request_keeps_deadline(self):
        ad = self.publish(self.make_ad())
        first = self.client.post(f'/api/ads/{ad.id}/special/')
        self.assertEqual(first.status_code, 200)
        ad.refresh_from_db()
        special_until = ad.special_until
        self.assertIsNotNone(special_until)
        self.assertAlmostEqual(
            (special_until - timezone.now()).total_seconds(),
            timedelta(days=7).total_seconds(),
            delta=5,
        )

        public = APIClient().get('/api/ads/')
        self.assertEqual(public.data['results'][0]['id'], ad.id)
        self.assertTrue(public.data['results'][0]['is_special'])

        second = self.client.post(f'/api/ads/{ad.id}/special/')
        self.assertEqual(second.status_code, 409)
        ad.refresh_from_db()
        self.assertEqual(ad.special_until, special_until)

    def test_special_ad_leaves_public_results_after_edit_and_keeps_remaining_time(self):
        ad = self.publish(self.make_ad())
        self.client.post(f'/api/ads/{ad.id}/special/')
        ad.refresh_from_db()
        special_until = ad.special_until

        edited = self.client.patch(
            f'/api/ads/{ad.id}/',
            {'price': '90'},
            format='json',
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.data['status'], 'pending')
        ad.refresh_from_db()
        self.assertEqual(ad.special_until, special_until)

        public = APIClient().get('/api/ads/')
        self.assertEqual(public.data['count'], 0)

        ad.status = Ad.Status.PUBLISHED
        ad.save(update_fields=['status'])
        public = APIClient().get('/api/ads/')
        self.assertEqual(public.data['results'][0]['id'], ad.id)
        self.assertTrue(public.data['results'][0]['is_special'])

    def test_expired_special_period_makes_ad_regular_again(self):
        ad = self.publish(self.make_ad())
        ad.special_until = self.now - timedelta(seconds=1)
        ad.save(update_fields=['special_until'])
        public = APIClient().get('/api/ads/')
        self.assertFalse(public.data['results'][0]['is_special'])

    def test_other_user_cannot_archive_or_specialize_someone_elses_published_ad(self):
        ad = self.publish(self.make_ad())
        self.auth(self.other_token)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/archive/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/ads/{ad.id}/special/').status_code, 403)

    def test_eleventh_active_ad_is_rejected_without_creating_a_record(self):
        for index in range(10):
            self.make_ad(title=f'active {index}')
        response = self.client.post('/api/ads/', self.ad_payload(), format='multipart')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Ad.objects.count(), 10)

    def test_editing_published_ad_is_allowed_at_the_active_limit(self):
        ads = [self.publish(self.make_ad(title=f'active {index}')) for index in range(10)]
        response = self.client.patch(
            f'/api/ads/{ads[0].id}/',
            {'price': '70'},
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'pending')
        self.assertEqual(count_active_ads(self.owner), 10)

    def test_resubmitting_rejected_ad_checks_the_active_limit(self):
        for index in range(10):
            self.make_ad(title=f'active {index}')
        rejected = self.make_ad(
            title='rejected bike',
            status=Ad.Status.REJECTED,
            rejection_reason='fix photos',
        )
        response = self.client.patch(
            f'/api/ads/{rejected.id}/',
            {'title': 'fixed bike'},
            format='json',
        )
        self.assertEqual(response.status_code, 409)
        rejected.refresh_from_db()
        self.assertEqual(rejected.status, Ad.Status.REJECTED)
        self.assertEqual(rejected.title, 'rejected bike')

    def test_archiving_an_active_ad_frees_a_slot(self):
        ads = [self.make_ad(title=f'active {index}') for index in range(10)]
        self.assertEqual(self.client.post(f'/api/ads/{ads[0].id}/archive/').status_code, 200)
        response = self.client.post('/api/ads/', self.ad_payload(), format='multipart')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(count_active_ads(self.owner), 10)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ConcurrentActiveAdLimitTests(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='owner', password='StrongPass123')
        self.token = AuthToken.issue_for_user(self.owner)
        self.city = City.objects.create(name='تهران')
        self.category = Category.objects.create(name='دوچرخه')
        for index in range(9):
            ad = Ad.objects.create(
                owner=self.owner,
                category=self.category,
                city=self.city,
                title=f'active {index}',
                description='used bike',
                price=Decimal('100'),
                neighborhood='Vanak',
                status=Ad.Status.PENDING,
            )
            uploaded = make_image()
            image = AdImage(ad=ad, size_bytes=uploaded.size, sort_order=0)
            image.image.save(uploaded.name, uploaded, save=True)

    def test_two_simultaneous_creates_accept_only_one_ad(self):
        def create_ad(suffix):
            connections.close_all()
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.token.key}')
            image = BytesIO()
            Image.new('RGB', (12, 12), color='red').save(image, format='JPEG')
            image.seek(0)
            from django.core.files.uploadedfile import SimpleUploadedFile

            response = client.post(
                '/api/ads/',
                {
                    'title': f'race {suffix}',
                    'description': 'concurrent listing',
                    'category_id': self.category.id,
                    'city_id': self.city.id,
                    'neighborhood': 'Vanak',
                    'images': [
                        SimpleUploadedFile(
                            f'bike-{suffix}.jpg',
                            image.read(),
                            content_type='image/jpeg',
                        )
                    ],
                },
                format='multipart',
            )
            connections.close_all()
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(create_ad, ['a', 'b']))

        self.assertEqual(sorted(statuses), [201, 409])
        self.assertEqual(count_active_ads(self.owner), 10)
        self.assertEqual(Ad.objects.filter(owner=self.owner).count(), 10)
