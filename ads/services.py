from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from ads.exceptions import Conflict
from ads.models import Ad
from accounts.models import User

ACTIVE_AD_LIMIT = 10
AD_LIFETIME = timedelta(days=30)
SPECIAL_DURATION = timedelta(days=7)


def current_time(at=None):
    return at or timezone.now()


def expiry_deadline(published_at):
    return published_at + AD_LIFETIME


def has_expiry_passed(ad, at=None):
    at = current_time(at)
    return ad.expires_at is not None and ad.expires_at <= at


def sync_ad_expiry(ad, at=None, save=True):
    """Mark due ads as expired. Archived ads stay archived."""
    at = current_time(at)
    if ad.status == Ad.Status.ARCHIVED:
        return ad
    if has_expiry_passed(ad, at) and ad.status != Ad.Status.EXPIRED:
        ad.status = Ad.Status.EXPIRED
        if save:
            ad.save(update_fields=['status', 'updated_at'])
    return ad


def is_active_ad(ad, at=None):
    at = current_time(at)
    if has_expiry_passed(ad, at):
        return False
    return ad.status in {Ad.Status.PENDING, Ad.Status.PUBLISHED}


def active_ads_q(at=None):
    at = current_time(at)
    not_expired = Q(expires_at__isnull=True) | Q(expires_at__gt=at)
    return Q(status__in=[Ad.Status.PENDING, Ad.Status.PUBLISHED]) & not_expired


def count_active_ads(user, at=None):
    return user.ads.filter(active_ads_q(at)).count()


def assert_active_ad_capacity(user, at=None):
    if count_active_ads(user, at) >= ACTIVE_AD_LIMIT:
        raise Conflict('Active ad limit of 10 has been reached.')


def sync_due_expiries(at=None):
    at = current_time(at)
    Ad.objects.exclude(status=Ad.Status.ARCHIVED).filter(
        expires_at__isnull=False,
        expires_at__lte=at,
    ).exclude(status=Ad.Status.EXPIRED).update(status=Ad.Status.EXPIRED)


def sync_owner_ad_expiries(user, at=None):
    at = current_time(at)
    user.ads.exclude(status=Ad.Status.ARCHIVED).filter(
        expires_at__isnull=False,
        expires_at__lte=at,
    ).exclude(status=Ad.Status.EXPIRED).update(status=Ad.Status.EXPIRED)


def publish_ad(ad, at=None):
    """Publish an ad. First approval of a cycle sets the 30-day deadline."""
    at = current_time(at)
    sync_ad_expiry(ad, at)
    if ad.status == Ad.Status.EXPIRED:
        raise Conflict('Expired ads cannot be published.')
    if ad.status == Ad.Status.ARCHIVED:
        raise Conflict('Archived ads cannot be published.')
    ad.status = Ad.Status.PUBLISHED
    if ad.published_at is None:
        ad.published_at = at
        ad.expires_at = expiry_deadline(at)
    ad.rejection_reason = ''
    ad.save(
        update_fields=[
            'status',
            'published_at',
            'expires_at',
            'rejection_reason',
            'updated_at',
        ]
    )
    return ad


def deny_ad(ad, reason, at=None):
    at = current_time(at)
    sync_ad_expiry(ad, at)
    if ad.status != Ad.Status.PENDING:
        raise Conflict('Only pending ads can be denied.')
    ad.status = Ad.Status.REJECTED
    ad.rejection_reason = reason
    ad.save(update_fields=['status', 'rejection_reason', 'updated_at'])
    return ad


def renew_ad(ad, at=None):
    at = current_time(at)
    sync_ad_expiry(ad, at)
    if ad.status != Ad.Status.EXPIRED:
        raise Conflict('Only expired ads can be renewed.')
    ad.status = Ad.Status.PENDING
    ad.published_at = None
    ad.expires_at = None
    ad.rejection_reason = ''
    ad.save(
        update_fields=[
            'status',
            'published_at',
            'expires_at',
            'rejection_reason',
            'updated_at',
        ]
    )
    return ad


def is_publicly_visible(ad, at=None):
    at = current_time(at)
    if has_expiry_passed(ad, at):
        return False
    return ad.status == Ad.Status.PUBLISHED


def is_special_active(ad, at=None):
    at = current_time(at)
    return bool(ad.special_until and ad.special_until > at)


def can_view_ad(user, ad, at=None):
    if is_publicly_visible(ad, at):
        return True
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    if user.pk == ad.owner_id:
        return True
    return getattr(user, 'role', None) == User.Role.ADMIN


def can_view_ad_image(user, ad, at=None):
    return can_view_ad(user, ad, at)
