from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ads.exceptions import Conflict
from ads.images import validate_image_set
from ads.models import Ad, AdImage, Category, City
from ads.query import build_ad_list
from ads.serializers import (
    AdDetailSerializer,
    AdListSerializer,
    AdWriteSerializer,
    CategorySerializer,
    CitySerializer,
    MyAdSerializer,
)
from accounts.permissions import IsAdminRole
from ads.services import (
    SPECIAL_DURATION,
    assert_active_ad_capacity,
    can_view_ad,
    can_view_ad_image,
    deny_ad,
    is_publicly_visible,
    is_special_active,
    publish_ad,
    renew_ad,
    sync_ad_expiry,
    sync_due_expiries,
    sync_owner_ad_expiries,
)

REVIEW_FIELDS = {
    'title',
    'description',
    'category_id',
    'city_id',
    'price',
    'neighborhood',
    'latitude',
    'longitude',
}


def serialize_ad(ad, request):
    return AdDetailSerializer(ad, context={'request': request}).data


def get_ad_or_404(ad_id):
    return get_object_or_404(
        Ad.objects.select_related('category', 'city', 'owner').prefetch_related('images'),
        pk=ad_id,
    )


def visible_ad_or_404(request, ad_id):
    ad = get_ad_or_404(ad_id)
    sync_due_expiries()
    ad.refresh_from_db()
    sync_ad_expiry(ad)
    if not can_view_ad(request.user, ad):
        raise Http404
    return ad


def parse_remove_image_ids(data):
    if hasattr(data, 'getlist'):
        values = data.getlist('remove_image_ids')
        if len(values) == 1 and ',' in str(values[0]):
            values = [item.strip() for item in str(values[0]).split(',') if item.strip()]
    else:
        values = data.get('remove_image_ids') or []
        if isinstance(values, str):
            values = [item.strip() for item in values.split(',') if item.strip()]
    try:
        return [int(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise ValidationError({'remove_image_ids': ['Image ids must be integers.']}) from exc


def save_ad_images(ad, files, start_order=0):
    saved = []
    try:
        for offset, uploaded in enumerate(files):
            image = AdImage(
                ad=ad,
                size_bytes=uploaded.size,
                sort_order=start_order + offset,
            )
            image.image.save(uploaded.name, uploaded, save=True)
            saved.append(image)
    except Exception:
        for image in saved:
            image.image.delete(save=False)
            image.delete()
        raise
    return saved


class CityListView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['lookups'],
        summary='List cities',
        responses={200: CitySerializer(many=True)},
    )
    def get(self, request):
        return Response(CitySerializer(City.objects.all(), many=True).data)


class CategoryListView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['lookups'],
        summary='List categories',
        responses={200: CategorySerializer(many=True)},
    )
    def get(self, request):
        return Response(CategorySerializer(Category.objects.all(), many=True).data)


