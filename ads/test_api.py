from io import BytesIO

import tempfile

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from accounts.models import AuthToken, User
from ads.images import MAX_IMAGE_BYTES, inspect_uploaded_image
from ads.models import Ad, AdImage, Category, City, Favorite, Report


def make_image(name='bike.jpg', fmt='JPEG', size=(12, 12), color='red'):
    buffer = BytesIO()
    Image.new('RGB', size, color=color).save(buffer, format=fmt)
    buffer.seek(0)
    content_types = {
        'JPEG': 'image/jpeg',
        'PNG': 'image/png',
        'WEBP': 'image/webp',
        'GIF': 'image/gif',
    }
    return SimpleUploadedFile(name, buffer.read(), content_type=content_types[fmt])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class AdAPITests(TestCase):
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

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.key}')

    def ad_payload(self, **overrides):
        data = {
            'title': 'دوچرخه کوهستان',
            'description': 'در حد نو',
            'category_id': self.category.id,
            'city_id': self.city.id,
            'price': '2500000',
            'neighborhood': 'ونک',
            'latitude': '35.7578',
            'longitude': '51.4099',
            'images': [make_image()],
        }
        data.update(overrides)
        return data

    def create_ad(self, **overrides):
        self.auth(self.owner_token)
        response = self.client.post('/api/ads/', self.ad_payload(**overrides), format='multipart')
        self.assertEqual(response.status_code, 201, response.data)
        return response

    def test_create_ad_returns_201_and_pending_status(self):
        response = self.create_ad()
        self.assertEqual(response.data['status'], 'pending')
        self.assertEqual(response.data['owner_id'], self.owner.id)
        self.assertEqual(response.data['latitude'], '35.76')
        self.assertEqual(response.data['longitude'], '51.41')
        self.assertEqual(len(response.data['images']), 1)
        self.assertIsNone(response.data['contact'])

    def test_create_rejects_missing_images_and_negative_price(self):
        self.auth(self.owner_token)
        no_image = self.client.post(
            '/api/ads/',
            self.ad_payload(images=[]),
            format='multipart',
        )
        negative = self.client.post(
            '/api/ads/',
            self.ad_payload(price='-10'),
            format='multipart',
        )
        self.assertEqual(no_image.status_code, 400)
        self.assertEqual(negative.status_code, 400)
        self.assertEqual(Ad.objects.count(), 0)

    def test_create_rejects_invalid_image_and_leaves_no_record(self):
        self.auth(self.owner_token)
        gif = make_image(name='bike.gif', fmt='GIF')
        response = self.client.post(
            '/api/ads/',
            self.ad_payload(images=[gif]),
            format='multipart',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Ad.objects.count(), 0)
        self.assertEqual(AdImage.objects.count(), 0)

    def test_create_requires_both_coordinates(self):
        self.auth(self.owner_token)
        payload = self.ad_payload()
        payload.pop('longitude')
        response = self.client.post('/api/ads/', payload, format='multipart')
        self.assertEqual(response.status_code, 400)

    def test_pending_ad_hidden_from_guest_and_other_user(self):
        ad_id = self.create_ad().data['id']
        image_url = f'/api/ads/{ad_id}/images/{AdImage.objects.get().id}/'

        self.client.credentials()
        guest_detail = self.client.get(f'/api/ads/{ad_id}/')
        guest_image = self.client.get(image_url)
        self.auth(self.other_token)
        other_detail = self.client.get(f'/api/ads/{ad_id}/')
        other_image = self.client.get(image_url)

        self.assertEqual(guest_detail.status_code, 404)
        self.assertEqual(guest_image.status_code, 404)
        self.assertEqual(other_detail.status_code, 404)
        self.assertEqual(other_image.status_code, 404)

        self.auth(self.owner_token)
        self.assertEqual(self.client.get(f'/api/ads/{ad_id}/').status_code, 200)
        self.assertEqual(self.client.get(image_url).status_code, 200)
        self.auth(self.admin_token)
        self.assertEqual(self.client.get(f'/api/ads/{ad_id}/').status_code, 200)
        self.assertEqual(self.client.get(image_url).status_code, 200)

    def test_published_ad_is_public_until_owner_changes_price(self):
        ad_id = self.create_ad().data['id']
        ad = Ad.objects.get(pk=ad_id)
        ad.status = Ad.Status.PUBLISHED
        ad.save(update_fields=['status'])

        self.client.credentials()
        self.assertEqual(self.client.get(f'/api/ads/{ad_id}/').status_code, 200)

        self.auth(self.owner_token)
        edited = self.client.patch(
            f'/api/ads/{ad_id}/',
            {'price': '2000000'},
            format='json',
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.data['status'], 'pending')

        self.client.credentials()
        self.assertEqual(self.client.get(f'/api/ads/{ad_id}/').status_code, 404)
        image_id = AdImage.objects.get(ad_id=ad_id).id
        self.assertEqual(
            self.client.get(f'/api/ads/{ad_id}/images/{image_id}/').status_code,
            404,
        )

    def test_other_user_cannot_edit_someone_elses_ad(self):
        ad_id = self.create_ad().data['id']
        Ad.objects.filter(pk=ad_id).update(status=Ad.Status.PUBLISHED)
        self.auth(self.other_token)
        response = self.client.patch(
            f'/api/ads/{ad_id}/',
            {'title': 'عنوان جعلی'},
            format='json',
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Ad.objects.get(pk=ad_id).title, 'دوچرخه کوهستان')

    def test_delete_removes_images_reports_and_favorites(self):
        ad_id = self.create_ad().data['id']
        ad = Ad.objects.get(pk=ad_id)
        Report.objects.create(ad=ad, reporter=self.other, reason='spam')
        Favorite.objects.create(ad=ad, user=self.other)
        image_name = ad.images.get().image.name

        self.auth(self.owner_token)
        response = self.client.delete(f'/api/ads/{ad_id}/')
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Ad.objects.filter(pk=ad_id).exists())
        self.assertFalse(AdImage.objects.filter(ad_id=ad_id).exists())
        self.assertFalse(Report.objects.filter(ad_id=ad_id).exists())
        self.assertFalse(Favorite.objects.filter(ad_id=ad_id).exists())
        self.assertFalse(default_storage.exists(image_name))

    def test_cities_and_categories_are_public(self):
        self.client.credentials()
        cities = self.client.get('/api/cities/')
        categories = self.client.get('/api/categories/')
        self.assertEqual(cities.status_code, 200)
        self.assertEqual(categories.status_code, 200)
        self.assertGreaterEqual(len(cities.data), 1)
        self.assertGreaterEqual(len(categories.data), 1)

    def test_contact_is_returned_only_with_owner_consent(self):
        response = self.create_ad(show_contact=True, contact_info='09120000000')
        self.assertEqual(response.data['contact'], '09120000000')

    def test_image_size_limit_is_checked_on_real_bytes(self):
        uploaded = make_image()
        uploaded.size = MAX_IMAGE_BYTES + 1
        with self.assertRaises(ValidationError):
            inspect_uploaded_image(uploaded)
