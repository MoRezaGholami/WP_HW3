from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from accounts.models import User


class UserPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'display_name', 'role', 'date_joined')
        read_only_fields = fields


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'display_name', 'contact_info', 'role', 'date_joined')
        read_only_fields = ('id', 'username', 'role', 'date_joined')

    def validate_display_name(self, value):
        display_name = value.strip()
        if not display_name:
            raise serializers.ValidationError('Display name cannot be empty.')
        return display_name


class UserProfileUpdateSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=150, required=False)
    contact_info = serializers.CharField(max_length=255, required=False, allow_blank=True)
    role = serializers.CharField(required=False)

    def validate_display_name(self, value):
        display_name = value.strip()
        if not display_name:
            raise serializers.ValidationError('Display name cannot be empty.')
        return display_name

    def validate(self, attrs):
        if 'role' in self.initial_data:
            raise serializers.ValidationError({'role': ['Role cannot be changed.']})
        return attrs


class PublicUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'display_name', 'date_joined')
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    display_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    contact_info = serializers.CharField(max_length=255, required=False, allow_blank=True)
    role = serializers.CharField(required=False, write_only=True)

    def validate_username(self, value):
        username = value.strip()
        if not username:
            raise serializers.ValidationError('Username cannot be empty.')
        if User.objects.filter(username=username).exists():
            raise serializers.ValidationError('Username is already taken.')
        return username

    def validate_password(self, value):
        validate_password(value)
        return value

    def create(self, validated_data):
        validated_data.pop('role', None)
        display_name = validated_data.get('display_name') or validated_data['username']
        return User.objects.create_user(
            username=validated_data['username'],
            password=validated_data['password'],
            display_name=display_name,
            contact_info=validated_data.get('contact_info', ''),
            role=User.Role.USER,
        )


class UserBlockSerializer(serializers.Serializer):
    blocked_until = serializers.DateTimeField()


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = authenticate(
            username=attrs['username'],
            password=attrs['password'],
        )
        if user is None:
            raise serializers.ValidationError('Invalid username or password.')
        if not user.is_active:
            raise serializers.ValidationError('User account is disabled.')
        attrs['user'] = user
        return attrs