class AdListCreateView(APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsAuthenticated()]

    @extend_schema(
        tags=['ads'],
        summary='List, search, filter, and sort ads',
        parameters=[
            OpenApiParameter('search', str, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Title search', value='bike'),
            ]),
            OpenApiParameter('category', int, OpenApiParameter.QUERY),
            OpenApiParameter('city', int, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Tehran city id', value=1),
            ]),
            OpenApiParameter('min_price', str, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Minimum price', value='10'),
            ]),
            OpenApiParameter('max_price', str, OpenApiParameter.QUERY),
            OpenApiParameter('lat', str, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Origin latitude', value='35.70'),
            ]),
            OpenApiParameter('lon', str, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Origin longitude', value='51.40'),
            ]),
            OpenApiParameter('radius_km', str, OpenApiParameter.QUERY, examples=[
                OpenApiExample('Five kilometer radius', value='5'),
            ]),
            OpenApiParameter(
                'ordering',
                str,
                OpenApiParameter.QUERY,
                description='newest, price_asc, or price_desc. Negotiable ads are last in price ordering.',
            ),
            OpenApiParameter('status', str, OpenApiParameter.QUERY),
            OpenApiParameter('page', int, OpenApiParameter.QUERY),
            OpenApiParameter('page_size', int, OpenApiParameter.QUERY),
        ],
        responses={200: dict, 400: dict, 403: dict},
        examples=[
            OpenApiExample(
                'Published ad list',
                value={
                    'count': 1,
                    'page': 1,
                    'page_size': 10,
                    'results': [
                        {
                            'id': 12,
                            'owner_id': 3,
                            'title': 'bike for sale',
                            'category': {'id': 1, 'name': 'Vehicles', 'parent_id': None},
                            'city': {'id': 1, 'name': 'Tehran'},
                            'price': '50',
                            'neighborhood': 'Vanak',
                            'latitude': '35.70',
                            'longitude': '51.40',
                            'status': 'published',
                            'is_special': True,
                            'thumbnail': 'http://127.0.0.1:8000/api/ads/12/images/4/',
                            'created_at': '2026-12-31T12:00:00+03:30',
                        }
                    ],
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Nearby search result',
                value={
                    'count': 1,
                    'page': 1,
                    'page_size': 10,
                    'results': [
                        {
                            'id': 12,
                            'owner_id': 3,
                            'title': 'bike for sale',
                            'category': {'id': 1, 'name': 'Vehicles', 'parent_id': None},
                            'city': {'id': 1, 'name': 'Tehran'},
                            'price': '50',
                            'neighborhood': 'Vanak',
                            'latitude': '35.71',
                            'longitude': '51.40',
                            'status': 'published',
                            'is_special': False,
                            'distance_km': 1.11,
                            'thumbnail': None,
                            'created_at': '2026-12-31T12:00:00+03:30',
                        }
                    ],
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Invalid nearby search',
                value={'detail': 'lat, lon, and radius_km must be sent together.'},
                response_only=True,
                status_codes=['400'],
            ),
            OpenApiExample(
                'Status filter forbidden',
                value={'detail': 'Only admins can filter ads by status.'},
                response_only=True,
                status_codes=['403'],
            ),
        ],
        description=(
            'Public list shows published, unexpired ads. '
            'Example queries: search=bike&city=1&min_price=10 and '
            'search=bike&lat=35.70&lon=51.40&radius_km=5. '
            'Special ads appear first. Price filters exclude negotiable ads; '
            'in price_asc and price_desc those ads are listed last. '
            'Nearby search requires lat, lon, and radius_km together. '
            'Only admins may send status.'
        ),
    )
    def get(self, request):
        payload = build_ad_list(request)
        results = AdListSerializer(
            payload['results'],
            many=True,
            context={'request': request},
        ).data
        return Response(
            {
                'count': payload['count'],
                'page': payload['page'],
                'page_size': payload['page_size'],
                'results': results,
            }
        )

    @extend_schema(
        tags=['ads'],
        summary='Create an ad with images',
        request={
            'multipart/form-data': {
                'type': 'object',
                'properties': {
                    'title': {'type': 'string'},
                    'description': {'type': 'string'},
                    'category_id': {'type': 'integer'},
                    'city_id': {'type': 'integer'},
                    'price': {'type': 'string'},
                    'neighborhood': {'type': 'string'},
                    'latitude': {'type': 'string'},
                    'longitude': {'type': 'string'},
                    'show_contact': {'type': 'boolean'},
                    'contact_info': {'type': 'string'},
                    'images': {
                        'type': 'array',
                        'items': {'type': 'string', 'format': 'binary'},
                    },
                },
                'required': [
                    'title',
                    'description',
                    'category_id',
                    'city_id',
                    'neighborhood',
                    'images',
                ],
            }
        },
        responses={201: AdDetailSerializer, 400: dict, 401: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Invalid create without title',
                value={'title': '', 'description': 'bike', 'neighborhood': 'Vanak'},
                request_only=True,
            ),
            OpenApiExample(
                'Active ad limit reached',
                value={'detail': 'Active ad limit of 10 has been reached.'},
                response_only=True,
                status_codes=['409'],
            ),
        ],
        description=(
            'Creates a pending ad. Each ad needs 1 to 10 JPEG/PNG/WebP images. '
            'Each image and the total image size of an ad must be at most 200000000 bytes. '
            'A user may have at most 10 active ads.'
        ),
    )
    def post(self, request):
        serializer = AdWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        files = request.FILES.getlist('images')
        validate_image_set(files)

        stored_images = []
        try:
            with transaction.atomic():
                assert_active_ad_capacity(request.user)
                data = serializer.validated_data
                ad = Ad.objects.create(
                    owner=request.user,
                    title=data['title'],
                    description=data['description'],
                    category_id=data['category_id'],
                    city_id=data['city_id'],
                    price=data.get('price'),
                    neighborhood=data['neighborhood'],
                    latitude=data.get('latitude'),
                    longitude=data.get('longitude'),
                    show_contact=data.get('show_contact', False),
                    contact_info=data.get('contact_info', ''),
                    status=Ad.Status.PENDING,
                )
                stored_images = save_ad_images(ad, files)
        except Exception:
            for image in stored_images:
                image.image.delete(save=False)
            raise

        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request), status=status.HTTP_201_CREATED)


