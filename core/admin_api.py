"""Vue admin panel (localhost:5173/admin) uchun API. Faqat is_staff foydalanuvchilarga ochiq."""
from datetime import timedelta

from django.contrib.auth import authenticate
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response

from .models import Car, DocumentReminder, Driver, MarketplaceListing, Record, ServicePart, Trip
from .services import INCOME_TYPES
from .views import LoginThrottle

PAGE_SIZE = 20
TYPE_LABELS = dict(Record.TYPES)


class IsStaff(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_staff)


def staff_api(methods):
    def deco(fn):
        fn = permission_classes([IsStaff])(fn)
        fn = authentication_classes([TokenAuthentication])(fn)
        return api_view(methods)(fn)

    return deco


def paginate(request, qs, serialize):
    try:
        page = max(int(request.query_params.get('page', 1)), 1)
    except ValueError:
        page = 1
    count = qs.count()
    pages = max((count + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(page, pages)
    start = (page - 1) * PAGE_SIZE
    items = [serialize(o) for o in qs[start:start + PAGE_SIZE]]
    return Response({'count': count, 'page': page, 'pages': pages, 'results': items})


def sums(qs):
    data = qs.aggregate(
        income=Sum('amount', filter=Q(type__in=INCOME_TYPES)),
        expense=Sum('amount', filter=~Q(type__in=INCOME_TYPES)),
    )
    income = data['income'] or 0
    expense = data['expense'] or 0
    return {'income': income, 'expense': expense, 'profit': income - expense}


def record_json(r):
    return {
        'id': r.id,
        'driver': r.driver.user.username,
        'type': r.type,
        'type_label': TYPE_LABELS.get(r.type, r.type),
        'is_income': r.type in INCOME_TYPES,
        'amount': r.amount,
        'car': r.car.name if r.car else '',
        'date': r.date.isoformat(),
    }


def driver_json(d):
    return {
        'id': d.id,
        'username': d.user.username,
        'phone': d.phone,
        'telegram_id': d.telegram_id,
        'is_active': d.user.is_active,
        'cars_count': getattr(d, 'cars_count', 0),
        'records_count': getattr(d, 'records_count', 0),
        'created_at': d.created_at.isoformat(),
    }


# ---------- kirish ----------
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def admin_login(request):
    username = str(request.data.get('username', '')).strip()
    password = str(request.data.get('password', ''))
    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_staff:
        return Response({'detail': "Username yoki parol noto'g'ri, yoki admin huquqi yo'q."}, status=400)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'username': user.username})


@staff_api(['GET'])
def admin_me(request):
    return Response({'username': request.user.username})


