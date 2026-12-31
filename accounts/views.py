from django.db import transaction
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuthToken
from accounts.ratelimit import (
    client_ip,
    login_retry_after,
    reached_credential_check,
    record_login_attempt,
)
from accounts.serializers import (
    LoginSerializer,
    RegisterSerializer,
    UserProfileSerializer,
    UserProfileUpdateSerializer,
    UserPublicSerializer,
)


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=['auth'],
        summary='Register a new user',
        request=RegisterSerializer,
        responses={201: UserPublicSerializer, 400: dict},
        examples=[
            OpenApiExample(
                'Valid registration',
                value={
                    'username': 'sara',
                    'password': 'StrongPass123',
                    'display_name': 'Sara',
                    'contact_info': '09120000000',
                },
                request_only=True,
            ),
            OpenApiExample(
                'Created user',
                value={
                    'id': 1,
                    'username': 'sara',
                    'display_name': 'Sara',
                    'role': 'user',
                    'date_joined': '2026-12-31T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['201'],
            ),
            OpenApiExample(
                'Invalid registration',
                value={'username': '', 'password': '123'},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserPublicSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=['auth'],
        summary='Login and receive a token',
        request=LoginSerializer,
        responses={200: dict, 400: dict, 429: dict},
        examples=[
            OpenApiExample(
                'Valid login',
                value={'username': 'sara', 'password': 'StrongPass123'},
                request_only=True,
            ),
            OpenApiExample(
                'Token response',
                value={
                    'token': 'example-token',
                    'token_type': 'Bearer',
                    'user': {
                        'id': 1,
                        'username': 'sara',
                        'display_name': 'Sara',
                        'role': 'user',
                        'date_joined': '2026-12-31T12:00:00+03:30',
                    },
                },
                response_only=True,
            ),
            OpenApiExample(
                'Invalid login',
                value={'username': 'sara', 'password': 'wrong-password'},
                request_only=True,
            ),
            OpenApiExample(
                'Login rate limited',
                value={'detail': 'Too many login attempts.'},
                response_only=True,
                status_codes=['429'],
            ),
        ],
        description=(
            'Username is limited to 5 attempts per sliding 60 seconds. '
            'Each IP is limited to 20 attempts per sliding 300 seconds. '
            'A blocked request returns 429 and Retry-After without checking credentials.'
        ),
    )
    def post(self, request):
        username = request.data.get('username')
        ip_address = client_ip(request)
        if reached_credential_check(request.data):
            with transaction.atomic():
                retry_after = login_retry_after(str(username), ip_address)
                if retry_after is not None:
                    response = Response(
                        {'detail': 'Too many login attempts.'},
                        status=status.HTTP_429_TOO_MANY_REQUESTS,
                    )
                    response['Retry-After'] = str(retry_after)
                    return response
                record_login_attempt(str(username), ip_address)

        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        token = AuthToken.issue_for_user(user)
        return Response(
            {
                'token': token.key,
                'token_type': 'Bearer',
                'user': UserPublicSerializer(user).data,
            }
        )


class SessionView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['auth'],
        summary='Return the authenticated user',
        responses={200: UserPublicSerializer, 401: dict},
    )
    def get(self, request):
        return Response(UserPublicSerializer(request.user).data)


class ProfileView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['auth'],
        summary='View the current user profile',
        responses={200: UserProfileSerializer, 401: dict},
        examples=[
            OpenApiExample(
                'Own profile',
                value={
                    'id': 1,
                    'username': 'sara',
                    'display_name': 'Sara',
                    'contact_info': '09120000000',
                    'role': 'user',
                    'date_joined': '2026-12-31T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            )
        ],
    )
    def get(self, request):
        return Response(UserProfileSerializer(request.user).data)

    @extend_schema(
        tags=['auth'],
        summary='Update the current user profile',
        request=UserProfileUpdateSerializer,
        responses={200: UserProfileSerializer, 400: dict, 401: dict},
        examples=[
            OpenApiExample(
                'Valid profile update',
                value={'display_name': 'Sara N.', 'contact_info': '09121111111'},
                request_only=True,
            ),
            OpenApiExample(
                'Updated profile',
                value={
                    'id': 1,
                    'username': 'sara',
                    'display_name': 'Sara N.',
                    'contact_info': '09121111111',
                    'role': 'user',
                    'date_joined': '2026-12-31T12:00:00+03:30',
                },
                response_only=True,
                status_codes=['200'],
            ),
            OpenApiExample(
                'Role change rejected',
                value={'role': 'admin'},
                request_only=True,
            ),
        ],
    )
    def patch(self, request):
        serializer = UserProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        if 'display_name' in serializer.validated_data:
            user.display_name = serializer.validated_data['display_name']
        if 'contact_info' in serializer.validated_data:
            user.contact_info = serializer.validated_data['contact_info']
        user.save()
        return Response(UserProfileSerializer(user).data)