class AdDetailView(APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsAuthenticated()]

    @extend_schema(
        tags=['ads'],
        summary='Retrieve ad details',
        responses={200: AdDetailSerializer, 404: dict},
    )
    def get(self, request, ad_id):
        ad = visible_ad_or_404(request, ad_id)
        return Response(serialize_ad(ad, request))

    @extend_schema(
        tags=['ads'],
        summary='Update an owned ad',
        parameters=[
            OpenApiParameter(
                name='remove_image_ids',
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
            )
        ],
        responses={200: AdDetailSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
    )
    def patch(self, request, ad_id):
        ad = get_ad_or_404(ad_id)
        sync_ad_expiry(ad)
        if ad.owner_id != request.user.id:
            if can_view_ad(request.user, ad):
                raise PermissionDenied('Only the ad owner can edit this ad.')
            raise Http404
        if ad.status in {Ad.Status.ARCHIVED, Ad.Status.EXPIRED}:
            raise Conflict('Archived or expired ads cannot be edited.')

        serializer = AdWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        files = request.FILES.getlist('images')
        remove_ids = parse_remove_image_ids(request.data)
        if not remove_ids and request.query_params.get('remove_image_ids'):
            remove_ids = parse_remove_image_ids(request.query_params)

        current_images = list(ad.images.all())
        current_ids = {image.id for image in current_images}
        if any(image_id not in current_ids for image_id in remove_ids):
            raise ValidationError({'remove_image_ids': ['Unknown image id for this ad.']})

        remaining = [image for image in current_images if image.id not in remove_ids]
        validate_image_set(files, existing_sizes=[image.size_bytes for image in remaining])

        data = serializer.validated_data
        review_changed = any(field in data for field in REVIEW_FIELDS) or bool(files) or bool(remove_ids)
        stored_images = []
        removed_files = []

        try:
            with transaction.atomic():
                if ad.status == Ad.Status.REJECTED:
                    assert_active_ad_capacity(request.user)
                for field in (
                    'title',
                    'description',
                    'price',
                    'neighborhood',
                    'latitude',
                    'longitude',
                    'show_contact',
                    'contact_info',
                ):
                    if field in data:
                        setattr(ad, field, data[field])
                if 'category_id' in data:
                    ad.category_id = data['category_id']
                if 'city_id' in data:
                    ad.city_id = data['city_id']

                for image in current_images:
                    if image.id in remove_ids:
                        removed_files.append(image.image)
                        image.delete()

                start_order = 0
                if remaining:
                    start_order = max(image.sort_order for image in remaining) + 1
                stored_images = save_ad_images(ad, files, start_order=start_order)

                if ad.status == Ad.Status.REJECTED:
                    ad.status = Ad.Status.PENDING
                    ad.rejection_reason = ''
                elif ad.status == Ad.Status.PUBLISHED and review_changed:
                    ad.status = Ad.Status.PENDING

                ad.save()
        except Exception:
            for image in stored_images:
                image.image.delete(save=False)
            raise

        for stored in removed_files:
            stored.delete(save=False)

        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))

    @extend_schema(
        tags=['ads'],
        summary='Delete an ad',
        responses={204: None, 403: dict, 404: dict},
    )
    def delete(self, request, ad_id):
        ad = get_ad_or_404(ad_id)
        sync_ad_expiry(ad)
        is_owner = ad.owner_id == request.user.id
        is_admin = getattr(request.user, 'is_admin', False)
        if not (is_owner or is_admin):
            if can_view_ad(request.user, ad):
                raise PermissionDenied('Only the owner or an admin can delete this ad.')
            raise Http404

        image_files = [image.image for image in ad.images.all()]
        ad.delete()
        for stored in image_files:
            stored.delete(save=False)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdImageFileView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['ads'],
        summary='Download an ad image',
        responses={200: bytes, 404: dict},
    )
    def get(self, request, ad_id, image_id):
        ad = get_ad_or_404(ad_id)
        sync_ad_expiry(ad)
        if not can_view_ad_image(request.user, ad):
            raise Http404
        image = get_object_or_404(AdImage, pk=image_id, ad=ad)
        content_type = {
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png',
            '.webp': 'image/webp',
        }.get(
            image.image.name[image.image.name.rfind('.'):].lower(),
            'application/octet-stream',
        )
        return FileResponse(image.image.open('rb'), content_type=content_type)


