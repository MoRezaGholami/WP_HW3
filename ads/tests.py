from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from ads.models import Ad, Category, City
from ads.services import (
    can_view_ad,
    can_view_ad_image,
    count_active_ads,
    expiry_deadline,
    is_active_ad,
    is_publicly_visible,
    sync_ad_expiry,
)


class LifecycleServiceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username='owner',
            password='pass12345',
            display_name='Owner',
        )
        self.other = User.objects.create_user(
            username='other',
            password='pass12345',
            display_name='Other',
        )
        self.admin = User.objects.create_user(
            username='admin',
            password='pass12345',
            display_name='Admin',
            role=User.Role.ADMIN,
        )
        self.city = City.objects.create(name='تهران')
        self.category = Category.objects.create(name='وسایل نقلیه')
        self.now = timezone.now()

    def make_ad(self, **overrides):
        data = {
            'owner': self.owner,
            'category': self.category,
            'city': self.city,
            'title': 'دوچرخه',
            'description': 'دوچرخه کوهستان',
            'price': Decimal('1500000'),
            'neighborhood': 'ونک',
            'status': Ad.Status.PENDING,
        }
        data.update(overrides)
        return Ad.objects.create(**data)

    def test_pending_and_published_ads_count_as_active(self):
        self.make_ad(status=Ad.Status.PENDING)
        self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=10),
        )
        self.assertEqual(count_active_ads(self.owner, at=self.now), 2)

    def test_rejected_archived_and_expired_ads_are_not_active(self):
        self.make_ad(status=Ad.Status.REJECTED)
        self.make_ad(status=Ad.Status.ARCHIVED)
        self.make_ad(
            status=Ad.Status.EXPIRED,
            published_at=self.now - timedelta(days=31),
            expires_at=self.now - timedelta(days=1),
        )
        self.assertEqual(count_active_ads(self.owner, at=self.now), 0)

    def test_pending_ad_expires_when_deadline_passes(self):
        ad = self.make_ad(
            status=Ad.Status.PENDING,
            published_at=self.now - timedelta(days=30),
            expires_at=self.now - timedelta(seconds=1),
        )
        self.assertFalse(is_active_ad(ad, at=self.now))
        sync_ad_expiry(ad, at=self.now)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.EXPIRED)
        self.assertEqual(count_active_ads(self.owner, at=self.now), 0)

    def test_archived_ad_stays_archived_after_deadline(self):
        ad = self.make_ad(
            status=Ad.Status.ARCHIVED,
            published_at=self.now - timedelta(days=40),
            expires_at=self.now - timedelta(days=10),
        )
        sync_ad_expiry(ad, at=self.now)
        ad.refresh_from_db()
        self.assertEqual(ad.status, Ad.Status.ARCHIVED)

    def test_expiry_deadline_is_thirty_days_after_first_publish(self):
        published_at = self.now
        self.assertEqual(
            expiry_deadline(published_at),
            published_at + timedelta(days=30),
        )

    def test_pending_ad_visibility_matches_access_table(self):
        ad = self.make_ad(status=Ad.Status.PENDING)
        guest = None
        self.assertFalse(can_view_ad(guest, ad, at=self.now))
        self.assertFalse(can_view_ad_image(guest, ad, at=self.now))
        self.assertFalse(can_view_ad(self.other, ad, at=self.now))
        self.assertFalse(can_view_ad_image(self.other, ad, at=self.now))
        self.assertTrue(can_view_ad(self.owner, ad, at=self.now))
        self.assertTrue(can_view_ad_image(self.owner, ad, at=self.now))
        self.assertTrue(can_view_ad(self.admin, ad, at=self.now))
        self.assertTrue(can_view_ad_image(self.admin, ad, at=self.now))
        self.assertFalse(is_publicly_visible(ad, at=self.now))

    def test_published_ad_is_visible_to_guest_until_expiry(self):
        ad = self.make_ad(
            status=Ad.Status.PUBLISHED,
            published_at=self.now,
            expires_at=self.now + timedelta(days=5),
        )
        self.assertTrue(is_publicly_visible(ad, at=self.now))
        self.assertTrue(can_view_ad(None, ad, at=self.now))
        later = self.now + timedelta(days=6)
        self.assertFalse(is_publicly_visible(ad, at=later))
        self.assertFalse(can_view_ad(None, ad, at=later))
        self.assertTrue(can_view_ad(self.owner, ad, at=later))
