import math
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from ads.models import Ad
from ads.serializers import round_coordinate
from ads.services import sync_due_expiries

DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 50
EARTH_RADIUS_KM = 6371.0
ALLOWED_ORDERING = {'newest', 'price_asc', 'price_desc'}
ALLOWED_STATUS = {choice for choice, _ in Ad.Status.choices}


def parse_decimal(value, field_name):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({field_name: [f'{field_name} must be a number.']}) from exc


def parse_int(value, field_name):
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: [f'{field_name} must be an integer.']}) from exc


def haversine_km(lat1, lon1, lat2, lon2):
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def parse_spatial_params(params):
    lat = params.get('lat')
    lon = params.get('lon')
    radius = params.get('radius_km')
    provided = [value not in (None, '') for value in (lat, lon, radius)]
    if not any(provided):
        return None
    if not all(provided):
        raise ValidationError(
            {'detail': 'lat, lon, and radius_km must be sent together.'}
        )

    latitude = parse_decimal(lat, 'lat')
    longitude = parse_decimal(lon, 'lon')
    radius_km = parse_decimal(radius, 'radius_km')
    if latitude < Decimal('-90') or latitude > Decimal('90'):
        raise ValidationError({'lat': ['lat is out of range.']})
    if longitude < Decimal('-180') or longitude > Decimal('180'):
        raise ValidationError({'lon': ['lon is out of range.']})
    if radius_km < 1:
        raise ValidationError({'radius_km': ['radius_km must be at least 1.']})
    return {
        'lat': round_coordinate(latitude),
        'lon': round_coordinate(longitude),
        'radius_km': radius_km,
    }


def parse_pagination(params):
    page = parse_int(params.get('page', 1), 'page')
    page_size = parse_int(params.get('page_size', DEFAULT_PAGE_SIZE), 'page_size')
    if page < 1:
        raise ValidationError({'page': ['page must be at least 1.']})
    if page_size < 1 or page_size > MAX_PAGE_SIZE:
        raise ValidationError(
            {'page_size': [f'page_size must be between 1 and {MAX_PAGE_SIZE}.']}
        )
    return page, page_size


def public_ads_q(now):
    not_expired = Q(expires_at__isnull=True) | Q(expires_at__gt=now)
    return Q(status=Ad.Status.PUBLISHED) & not_expired


def apply_common_filters(queryset, params):
    search = params.get('search')
    if search:
        queryset = queryset.filter(
            Q(title__icontains=search) | Q(description__icontains=search)
        )

    if params.get('category') not in (None, ''):
        queryset = queryset.filter(category_id=parse_int(params.get('category'), 'category'))
    if params.get('city') not in (None, ''):
        queryset = queryset.filter(city_id=parse_int(params.get('city'), 'city'))

    min_price = params.get('min_price')
    max_price = params.get('max_price')
    min_value = parse_decimal(min_price, 'min_price') if min_price not in (None, '') else None
    max_value = parse_decimal(max_price, 'max_price') if max_price not in (None, '') else None
    if min_value is not None and max_value is not None and min_value > max_value:
        raise ValidationError({'detail': 'min_price cannot be greater than max_price.'})
    if min_value is not None or max_value is not None:
        queryset = queryset.exclude(price__isnull=True)
        if min_value is not None:
            queryset = queryset.filter(price__gte=min_value)
        if max_value is not None:
            queryset = queryset.filter(price__lte=max_value)
    return queryset


def sort_ads(ads, ordering, now):
    def special_rank(ad):
        return 0 if ad.special_until and ad.special_until > now else 1

    if ordering == 'price_asc':
        ads.sort(
            key=lambda ad: (
                special_rank(ad),
                ad.price is None,
                ad.price if ad.price is not None else 0,
                -ad.created_at.timestamp(),
                -ad.id,
            )
        )
    elif ordering == 'price_desc':
        ads.sort(
            key=lambda ad: (
                special_rank(ad),
                ad.price is None,
                -(ad.price if ad.price is not None else 0),
                -ad.created_at.timestamp(),
                -ad.id,
            )
        )
    else:
        ads.sort(key=lambda ad: (special_rank(ad), -ad.created_at.timestamp(), -ad.id))
    return ads


def build_ad_list(request):
    params = request.query_params
    now = timezone.now()
    sync_due_expiries(now)
    user = request.user
    status_param = params.get('status')

    if status_param not in (None, ''):
        if not (user and user.is_authenticated and getattr(user, 'is_admin', False)):
            raise PermissionDenied('Only admins can filter ads by status.')
        if status_param not in ALLOWED_STATUS:
            raise ValidationError({'status': ['Unknown ad status.']})
        queryset = Ad.objects.filter(status=status_param)
    else:
        queryset = Ad.objects.filter(public_ads_q(now))

    queryset = apply_common_filters(queryset, params)
    spatial = parse_spatial_params(params)
    ordering = params.get('ordering') or 'newest'
    if ordering not in ALLOWED_ORDERING:
        raise ValidationError(
            {'ordering': ['ordering must be newest, price_asc, or price_desc.']}
        )
    page, page_size = parse_pagination(params)

    ads = list(
        queryset.select_related('category', 'city', 'owner').prefetch_related('images')
    )
    if spatial is not None:
        nearby = []
        for ad in ads:
            if ad.latitude is None or ad.longitude is None:
                continue
            distance = haversine_km(
                spatial['lat'],
                spatial['lon'],
                ad.latitude,
                ad.longitude,
            )
            if distance <= float(spatial['radius_km']):
                ad.distance_km = round(distance, 2)
                nearby.append(ad)
        ads = nearby

    ads = sort_ads(ads, ordering, now)
    count = len(ads)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        'count': count,
        'page': page,
        'page_size': page_size,
        'results': ads[start:end],
        'spatial': spatial is not None,
    }
