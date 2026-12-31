from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuthToken
from accounts.serializers import (
    LoginSerializer,
    RegisterSerializer,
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
        responses={200: dict, 400: dict},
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
        ],
    )
    def post(self, request):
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
