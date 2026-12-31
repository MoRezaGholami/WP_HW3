from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.models import Ad, Category, City


class AdSearchTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='StrongPass123')
        self.admin = User.objects.create_user(
            username='admin',
            password='StrongPass123',
            role=User.Role.ADMIN,
        )
        self.admin_token = AuthToken.issue_for_user(self.admin)
        self.tehran = City.objects.create(name='تهران')
        self.karaj = City.objects.create(name='کرج')
        self.bikes = Category.objects.create(name='دوچرخه')
        self.cars = Category.objects.create(name='خودرو')
        self.now = timezone.now()

    def make_ad(self, **overrides):
        data = {
            'owner': self.owner,
            'category': self.bikes,
            'city': self.tehran,
            'title': 'bike for sale',
            'description': 'used item',
            'price': Decimal('100'),
            'neighborhood': 'Vanak',
            'latitude': Decimal('35.70'),
            'longitude': Decimal('51.40'),
            'status': Ad.Status.PUBLISHED,
            'published_at': self.now,
            'expires_at': self.now + timedelta(days=10),
        }
        data.update(overrides)
        return Ad.objects.create(**data)

    def test_public_list_hides_pending_and_expired_ads(self):
        visible = self.make_ad(title='visible bike')
        self.make_ad(title='pending bike', status=Ad.Status.PENDING)
        self.make_ad(
            title='expired bike',
            expires_at=self.now - timedelta(minutes=1),
        )
        response = self.client.get('/api/ads/')
        self.assertEqual(response.status_code, 200)
        ids = [item['id'] for item in response.data['results']]
        self.assertEqual(ids, [visible.id])

    def test_search_city_and_min_price_can_be_combined(self):
        match = self.make_ad(title='bike urban', description='city bike', price=Decimal('50'))
        self.make_ad(title='bike cheap', description='kids bike', price=Decimal('5'))
        self.make_ad(title='car', description='sedan', category=self.cars, price=Decimal('80'))
        self.make_ad(title='bike karaj', description='road bike', city=self.karaj, price=Decimal('80'))
        response = self.client.get(
            '/api/ads/',
            {'search': 'bike', 'city': self.tehran.id, 'min_price': 10},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.data['results']], [match.id])

    def test_price_filter_excludes_negotiable_ads_and_rejects_inverted_range(self):
        priced = self.make_ad(price=Decimal('40'))
        self.make_ad(title='negotiable bike', price=None)
        filtered = self.client.get('/api/ads/', {'min_price': 10})
        inverted = self.client.get('/api/ads/', {'min_price': 50, 'max_price': 10})
        self.assertEqual([item['id'] for item in filtered.data['results']], [priced.id])
        self.assertEqual(inverted.status_code, 400)

    def test_special_ads_come_before_regular_ads(self):
        regular = self.make_ad(title='regular bike')
        special = self.make_ad(
            title='special bike',
            special_until=self.now + timedelta(days=2),
        )
        response = self.client.get('/api/ads/')
        ids = [item['id'] for item in response.data['results']]
        self.assertEqual(ids[0], special.id)
        self.assertEqual(ids[1], regular.id)
        self.assertTrue(response.data['results'][0]['is_special'])

    def test_price_ordering_puts_negotiable_ads_last(self):
        cheap = self.make_ad(title='cheap', price=Decimal('10'))
        expensive = self.make_ad(title='expensive', price=Decimal('90'))
        negotiable = self.make_ad(title='negotiable', price=None)
        asc = self.client.get('/api/ads/', {'ordering': 'price_asc'})
        desc = self.client.get('/api/ads/', {'ordering': 'price_desc'})
        self.assertEqual(
            [item['id'] for item in asc.data['results']],
            [cheap.id, expensive.id, negotiable.id],
        )
        self.assertEqual(
            [item['id'] for item in desc.data['results']],
            [expensive.id, cheap.id, negotiable.id],
        )

    def test_pagination_happens_after_filtering(self):
        ads = [self.make_ad(title=f'bike {index}') for index in range(3)]
        response = self.client.get('/api/ads/', {'page': 2, 'page_size': 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 3)
        self.assertEqual(len(response.data['results']), 1)
        self.assertEqual(response.data['results'][0]['id'], ads[0].id)

    def test_nearby_search_returns_only_ads_within_radius(self):
        near = self.make_ad(
            title='near bike',
            description='close bike',
            latitude=Decimal('35.71'),
            longitude=Decimal('51.40'),
        )
        self.make_ad(
            title='far bike',
            description='distant bike',
            latitude=Decimal('35.90'),
            longitude=Decimal('51.40'),
        )
        self.make_ad(title='no coords', description='unknown location bike', latitude=None, longitude=None)
        response = self.client.get(
            '/api/ads/',
            {'search': 'bike', 'lat': '35.70', 'lon': '51.40', 'radius_km': 5},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.data['results']], [near.id])
        self.assertIn('distance_km', response.data['results'][0])

    def test_incomplete_or_invalid_nearby_params_return_400(self):
        missing = self.client.get('/api/ads/', {'lat': '35.70', 'radius_km': 5})
        small_radius = self.client.get(
            '/api/ads/',
            {'lat': '35.70', 'lon': '51.40', 'radius_km': 0.5},
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(small_radius.status_code, 400)

    def test_status_filter_is_admin_only(self):
        pending = self.make_ad(title='pending bike', status=Ad.Status.PENDING)
        guest = self.client.get('/api/ads/', {'status': 'pending'})
        self.assertEqual(guest.status_code, 403)

        user_token = AuthToken.issue_for_user(self.owner)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {user_token.key}')
        regular_user = self.client.get('/api/ads/', {'status': 'pending'})
        self.assertEqual(regular_user.status_code, 403)

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.admin_token.key}')
        admin = self.client.get('/api/ads/', {'status': 'pending'})
        self.assertEqual(admin.status_code, 200)
        self.assertEqual([item['id'] for item in admin.data['results']], [pending.id])

    def test_ads_without_coordinates_remain_in_unscoped_list(self):
        with_coords = self.make_ad(title='mapped')
        without_coords = self.make_ad(title='unmapped', latitude=None, longitude=None)
        response = self.client.get('/api/ads/')
        ids = {item['id'] for item in response.data['results']}
        self.assertEqual(ids, {with_coords.id, without_coords.id})
