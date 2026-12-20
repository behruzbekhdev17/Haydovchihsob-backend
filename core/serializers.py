from rest_framework import serializers
from datetime import datetime

from . import services
from .models import Car, MarketplaceListing, OdometerLog, Record, Trip
from .models import Car, DocumentReminder, MarketplaceListing, OdometerLog, Record, ServiceLog, ServicePart, Trip

class CarSerializer(serializers.ModelSerializer):
    income = serializers.SerializerMethodField()
    expense = serializers.SerializerMethodField()
    profit = serializers.SerializerMethodField()

    class Meta:
        model = Car
        fields = ['id', 'name', 'year', 'current_km', 'is_active', 'income', 'expense', 'profit', 'created_at']

    def _stats(self, car):
        cache = self.context.setdefault('_stats', {})
        if car.pk not in cache:
            cache[car.pk] = services.car_stats(car)
        return cache[car.pk]

    def get_income(self, car):
        return self._stats(car)['income']

    def get_expense(self, car):
        return self._stats(car)['expense']

    def get_profit(self, car):
        return self._stats(car)['profit']


class CarCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    year = serializers.IntegerField(required=False, allow_null=True, min_value=1900, max_value=datetime.now().year + 1)
    km = serializers.IntegerField(min_value=0, max_value=services.MAX_KM)
    photo = serializers.ImageField()
    activate = serializers.BooleanField(required=False, default=False)


class RecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = Record
        fields = ['id', 'type', 'amount', 'date', 'created_at', 'car']
        read_only_fields = ['date', 'created_at', 'car']

    def validate_amount(self, value):
        if value <= 0 or value > services.MAX_AMOUNT:
            raise serializers.ValidationError("Summa noto'g'ri")
        return value


class OdometerSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = OdometerLog
        fields = ['id', 'km', 'photo', 'kind', 'label', 'created_at']


class TripSerializer(serializers.ModelSerializer):
    distance = serializers.IntegerField(read_only=True)

    class Meta:
        model = Trip
        fields = ['id', 'car', 'start_km', 'end_km', 'distance', 'start_photo', 'end_photo', 'started_at', 'finished_at']
        read_only_fields = ['car', 'end_km', 'end_photo', 'started_at', 'finished_at']


class TripStartSerializer(serializers.Serializer):
    start_km = serializers.IntegerField(min_value=0, max_value=services.MAX_KM)
    start_photo = serializers.ImageField()


class TripFinishSerializer(serializers.Serializer):
    end_km = serializers.IntegerField(min_value=0, max_value=services.MAX_KM)
    end_photo = serializers.ImageField()


class MarketplaceListingSerializer(serializers.ModelSerializer):
    owner = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = MarketplaceListing
        fields = ['id', 'name', 'plate', 'km', 'price', 'telegram', 'phone', 'description', 'is_active', 'created_at', 'owner', 'is_owner']
        read_only_fields = ['id', 'is_active', 'created_at', 'owner', 'is_owner']

    def get_owner(self, obj):
        return obj.driver.user.username

    def get_is_owner(self, obj):
        request = self.context.get('request')
        return bool(request and getattr(request.user, 'driver', None) == obj.driver)

    def validate_name(self, value):
        value = ' '.join(value.split())
        if len(value) < 2:
            raise serializers.ValidationError('Mashina nomi kamida 2 belgidan iborat bo‘lsin')
        return value

    def validate_plate(self, value):
        value = ''.join(value.upper().split())
        if len(value) < 5:
            raise serializers.ValidationError('Davlat raqamini to‘liq kiriting')
        return value

    def validate_km(self, value):
        if value < 0 or value > 9_999_999:
            raise serializers.ValidationError('Probeg noto‘g‘ri')
        return value

    def validate_price(self, value):
        if value < 1_000_000:
            raise serializers.ValidationError('Narx kamida 1 million so‘m bo‘lsin')
        return value

    def validate_telegram(self, value):
        value = str(value or '').strip().replace('https://t.me/', '').replace('http://t.me/', '').replace('@', '')
        if value and not all(ch.isalnum() or ch == '_' for ch in value):
            raise serializers.ValidationError('Telegram username noto‘g‘ri')
        return value

    def validate_phone(self, value):
        value = ' '.join(str(value or '').split())
        digits = ''.join(ch for ch in value if ch.isdigit())
        if value and (len(digits) < 9 or len(digits) > 15):
            raise serializers.ValidationError('Telefon raqami noto‘g‘ri')
        return value

    def validate(self, attrs):
        if not attrs.get('telegram') and not attrs.get('phone'):
            raise serializers.ValidationError({'contact': 'Telegram yoki telefon raqamini kiriting'})
        return attrs


class ServicePartSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = ServicePart
        fields = ['id', 'slug', 'name', 'category', 'category_label', 'description', 'interval_km', 'interval_months']


class ServiceDoneSerializer(serializers.Serializer):
    part = serializers.IntegerField()
    km = serializers.IntegerField(required=False, min_value=1, max_value=services.MAX_KM)
    date = serializers.DateField(required=False)
    note = serializers.CharField(required=False, allow_blank=True, max_length=120)


class ServiceLogSerializer(serializers.ModelSerializer):
    part_name = serializers.CharField(source='part.name', read_only=True)

    class Meta:
        model = ServiceLog
        fields = ['id', 'part', 'part_name', 'km', 'date', 'note', 'created_at']


class DocumentCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=DocumentReminder.KINDS)
    title = serializers.CharField(required=False, allow_blank=True, max_length=80)
    expires_on = serializers.DateField()



    