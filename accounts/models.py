import secrets

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        USER = 'user', 'User'
        ADMIN = 'admin', 'Admin'

    display_name = models.CharField(max_length=150)
    contact_info = models.CharField(max_length=255, blank=True)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.USER)
    blocked_until = models.DateTimeField(null=True, blank=True)

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    def save(self, *args, **kwargs):
        if not self.display_name:
            self.display_name = self.username
        super().save(*args, **kwargs)


class AuthToken(models.Model):
    key = models.CharField(max_length=64, unique=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='auth_tokens',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Token for {self.user_id}'

    @property
    def is_active(self):
        return self.revoked_at is None

    @classmethod
    def issue_for_user(cls, user):
        return cls.objects.create(user=user, key=secrets.token_hex(32))

    @classmethod
    def revoke_all_for_user(cls, user):
        return cls.objects.filter(user=user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )


class LoginAttempt(models.Model):
    username = models.CharField(max_length=150, db_index=True)
    ip_address = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Login attempt for {self.username} from {self.ip_address}'


class ApiHit(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='api_hits',
        null=True,
        blank=True,
    )
    ip_address = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['ip_address', 'created_at']),
        ]


class RatePause(models.Model):
    class Kind(models.TextChoices):
        USER = 'user', 'User'
        IP = 'ip', 'IP'

    kind = models.CharField(max_length=8, choices=Kind.choices)
    key = models.CharField(max_length=64)
    blocked_until = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['kind', 'key'], name='unique_rate_pause_target'),
        ]

    def __str__(self):
        return f'{self.kind}:{self.key} until {self.blocked_until}'