def owned_ad_or_error(request, ad_id):
    ad = get_ad_or_404(ad_id)
    sync_ad_expiry(ad)
    if ad.owner_id != request.user.id:
        if can_view_ad(request.user, ad):
            raise PermissionDenied('Only the ad owner can change this ad.')
        raise Http404
    return ad


class MyAdsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['ads'],
        summary='List the current user ads in every status',
        responses={200: MyAdSerializer(many=True), 401: dict},
        examples=[
            OpenApiExample(
                'Owner ads including a rejected ad',
                value=[
                    {
                        'id': 8,
                        'owner_id': 3,
                        'title': 'bike for sale',
                        'category': {'id': 1, 'name': 'Vehicles', 'parent_id': None},
                        'city': {'id': 1, 'name': 'Tehran'},
                        'price': '50',
                        'neighborhood': 'Vanak',
                        'latitude': '35.70',
                        'longitude': '51.40',
                        'status': 'rejected',
                        'is_special': False,
                        'thumbnail': None,
                        'created_at': '2026-12-31T12:00:00+03:30',
                        'rejection_reason': 'Photos do not match the description.',
                        'special_until': None,
                        'expires_at': None,
                    }
                ],
                response_only=True,
                status_codes=['200'],
            )
        ],
    )
    def get(self, request):
        sync_owner_ad_expiries(request.user)
        ads = (
            Ad.objects.filter(owner=request.user)
            .select_related('category', 'city', 'owner')
            .prefetch_related('images')
        )
        return Response(MyAdSerializer(ads, many=True, context={'request': request}).data)


class AdArchiveView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['ads'],
        summary='Archive an owned ad',
        responses={200: AdDetailSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Archived ad',
                value={'id': 8, 'status': 'archived', 'title': 'bike for sale'},
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Archive not allowed',
                value={'detail': 'Only pending, published, or rejected ads can be archived.'},
                response_only=True,
                status_codes=['409'],
            ),
        ],
    )
    def post(self, request, ad_id):
        ad = owned_ad_or_error(request, ad_id)
        if ad.status not in {Ad.Status.PENDING, Ad.Status.PUBLISHED, Ad.Status.REJECTED}:
            raise Conflict('Only pending, published, or rejected ads can be archived.')
        ad.status = Ad.Status.ARCHIVED
        ad.save(update_fields=['status', 'updated_at'])
        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))


