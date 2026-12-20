from django.contrib.auth import authenticate
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from . import services
from .models import MarketplaceListing, ServicePart
from .serializers import (
    CarCreateSerializer,
    CarSerializer,
    DocumentCreateSerializer,
    MarketplaceListingSerializer,
    OdometerSerializer,
    RecordSerializer,
    ServiceDoneSerializer,
    ServiceLogSerializer,
    ServicePartSerializer,
    TripFinishSerializer,
    TripSerializer,
    TripStartSerializer,
)


class IsDriver(BasePermission):
    """Faqat Telegram bot orqali ro'yxatdan o'tgan akkauntlar."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and hasattr(user, 'driver'))


class LoginThrottle(AnonRateThrottle):
    rate = '10/min'  # parolni terib topishdan himoya


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def login(request):
    username = str(request.data.get('username', '')).strip()
    password = str(request.data.get('password', ''))

    user = authenticate(request, username=username, password=password)
    if user is None or not hasattr(user, 'driver'):
        return Response(
            {'detail': "Username yoki parol noto'g'ri. Akkauntingiz yo'q bo'lsa, Telegram botda ro'yxatdan o'ting."},
            status=400,
        )

    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'username': user.username})


class DriverAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsDriver]

    @property
    def driver(self):
        return self.request.user.driver

    def ctx(self):
        return {'request': self.request}


def service_call(fn, *args, **kwargs):
    """Servis xatosini API xatosiga aylantiradi ({'detail': matn})."""
    try:
        return fn(*args, **kwargs)
    except services.ServiceError as e:
        raise serializers.ValidationError({'detail': str(e)})


# ---------------------------------------------------------------- akkaunt
class MeView(DriverAPIView):
    def get(self, request):
        return Response({'username': request.user.username, 'phone': self.driver.phone})

    def post(self, request):
        return self._update_username(request)

    def patch(self, request):
        return self._update_username(request)

    def put(self, request):
        return self._update_username(request)

    def _update_username(self, request):
        username = str(request.data.get('username', '')).strip()
        if not username:
            return Response({'detail': 'Ism bo‘sh bo‘lishi mumkin emas'}, status=400)
        if len(username) > 150:
            return Response({'detail': 'Ism 150 belgidan oshmasligi kerak'}, status=400)

        existing = type(request.user).objects.filter(username__iexact=username).exclude(pk=request.user.pk).exists()
        if existing:
            return Response({'detail': 'Bu ism allaqachon band'}, status=400)

        request.user.username = username
        request.user.save(update_fields=['username'])
        return Response({'username': request.user.username, 'phone': self.driver.phone})

    def delete(self, request):
        password = str(request.data.get('password', '')).strip()
        if not password:
            password = str(request.data.get('delete_password', '')).strip()
        if not password:
            return Response({'detail': 'Akkauntni tasdiqlash uchun parolni kiriting'}, status=400)
        if not request.user.check_password(password):
            return Response({'detail': 'Parol noto‘g‘ri'}, status=400)

        user = request.user
        Token.objects.filter(user=user).delete()
        user.delete()
        return Response(status=204)


class ChangePasswordView(DriverAPIView):
    def post(self, request):
        old_password = str(request.data.get('old_password', ''))
        new_password = str(request.data.get('new_password', ''))

        if not old_password or not new_password:
            return Response({'detail': 'Hozirgi va yangi parolni kiriting'}, status=400)
        if not request.user.check_password(old_password):
            return Response({'detail': 'Hozirgi parol noto‘g‘ri'}, status=400)
        if len(new_password) < 6:
            return Response({'detail': 'Yangi parol kamida 6 belgidan iborat bo‘lsin'}, status=400)

        request.user.set_password(new_password)
        request.user.save(update_fields=['password'])
        token, _ = Token.objects.get_or_create(user=request.user)
        return Response({'detail': 'Parol muvaffaqiyatli o‘zgartirildi', 'token': token.key})


class LogoutView(DriverAPIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=204)


# ---------------------------------------------------------------- mashinalar
class CarListCreate(DriverAPIView):
    def get(self, request):
        cars = self.driver.cars.all()
        return Response(CarSerializer(cars, many=True, context=self.ctx()).data)

    def post(self, request):
        s = CarCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        car = service_call(
            services.add_car, self.driver, d['name'], d['km'], d['photo'], activate=d['activate'], year=d.get('year')
        )
        return Response(CarSerializer(car, context=self.ctx()).data, status=201)


class CarActivate(DriverAPIView):
    def post(self, request, pk):
        car = service_call(services.find_car, self.driver, pk)
        service_call(services.switch_car, self.driver, car)
        car.refresh_from_db()
        return Response(CarSerializer(car, context=self.ctx()).data)


class CarHistory(DriverAPIView):
    """Mashinaning to'liq tarixi: yozuvlar (benzin, moy, taksi...) + probeg rasmlari."""

    def get(self, request, pk):
        car = service_call(services.find_car, self.driver, pk)
        out = []
        for item in services.car_history(self.driver, car):
            ser = RecordSerializer if item['type'] == 'record' else OdometerSerializer
            out.append({'type': item['type'], 'at': item['at'], 'data': ser(item['obj'], context=self.ctx()).data})
        return Response(out)