# ---------- bosh sahifa ----------
@staff_api(['GET'])
def admin_dashboard(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    start = today - timedelta(days=6)

    per_day = {
        row['date']: row
        for row in Record.objects.filter(date__gte=start).values('date').annotate(
            income=Sum('amount', filter=Q(type__in=INCOME_TYPES)),
            expense=Sum('amount', filter=~Q(type__in=INCOME_TYPES)),
        )
    }
    chart = []
    for i in range(7):
        d = start + timedelta(days=i)
        row = per_day.get(d, {})
        chart.append({'label': d.strftime('%d.%m'), 'income': row.get('income') or 0,
                      'expense': row.get('expense') or 0})

    breakdown = [
        {'type': r['type'], 'name': TYPE_LABELS.get(r['type'], r['type']), 'total': r['total'], 'count': r['n']}
        for r in Record.objects.filter(date__gte=month_start).exclude(type__in=INCOME_TYPES)
        .values('type').annotate(total=Sum('amount'), n=Count('id')).order_by('-total')[:6]
    ]

    recent_drivers = [
        {'id': d.id, 'username': d.user.username, 'phone': d.phone, 'created_at': d.created_at.isoformat()}
        for d in Driver.objects.select_related('user').order_by('-created_at')[:6]
    ]
    recent_records = [
        record_json(r) for r in Record.objects.select_related('driver__user', 'car').order_by('-id')[:8]
    ]
    expiring = [
        {'title': d.title or d.get_kind_display(), 'driver': d.driver.user.username,
         'date': d.expires_on.isoformat(), 'days': (d.expires_on - today).days}
        for d in DocumentReminder.objects.select_related('driver__user')
        .filter(expires_on__lte=today + timedelta(days=14)).order_by('expires_on')[:6]
    ]

    return Response({
        'today': sums(Record.objects.filter(date=today)),
        'month': sums(Record.objects.filter(date__gte=month_start)),
        'stats': {
            'drivers': Driver.objects.count(),
            'drivers_today': Driver.objects.filter(created_at__date=today).count(),
            'cars': Car.objects.count(),
            'cars_active': Car.objects.filter(is_active=True).count(),
            'trips_today': Trip.objects.filter(started_at__date=today).count(),
            'trips_total': Trip.objects.count(),
            'listings': MarketplaceListing.objects.filter(is_active=True).count(),
        },
        'chart': chart,
        'breakdown': breakdown,
        'recent_drivers': recent_drivers,
        'recent_records': recent_records,
        'expiring': expiring,
    })


# ---------- haydovchilar ----------
@staff_api(['GET'])
def admin_drivers(request):
    qs = Driver.objects.select_related('user').annotate(
        cars_count=Count('cars', distinct=True), records_count=Count('records', distinct=True)
    ).order_by('-created_at')
    q = request.query_params.get('q', '').strip()
    if q:
        qs = qs.filter(Q(user__username__icontains=q) | Q(phone__icontains=q))
    return paginate(request, qs, driver_json)


@staff_api(['GET', 'PATCH'])
def admin_driver_detail(request, pk):
    driver = get_object_or_404(Driver.objects.select_related('user'), pk=pk)

    if request.method == 'PATCH':
        if 'is_active' in request.data:
            if driver.user.is_staff:
                return Response({'detail': "Admin akkauntini bloklab bo'lmaydi."}, status=400)
            driver.user.is_active = bool(request.data['is_active'])
            driver.user.save(update_fields=['is_active'])

    records = Record.objects.filter(driver=driver)
    month_start = timezone.localdate().replace(day=1)
    data = driver_json(driver)
    data.update({
        'cars': [
            {'id': c.id, 'name': c.name, 'year': c.year, 'current_km': c.current_km, 'is_active': c.is_active}
            for c in driver.cars.all()
        ],
        'total': sums(records),
        'month': sums(records.filter(date__gte=month_start)),
        'records': [record_json(r) for r in records.select_related('driver__user', 'car')[:15]],
    })
    return Response(data)


# ---------- yozuvlar ----------
@staff_api(['GET'])
def admin_records(request):
    qs = Record.objects.select_related('driver__user', 'car').order_by('-date', '-id')
    p = request.query_params
    if p.get('type'):
        qs = qs.filter(type=p['type'])
    if p.get('q', '').strip():
        qs = qs.filter(driver__user__username__icontains=p['q'].strip())
    d_from, d_to = parse_date(p.get('date_from', '')), parse_date(p.get('date_to', ''))
    if d_from:
        qs = qs.filter(date__gte=d_from)
    if d_to:
        qs = qs.filter(date__lte=d_to)
    return paginate(request, qs, record_json)


@staff_api(['DELETE'])
def admin_record_detail(request, pk):
    get_object_or_404(Record, pk=pk).delete()
    return Response(status=204)


# ---------- mashinalar ----------
@staff_api(['GET'])
def admin_cars(request):
    qs = Car.objects.select_related('driver__user').annotate(records_count=Count('records')).order_by('-created_at')
    q = request.query_params.get('q', '').strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(driver__user__username__icontains=q))
    return paginate(request, qs, lambda c: {
        'id': c.id, 'name': c.name, 'year': c.year, 'current_km': c.current_km, 'is_active': c.is_active,
        'driver': c.driver.user.username, 'records_count': c.records_count,
        'created_at': c.created_at.isoformat(),
    })


# ---------- mashina bozori ----------
def listing_json(m):
    return {
        'id': m.id, 'name': m.name, 'plate': m.plate, 'km': m.km, 'price': m.price,
        'phone': m.phone, 'telegram': m.telegram, 'is_active': m.is_active,
        'driver': m.driver.user.username, 'created_at': m.created_at.isoformat(),
    }


@staff_api(['GET'])
def admin_listings(request):
    qs = MarketplaceListing.objects.select_related('driver__user')
    q = request.query_params.get('q', '').strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(plate__icontains=q) | Q(driver__user__username__icontains=q))
    return paginate(request, qs, listing_json)


@staff_api(['PATCH', 'DELETE'])
def admin_listing_detail(request, pk):
    item = get_object_or_404(MarketplaceListing.objects.select_related('driver__user'), pk=pk)
    if request.method == 'DELETE':
        item.delete()
        return Response(status=204)
    if 'is_active' in request.data:
        item.is_active = bool(request.data['is_active'])
        item.save(update_fields=['is_active'])
    return Response(listing_json(item))


# ---------- texnik xizmat qismlari ----------
CATEGORY_LABELS = dict(ServicePart.CATEGORIES)


def part_json(p):
    return {
        'id': p.id, 'name': p.name, 'category': CATEGORY_LABELS.get(p.category, p.category),
        'interval_km': p.interval_km, 'interval_months': p.interval_months, 'is_active': p.is_active,
    }


@staff_api(['GET'])
def admin_parts(request):
    qs = ServicePart.objects.all()
    q = request.query_params.get('q', '').strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(keywords__icontains=q))
    return paginate(request, qs, part_json)


@staff_api(['PATCH'])
def admin_part_detail(request, pk):
    part = get_object_or_404(ServicePart, pk=pk)
    for field in ('interval_km', 'interval_months'):
        if field in request.data:
            raw = request.data[field]
            if raw in (None, ''):
                setattr(part, field, None)
            else:
                try:
                    value = int(raw)
                except (TypeError, ValueError):
                    return Response({'detail': "Interval son bo'lishi kerak."}, status=400)
                if value < 0:
                    return Response({'detail': "Interval manfiy bo'lmaydi."}, status=400)
                setattr(part, field, value)
    if 'is_active' in request.data:
        part.is_active = bool(request.data['is_active'])
    part.save()
    return Response(part_json(part))
