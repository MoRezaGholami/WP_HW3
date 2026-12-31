from decimal import Decimal, ROUND_HALF_UP

from rest_framework import serializers

from ads.models import Ad, Category, City, Report


def round_coordinate(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = ('id', 'name')


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ('id', 'name', 'parent_id')


class AdImageSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    url = serializers.CharField()
    size_bytes = serializers.IntegerField()
    sort_order = serializers.IntegerField()


class AdListSerializer(serializers.ModelSerializer):
    owner_id = serializers.IntegerField(read_only=True)
    category = CategorySerializer(read_only=True)
    city = CitySerializer(read_only=True)
    price = serializers.SerializerMethodField()
    is_special = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = Ad
        fields = (
            'id',
            'owner_id',
            'title',
            'category',
            'city',
            'price',
            'neighborhood',
            'latitude',
            'longitude',
            'status',
            'is_special',
            'distance_km',
            'thumbnail',
            'created_at',
        )

    def get_price(self, ad):
        if ad.price is None:
            return None
        return str(ad.price)

    def get_is_special(self, ad):
        from django.utils import timezone

        return bool(ad.special_until and ad.special_until > timezone.now())

    def get_distance_km(self, ad):
        distance = getattr(ad, 'distance_km', None)
        if distance is None:
            return None
        return distance

    def get_thumbnail(self, ad):
        image = next(iter(ad.images.all()), None)
        if image is None:
            return None
        request = self.context.get('request')
        url = f'/api/ads/{ad.id}/images/{image.id}/'
        if request is not None:
            return request.build_absolute_uri(url)
        return url

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if data.get('latitude') is not None:
            data['latitude'] = str(instance.latitude)
        if data.get('longitude') is not None:
            data['longitude'] = str(instance.longitude)
        if data.get('distance_km') is None:
            data.pop('distance_km', None)
        return data


class MyAdSerializer(AdListSerializer):
    rejection_reason = serializers.CharField(read_only=True)
    special_until = serializers.DateTimeField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)

    class Meta(AdListSerializer.Meta):
        fields = AdListSerializer.Meta.fields + (
            'rejection_reason',
            'special_until',
            'expires_at',
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.status != Ad.Status.REJECTED:
            data.pop('rejection_reason', None)
        return data


class AdDetailSerializer(serializers.ModelSerializer):
    owner_id = serializers.IntegerField(read_only=True)
    category = CategorySerializer(read_only=True)
    city = CitySerializer(read_only=True)
    images = serializers.SerializerMethodField()
    contact = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()

    class Meta:
        model = Ad
        fields = (
            'id',
            'owner_id',
            'title',
            'description',
            'category',
            'city',
            'price',
            'neighborhood',
            'latitude',
            'longitude',
            'status',
            'rejection_reason',
            'images',
            'contact',
            'created_at',
            'updated_at',
            'published_at',
            'expires_at',
            'special_until',
        )

    def get_images(self, ad):
        request = self.context.get('request')
        items = []
        for image in ad.images.all():
            url = f'/api/ads/{ad.id}/images/{image.id}/'
            if request is not None:
                url = request.build_absolute_uri(url)
            items.append(
                {
                    'id': image.id,
                    'url': url,
                    'size_bytes': image.size_bytes,
                    'sort_order': image.sort_order,
                }
            )
        return items

    def get_contact(self, ad):
        if ad.show_contact and ad.contact_info:
            return ad.contact_info
        return None

    def get_price(self, ad):
        if ad.price is None:
            return None
        return str(ad.price)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        is_owner = bool(user and user.is_authenticated and user.pk == instance.owner_id)
        is_admin = bool(user and user.is_authenticated and getattr(user, 'is_admin', False))
        if not (is_owner or is_admin):
            data.pop('rejection_reason', None)
        if data.get('latitude') is not None:
            data['latitude'] = str(instance.latitude)
        if data.get('longitude') is not None:
            data['longitude'] = str(instance.longitude)
        return data


class AdWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False)
    category_id = serializers.IntegerField(required=False)
    city_id = serializers.IntegerField(required=False)
    price = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    neighborhood = serializers.CharField(max_length=255, required=False)
    latitude = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    longitude = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    show_contact = serializers.BooleanField(required=False)
    contact_info = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def validate_title(self, value):
        title = value.strip()
        if not title:
            raise serializers.ValidationError('Title cannot be empty.')
        return title

    def validate_description(self, value):
        description = value.strip()
        if not description:
            raise serializers.ValidationError('Description cannot be empty.')
        return description

    def validate_neighborhood(self, value):
        neighborhood = value.strip()
        if not neighborhood:
            raise serializers.ValidationError('Neighborhood cannot be empty.')
        return neighborhood

    def validate_category_id(self, value):
        if not Category.objects.filter(pk=value).exists():
            raise serializers.ValidationError('Category does not exist.')
        return value

    def validate_city_id(self, value):
        if not City.objects.filter(pk=value).exists():
            raise serializers.ValidationError('City does not exist.')
        return value

    def validate_price(self, value):
        if value in (None, ''):
            return None
        try:
            price = Decimal(str(value))
        except Exception as exc:
            raise serializers.ValidationError('Price must be a number.') from exc
        if price < 0:
            raise serializers.ValidationError('Price cannot be negative.')
        return price.quantize(Decimal('1'), rounding=ROUND_HALF_UP)

    def _parse_coordinate(self, value, field_name, minimum, maximum):
        if value in (None, ''):
            return None
        try:
            number = Decimal(str(value))
        except Exception as exc:
            raise serializers.ValidationError(
                {field_name: f'{field_name} must be a number.'}
            ) from exc
        if number < minimum or number > maximum:
            raise serializers.ValidationError(
                {field_name: f'{field_name} is out of range.'}
            )
        return round_coordinate(number)

    def validate(self, attrs):
        required = ('title', 'description', 'category_id', 'city_id', 'neighborhood')
        if not self.partial:
            missing = [field for field in required if field not in attrs]
            if missing:
                raise serializers.ValidationError(
                    {field: ['This field is required.'] for field in missing}
                )

        lat_provided = 'latitude' in self.initial_data
        lon_provided = 'longitude' in self.initial_data
        if lat_provided or lon_provided:
            latitude = self._parse_coordinate(
                attrs.get('latitude', self.initial_data.get('latitude')),
                'latitude',
                Decimal('-90'),
                Decimal('90'),
            )
            longitude = self._parse_coordinate(
                attrs.get('longitude', self.initial_data.get('longitude')),
                'longitude',
                Decimal('-180'),
                Decimal('180'),
            )
            if (latitude is None) != (longitude is None):
                raise serializers.ValidationError(
                    'Latitude and longitude must be sent together.'
                )
            attrs['latitude'] = latitude
            attrs['longitude'] = longitude
        return attrs


class ReportCreateSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True)

    def validate_reason(self, value):
        reason = value.strip()
        if not reason:
            raise serializers.ValidationError('Reason cannot be empty.')
        return reason


class ReportSerializer(serializers.ModelSerializer):
    ad_id = serializers.IntegerField(read_only=True)
    reporter_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Report
        fields = (
            'id',
            'ad_id',
            'reporter_id',
            'reason',
            'description',
            'status',
            'created_at',
        )
        read_only_fields = fields


class ReportUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Report.Status.choices)