# ---------------------------------------------------------------- yozuvlar
class RecordListCreate(DriverAPIView):
    def get(self, request):
        """?today=1 — faol mashinaning bugungi yozuvlari; ?car=<id> — shu mashinaning hammasi."""
        if request.query_params.get('car'):
            car = service_call(services.find_car, self.driver, request.query_params['car'])
        else:
            car = self.driver.active_car

        qs = services.records_qs(self.driver, car)
        if request.query_params.get('today'):
            qs = qs.filter(date=timezone.localdate())
        return Response(RecordSerializer(qs, many=True, context=self.ctx()).data)

    def post(self, request):
        s = RecordSerializer(data=request.data)
        s.is_valid(raise_exception=True)

        car = None
        if request.data.get('car'):
            car = service_call(services.find_car, self.driver, request.data['car'])
        rec = service_call(
            services.add_record, self.driver, s.validated_data['type'], s.validated_data['amount'], car=car
        )
        return Response(RecordSerializer(rec, context=self.ctx()).data, status=201)


class RecordDetail(DriverAPIView):
    def delete(self, request, pk):
        if not services.delete_record(self.driver, pk):
            return Response({'detail': 'Yozuv topilmadi'}, status=404)
        return Response(status=204)


class Summary(DriverAPIView):
    """Bosh sahifa uchun: faol mashina, bugungi va oylik hisob."""

    def get(self, request):
        car = self.driver.active_car
        data = services.day_summary(self.driver, car)
        monthly = services.month_summary(self.driver, car)
        data['month'] = monthly
        data['monthly_income'] = monthly['income']
        data['monthly_expense'] = monthly['expense']
        data['monthly_profit'] = monthly['profit']
        data['car'] = CarSerializer(car, context=self.ctx()).data if car else None
        data['cars_count'] = self.driver.cars.count()
        return Response(data)


# ---------------------------------------------------------------- yo'llar
class TripListCreate(DriverAPIView):
    def get(self, request):
        car = self.driver.active_car
        qs = self.driver.trips.filter(car=car) if car else self.driver.trips.filter(car__isnull=True)
        return Response(TripSerializer(qs, many=True, context=self.ctx()).data)

    def post(self, request):
        s = TripStartSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        trip = service_call(services.start_trip, self.driver, d['start_km'], d['start_photo'])
        return Response(TripSerializer(trip, context=self.ctx()).data, status=201)


class TripFinish(DriverAPIView):
    def post(self, request, pk):
        trip = get_object_or_404(self.driver.trips, pk=pk, end_km__isnull=True)

        s = TripFinishSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data

        service_call(services.finish_trip, self.driver, trip, d['end_km'], d['end_photo'])
        return Response(TripSerializer(trip, context=self.ctx()).data)


# ---------------------------------------------------------------- mashina bozori
class MarketplaceListCreate(DriverAPIView):
    def get(self, request):
        qs = MarketplaceListing.objects.filter(is_active=True).select_related('driver__user')
        search = str(request.query_params.get('search', '')).strip().lower()
        mine = request.query_params.get('mine') == '1'
        if mine:
            qs = qs.filter(driver=self.driver)
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(plate__icontains=search) | qs.filter(description__icontains=search)
        return Response(MarketplaceListingSerializer(qs, many=True, context=self.ctx()).data)

    def post(self, request):
        s = MarketplaceListingSerializer(data=request.data, context=self.ctx())
        s.is_valid(raise_exception=True)
        listing = MarketplaceListing.objects.create(driver=self.driver, **s.validated_data)
        return Response(MarketplaceListingSerializer(listing, context=self.ctx()).data, status=201)


class MarketplaceDetail(DriverAPIView):
    def delete(self, request, pk):
        listing = get_object_or_404(MarketplaceListing, pk=pk, driver=self.driver)
        listing.delete()
        return Response(status=204)


# ---------------------------------------------------------------- eslatmalar
def car_from_query(view, request):
    """?car=<id> berilsa shu mashina, bo'lmasa faol mashina."""
    raw = request.query_params.get('car')
    if raw:
        if not str(raw).isdigit():
            raise serializers.ValidationError({'detail': 'Mashina topilmadi'})
        return service_call(services.find_car, view.driver, int(raw))
    return view.driver.active_car


class RemindersView(DriverAPIView):
    """Bosh sahifa va eslatmalar sahifasi uchun: qismlar + hujjatlar. ?car=<id>, ?all=1 (belgilanmaganlar ham)."""

    def get(self, request):
        car = car_from_query(self, request)
        data = services.reminders_overview(
            self.driver, car, include_unknown=request.query_params.get('all') == '1'
        )
        return Response(data)


class ServicePartList(DriverAPIView):
    def get(self, request):
        qs = ServicePart.objects.filter(is_active=True)
        return Response(ServicePartSerializer(qs, many=True).data)


class CarServiceView(DriverAPIView):
    def get(self, request, pk):
        car = service_call(services.find_car, self.driver, pk)
        return Response(ServiceLogSerializer(services.service_history(car), many=True).data)

    def post(self, request, pk):
        s = ServiceDoneSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        car = service_call(services.find_car, self.driver, pk)
        part = service_call(services.find_part, d['part'])
        log = service_call(
            services.mark_service, self.driver, car, part,
            km=d.get('km'), day=d.get('date'), note=d.get('note', ''),
        )
        return Response(services.part_status(car, part, log), status=201)


class ServiceLogDetail(DriverAPIView):
    def delete(self, request, pk):
        if not services.delete_service_log(self.driver, pk):
            return Response({'detail': 'Yozuv topilmadi'}, status=404)
        return Response(status=204)


class DocumentListCreate(DriverAPIView):
    def get(self, request):
        docs = [services.document_status(d) for d in self.driver.documents.all()]
        return Response(docs)

    def post(self, request):
        s = DocumentCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        doc = service_call(services.add_document, self.driver, d['kind'], d['expires_on'], d.get('title', ''))
        return Response(services.document_status(doc), status=201)


class DocumentDetail(DriverAPIView):
    def delete(self, request, pk):
        if not services.delete_document(self.driver, pk):
            return Response({'detail': 'Hujjat topilmadi'}, status=404)
        return Response(status=204)