class AdSpecialView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['ads'],
        summary='Promote a published ad to special for 7 days',
        responses={200: AdDetailSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Special ad',
                value={
                    'id': 8,
                    'status': 'published',
                    'special_until': '2027-01-07T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Special already active',
                value={'detail': 'This ad is already special.'},
                response_only=True,
                status_codes=['409'],
            ),
        ],
    )
    def post(self, request, ad_id):
        ad = owned_ad_or_error(request, ad_id)
        if not is_publicly_visible(ad):
            raise Conflict('Only a published, unexpired ad can be made special.')
        if is_special_active(ad):
            raise Conflict('This ad is already special.')
        ad.special_until = timezone.now() + SPECIAL_DURATION
        ad.save(update_fields=['special_until', 'updated_at'])
        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))


class AdRenewView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['ads'],
        summary='Renew an expired owned ad',
        responses={200: AdDetailSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Renewed ad',
                value={
                    'id': 8,
                    'status': 'pending',
                    'published_at': None,
                    'expires_at': None,
                    'special_until': '2027-01-07T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Renew not allowed',
                value={'detail': 'Only expired ads can be renewed.'},
                response_only=True,
                status_codes=['409'],
            ),
            OpenApiExample(
                'Active ad limit reached',
                value={'detail': 'Active ad limit of 10 has been reached.'},
                response_only=True,
                status_codes=['409'],
            ),
        ],
        description=(
            'Only the owner can renew an expired ad. Renewal checks the active-ad cap, '
            'returns the ad to pending review, and clears the previous expiry. '
            'The previous special_until value is left unchanged.'
        ),
    )
    def post(self, request, ad_id):
        ad = owned_ad_or_error(request, ad_id)
        with transaction.atomic():
            ad = get_ad_or_404(ad_id)
            sync_ad_expiry(ad)
            if ad.status != Ad.Status.EXPIRED:
                raise Conflict('Only expired ads can be renewed.')
            assert_active_ad_capacity(request.user)
            renew_ad(ad)
        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))


def pending_ad_or_conflict(ad_id):
    ad = get_ad_or_404(ad_id)
    sync_ad_expiry(ad)
    if ad.status != Ad.Status.PENDING:
        raise Conflict('Only pending ads can be accepted or denied.')
    return ad


class AdAcceptView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    @extend_schema(
        tags=['moderation'],
        summary='Accept a pending ad',
        responses={200: AdDetailSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Accepted ad',
                value={
                    'id': 8,
                    'status': 'published',
                    'published_at': '2026-12-31T12:00:00+03:30',
                    'expires_at': '2027-01-30T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Accept not allowed',
                value={'detail': 'Only pending ads can be accepted or denied.'},
                response_only=True,
                status_codes=['409'],
            ),
        ],
    )
    def post(self, request, ad_id):
        ad = pending_ad_or_conflict(ad_id)
        publish_ad(ad)
        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))


class AdDenyView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    @extend_schema(
        tags=['moderation'],
        summary='Deny a pending ad with a reason',
        request={
            'application/json': {
                'type': 'object',
                'properties': {'reason': {'type': 'string'}},
                'required': ['reason'],
            }
        },
        responses={200: AdDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Valid denial',
                value={'reason': 'Photos do not match the description.'},
                request_only=True,
            ),
            OpenApiExample(
                'Denied ad',
                value={
                    'id': 8,
                    'status': 'rejected',
                    'rejection_reason': 'Photos do not match the description.',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Empty denial reason',
                value={'reason': ''},
                request_only=True,
            ),
            OpenApiExample(
                'Empty reason error',
                value={'reason': ['Rejection reason cannot be empty.']},
                response_only=True,
                status_codes=['400'],
            ),
        ],
    )
    def post(self, request, ad_id):
        reason = request.data.get('reason', '')
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError({'reason': ['Rejection reason cannot be empty.']})
        ad = pending_ad_or_conflict(ad_id)
        deny_ad(ad, reason.strip())
        ad = get_ad_or_404(ad.pk)
        return Response(serialize_ad(ad, request))

