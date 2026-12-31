from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsAdminRole
from accounts.serializers import PublicUserSerializer
from ads.exceptions import Conflict
from ads.models import Ad, Favorite, Report
from ads.query import public_ads_q
from ads.serializers import (
    AdListSerializer,
    ReportCreateSerializer,
    ReportSerializer,
    ReportUpdateSerializer,
)
from ads.services import is_publicly_visible, sync_ad_expiry, sync_due_expiries


def existing_ad_or_404(ad_id):
    ad = get_object_or_404(Ad, pk=ad_id)
    sync_ad_expiry(ad)
    return ad


class AdReportCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['reports'],
        summary='Report another user published ad',
        request=ReportCreateSerializer,
        responses={201: ReportSerializer, 400: dict, 401: dict, 404: dict, 409: dict},
        examples=[
            OpenApiExample(
                'Valid report',
                value={'reason': 'spam', 'description': 'Duplicate listing'},
                request_only=True,
            ),
            OpenApiExample(
                'Created report',
                value={
                    'id': 4,
                    'ad_id': 12,
                    'reporter_id': 3,
                    'reason': 'spam',
                    'description': 'Duplicate listing',
                    'status': 'open',
                    'created_at': '2026-12-31T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['201'],
            ),
            OpenApiExample(
                'Empty report reason',
                value={'reason': ''},
                request_only=True,
            ),
        ],
    )
    def post(self, request, ad_id):
        ad = existing_ad_or_404(ad_id)
        if not is_publicly_visible(ad):
            raise Http404
        if ad.owner_id == request.user.id:
            raise ValidationError({'detail': 'You cannot report your own ad.'})

        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                report = Report.objects.create(
                    ad=ad,
                    reporter=request.user,
                    reason=serializer.validated_data['reason'],
                    description=serializer.validated_data.get('description', ''),
                )
        except IntegrityError as exc:
            raise Conflict('You have already reported this ad.') from exc
        return Response(ReportSerializer(report).data, status=status.HTTP_201_CREATED)


class ReportListView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    @extend_schema(
        tags=['reports'],
        summary='List and filter ad reports',
        parameters=[
            OpenApiParameter('status', str, OpenApiParameter.QUERY),
            OpenApiParameter('ad_id', int, OpenApiParameter.QUERY),
        ],
        responses={200: ReportSerializer(many=True), 400: dict, 401: dict, 403: dict},
        examples=[
            OpenApiExample(
                'Open reports',
                value=[
                    {
                        'id': 4,
                        'ad_id': 12,
                        'reporter_id': 3,
                        'reason': 'spam',
                        'description': 'Duplicate listing',
                        'status': 'open',
                        'created_at': '2026-12-31T12:00:00+03:30',
                    }
                ],
                response_only=True,
                status_codes=['200'],
            )
        ],
    )
    def get(self, request):
        queryset = Report.objects.all()
        status_param = request.query_params.get('status')
        if status_param not in (None, ''):
            if status_param not in {choice for choice, _ in Report.Status.choices}:
                raise ValidationError({'status': ['Unknown report status.']})
            queryset = queryset.filter(status=status_param)
        ad_id = request.query_params.get('ad_id')
        if ad_id not in (None, ''):
            try:
                queryset = queryset.filter(ad_id=int(ad_id))
            except (TypeError, ValueError) as exc:
                raise ValidationError({'ad_id': ['ad_id must be an integer.']}) from exc
        return Response(ReportSerializer(queryset, many=True).data)


class ReportDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    @extend_schema(
        tags=['reports'],
        summary='Mark a report as reviewed',
        request=ReportUpdateSerializer,
        responses={200: ReportSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        examples=[
            OpenApiExample(
                'Mark reviewed',
                value={'status': 'reviewed'},
                request_only=True,
            ),
            OpenApiExample(
                'Reviewed report',
                value={
                    'id': 4,
                    'ad_id': 12,
                    'reporter_id': 3,
                    'reason': 'spam',
                    'description': 'Duplicate listing',
                    'status': 'reviewed',
                    'created_at': '2026-12-31T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Invalid report status',
                value={'status': 'closed'},
                request_only=True,
            ),
        ],
    )
    def patch(self, request, report_id):
        report = get_object_or_404(Report, pk=report_id)
        serializer = ReportUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report.status = serializer.validated_data['status']
        report.save(update_fields=['status'])
        return Response(ReportSerializer(report).data)


class AdFavoriteView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['favorites'],
        summary='Add a published ad to favorites',
        responses={200: dict, 201: dict, 401: dict, 404: dict},
        examples=[
            OpenApiExample(
                'Favorite created',
                value={'ad_id': 12, 'favorited': True},
                response_only=True,
                status_codes=['201'],
            ),
            OpenApiExample(
                'Favorite already exists',
                value={'ad_id': 12, 'favorited': True},
                response_only=True,
                status_codes=['200'],
            ),
        ],
    )
    def post(self, request, ad_id):
        ad = existing_ad_or_404(ad_id)
        if not is_publicly_visible(ad):
            raise Http404
        favorite, created = Favorite.objects.get_or_create(user=request.user, ad=ad)
        return Response(
            {'id': favorite.id, 'ad_id': ad.id, 'favorited': True},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(
        tags=['favorites'],
        summary='Remove an ad from favorites',
        responses={204: None, 401: dict, 404: dict},
    )
    def delete(self, request, ad_id):
        existing_ad_or_404(ad_id)
        deleted, _ = Favorite.objects.filter(user=request.user, ad_id=ad_id).delete()
        if not deleted:
            raise Http404
        return Response(status=status.HTTP_204_NO_CONTENT)


class FavoriteListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['favorites'],
        summary='List the current user favorite ads',
        responses={200: AdListSerializer(many=True), 401: dict},
        examples=[
            OpenApiExample(
                'Favorite ads',
                value=[
                    {
                        'id': 12,
                        'owner_id': 4,
                        'title': 'bike for sale',
                        'category': {'id': 1, 'name': 'Vehicles', 'parent_id': None},
                        'city': {'id': 1, 'name': 'Tehran'},
                        'price': '50',
                        'neighborhood': 'Vanak',
                        'latitude': '35.70',
                        'longitude': '51.40',
                        'status': 'published',
                        'is_special': False,
                        'thumbnail': None,
                        'created_at': '2026-12-31T12:00:00+03:30',
                    }
                ],
                response_only=True,
                status_codes=['200'],
            )
        ],
    )
    def get(self, request):
        sync_due_expiries()
        ads = (
            Ad.objects.filter(favorited_by__user=request.user)
            .filter(public_ads_q(timezone.now()))
            .select_related('category', 'city', 'owner')
            .prefetch_related('images')
        )
        return Response(AdListSerializer(ads, many=True, context={'request': request}).data)


class PublicUserProfileView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['users'],
        summary='View a public user profile',
        responses={200: dict, 404: dict},
        examples=[
            OpenApiExample(
                'Public profile',
                value={
                    'id': 3,
                    'display_name': 'Sara',
                    'date_joined': '2026-12-31T12:00:00+03:30',
                    'ads': [],
                },
                response_only=True,
                status_codes=['200'],
            )
        ],
    )
    def get(self, request, user_id):
        user = get_object_or_404(User, pk=user_id)
        sync_due_expiries()
        ads = (
            Ad.objects.filter(owner=user)
            .filter(public_ads_q(timezone.now()))
            .select_related('category', 'city', 'owner')
            .prefetch_related('images')
        )
        data = PublicUserSerializer(user).data
        data['ads'] = AdListSerializer(ads, many=True, context={'request': request}).data
        return Response(data)
