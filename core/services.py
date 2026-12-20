import calendar
from datetime import date

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import Car, DocumentReminder, OdometerLog, Record, ServiceLog, ServicePart, Trip

MAX_KM = 9_999_999
MAX_AMOUNT = 1_000_000_000
INCOME_TYPES = ('taksi',)


class ServiceError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato matni."""


# ---------------------------------------------------------------- mashinalar
@transaction.atomic
def add_car(driver, name, km, photo, activate=False, year=None):
    """Mashina qo'shadi va boshlang'ich probegini (spidometr rasmi bilan) tarixga yozadi.

    Birinchi mashina avtomatik faol bo'ladi va mashinasiz yozilgan eski
    yozuvlar/yo'llar shu mashinaga biriktiriladi.
    """
    name = ' '.join(str(name or '').split())
    if not name:
        raise ServiceError('Mashina nomini yozing')
    if len(name) > 60:
        raise ServiceError('Mashina nomi juda uzun')
    if not (0 <= km <= MAX_KM):
        raise ServiceError("Probeg noto'g'ri")
    if year is not None:
        current_year = timezone.now().year
        if not isinstance(year, int) or not (1900 <= year <= current_year + 1):
            raise ServiceError("Mashina yili noto'g'ri")
    if photo is None:
        raise ServiceError('Spidometr rasmini yuboring')
    if driver.cars.filter(name__iexact=name).exists():
        raise ServiceError(f"«{name}» allaqachon qo'shilgan")

    first = not driver.cars.exists()
    car = Car.objects.create(driver=driver, name=name, year=year, current_km=km)
    OdometerLog.objects.create(car=car, km=km, photo=photo, kind='car_added')

    if first:
        driver.records.filter(car__isnull=True).update(car=car)
        driver.trips.filter(car__isnull=True).update(car=car)
    if first or activate:
        switch_car(driver, car)
        car.refresh_from_db()
    return car


@transaction.atomic
def switch_car(driver, car):
    if car.driver_id != driver.id:
        raise ServiceError('Mashina topilmadi')
    driver.cars.exclude(pk=car.pk).update(is_active=False)
    if not car.is_active:
        car.is_active = True
        car.save(update_fields=['is_active'])
    return car


def find_car(driver, car_id):
    car = driver.cars.filter(pk=car_id).first()
    if not car:
        raise ServiceError('Mashina topilmadi')
    return car


# ---------------------------------------------------------------- yozuvlar
def add_record(driver, kind, amount, car=None):
    """Daromad/xarajat yozadi. Mashina berilmasa faol mashinaga yoziladi."""
    if kind not in dict(Record.TYPES):
        raise ServiceError("Yozuv turi noto'g'ri")
    if not isinstance(amount, int) or not (0 < amount <= MAX_AMOUNT):
        raise ServiceError("Summa noto'g'ri")
    if car is None:
        car = driver.active_car
    elif car.driver_id != driver.id:
        raise ServiceError('Mashina topilmadi')
    return Record.objects.create(driver=driver, car=car, type=kind, amount=amount, date=timezone.localdate())


def delete_record(driver, record_id):
    deleted, _ = Record.objects.filter(driver=driver, pk=record_id).delete()
    return bool(deleted)


def records_qs(driver, car):
    """Mashinaning yozuvlari. car=None bo'lsa — mashinasiz yozilganlari."""
    if car is None:
        return driver.records.filter(car__isnull=True)
    return driver.records.filter(car=car)


def totals(qs):
    income = qs.filter(type__in=INCOME_TYPES).aggregate(s=Sum('amount'))['s'] or 0
    expense = qs.exclude(type__in=INCOME_TYPES).aggregate(s=Sum('amount'))['s'] or 0
    return income, expense, income - expense


def day_summary(driver, car, day=None):
    day = day or timezone.localdate()
    income, expense, profit = totals(records_qs(driver, car).filter(date=day))
    trips = driver.trips.filter(started_at__date=day, end_km__isnull=False)
    trips = trips.filter(car=car) if car else trips.filter(car__isnull=True)
    km = sum(t.distance for t in trips)
    return {'date': day, 'income': income, 'expense': expense, 'profit': profit, 'km': km}


def month_summary(driver, car, day=None):
    """Joriy oyning 1-sanasidan bugungi kungacha jami sof foydani qaytaradi."""
    day = day or timezone.localdate()
    start = day.replace(day=1)
    income, expense, profit = totals(
        records_qs(driver, car).filter(date__gte=start, date__lte=day)
    )
    return {
        'month': day.strftime('%Y-%m'),
        'start': start,
        'end': day,
        'income': income,
        'expense': expense,
        'profit': profit,
    }


# ---------------------------------------------------------------- probeg / yo'l
@transaction.atomic
def start_trip(driver, km, photo):
    car = driver.active_car
    if car is None:
        raise ServiceError("Avval mashina qo'shing")
    if not (0 <= km <= MAX_KM):
        raise ServiceError("Probeg noto'g'ri")
    if driver.trips.filter(end_km__isnull=True).exists():
        raise ServiceError("Avval joriy yo'lni tugating")

    trip = Trip.objects.create(driver=driver, car=car, start_km=km, start_photo=photo)
    OdometerLog.objects.create(car=car, km=km, photo=trip.start_photo.name, kind='trip_start')
    car.current_km = km
    car.save(update_fields=['current_km'])
    return trip


@transaction.atomic
def finish_trip(driver, trip, km, photo):
    if trip.end_km is not None:
        raise ServiceError("Bu yo'l allaqachon tugagan")
    if km < trip.start_km:
        raise ServiceError(f"Yakuniy ko'rsatkich {trip.start_km} km dan kam bo'lmasin")
    if km > MAX_KM:
        raise ServiceError("Probeg noto'g'ri")

    trip.end_km = km
    if photo is not None:
        trip.end_photo = photo
    trip.finished_at = timezone.now()
    trip.save()

    if trip.car_id:
        OdometerLog.objects.create(
            car=trip.car, km=km, photo=trip.end_photo.name if trip.end_photo else '', kind='trip_end'
        )
        trip.car.current_km = km
        trip.car.save(update_fields=['current_km'])
    return trip


# ---------------------------------------------------------------- umumiy tarix
def car_history(driver, car):
    """Mashinaning to'liq tarixi (yozuvlar + probeg rasmlari), yangisi birinchi.

    Boshqa mashinaning ma'lumoti bu yerga aralashmaydi, shuning uchun yangi
    mashinaning tarixi bo'sh bo'ladi.
    """
    items = [{'type': 'record', 'at': r.created_at, 'obj': r} for r in records_qs(driver, car)]
    if car is not None:
        items += [{'type': 'odometer', 'at': o.created_at, 'obj': o} for o in car.odometer_logs.all()]
    items.sort(key=lambda i: i['at'], reverse=True)
    return items


def car_stats(car):
    qs = car.records.all()
    income, expense, profit = totals(qs)
    return {'income': income, 'expense': expense, 'profit': profit}




# ---------------------------------------------------------------- eslatmalar (qismlar va hujjatlar)
SOON_KM = 500          # "yaqin" chegarasi: kamida 500 km (yoki intervalning 10%)
SOON_DAYS = 30         # "yaqin" chegarasi: 30 kun
MAX_KM_JUMP = 30_000   # probeg bir yozuvda shundan ko'p sakramasin (xato kiritishdan himoya)
STATUS_ORDER = {'overdue': 0, 'soon': 1, 'ok': 2, 'info': 3, 'unknown': 4}
CAR_BOUND_DOCS = ('osago', 'inspection', 'tinting')


def add_months(d, months):
    index = d.month - 1 + months
    year = d.year + index // 12
    month = index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _state(left, soon_limit):
    if left <= 0:
        return 'overdue'
    if left <= soon_limit:
        return 'soon'
    return 'ok'


def _urgency(item):
    return (
        STATUS_ORDER[item['status']],
        item['km_left'] if item['km_left'] is not None else 10 ** 9,
        item['days_left'] if item['days_left'] is not None else 10 ** 9,
    )


def part_status(car, part, log, today=None):
    """Bitta qismning holati: oxirgi almashtirish, keyingisigacha km/kun va status.

    status: overdue (kechikkan) | soon (yaqin) | ok | info (muddati yo'q) | unknown (hali belgilanmagan)
    """
    today = today or timezone.localdate()
    data = {
        'part': part.id, 'slug': part.slug, 'name': part.name,
        'category': part.category, 'category_label': part.get_category_display(),
        'description': part.description,
        'interval_km': part.interval_km, 'interval_months': part.interval_months,
        'log_id': None, 'last_km': None, 'last_date': None,
        'next_km': None, 'next_date': None, 'km_left': None, 'days_left': None,
        'status': 'unknown',
    }
    if log is None:
        return data

    data.update(log_id=log.id, last_km=log.km, last_date=log.date)
    states = []
    if part.interval_km:
        data['next_km'] = log.km + part.interval_km
        data['km_left'] = data['next_km'] - car.current_km
        states.append(_state(data['km_left'], max(SOON_KM, part.interval_km // 10)))
    if part.interval_months:
        data['next_date'] = add_months(log.date, part.interval_months)
        data['days_left'] = (data['next_date'] - today).days
        states.append(_state(data['days_left'], SOON_DAYS))
    data['status'] = min(states, key=STATUS_ORDER.get) if states else 'info'
    return data


def latest_logs(car):
    """{part_id: eng oxirgi ServiceLog}"""
    logs = {}
    for log in car.service_logs.order_by('-date', '-id'):
        logs.setdefault(log.part_id, log)
    return logs


def car_reminders(car, include_unknown=False, today=None):
    logs = latest_logs(car)
    items = [
        part_status(car, part, logs.get(part.id), today)
        for part in ServicePart.objects.filter(is_active=True)
    ]
    if not include_unknown:
        items = [i for i in items if i['status'] != 'unknown']
    items.sort(key=_urgency)
    return items


def document_status(doc, today=None):
    today = today or timezone.localdate()
    days_left = (doc.expires_on - today).days
    status = 'overdue' if days_left < 0 else 'soon' if days_left <= SOON_DAYS else 'ok'
    return {
        'id': doc.id, 'kind': doc.kind, 'kind_label': doc.get_kind_display(),
        'title': doc.title or doc.get_kind_display(), 'car': doc.car_id,
        'expires_on': doc.expires_on, 'days_left': days_left, 'status': status,
    }


def reminders_overview(driver, car, include_unknown=False, today=None):
    """Sayt va bot uchun umumiy eslatmalar: mashina qismlari + hujjatlar."""
    today = today or timezone.localdate()
    parts = car_reminders(car, include_unknown, today) if car else []
    if car:
        docs_qs = driver.documents.filter(Q(car=car) | Q(car__isnull=True))
    else:
        docs_qs = driver.documents.filter(car__isnull=True)
    docs = sorted((document_status(d, today) for d in docs_qs), key=lambda d: d['days_left'])
    statuses = [i['status'] for i in parts + docs]
    return {
        'car': {'id': car.id, 'name': car.name, 'current_km': car.current_km} if car else None,
        'parts': parts,
        'documents': docs,
        'counts': {'overdue': statuses.count('overdue'), 'soon': statuses.count('soon')},
    }


def find_part(part_id):
    part = ServicePart.objects.filter(pk=part_id, is_active=True).first()
    if not part:
        raise ServiceError('Qism topilmadi')
    return part


@transaction.atomic
def mark_service(driver, car, part, km=None, day=None, note=''):
    """Qism almashtirilganini yozadi. km berilmasa mashinaning hozirgi probegi olinadi."""
    if car is None or car.driver_id != driver.id:
        raise ServiceError("Avval mashina qo'shing")
    today = timezone.localdate()
    day = day or today
    if day > today:
        raise ServiceError("Sana kelajakda bo'lishi mumkin emas")

    if km is None:
        km = car.current_km
    if not (0 < km <= MAX_KM):
        raise ServiceError("Probeg noto'g'ri")

    if km > car.current_km:
        if km - car.current_km > MAX_KM_JUMP:
            raise ServiceError(
                f"Kiritilgan probeg hozirgi probegdan ({car.current_km} km) juda katta farq qiladi. "
                "Raqamni tekshiring yoki avval «Yo'lni boshlash» orqali probegni yangilang."
            )
        car.current_km = km
        car.save(update_fields=['current_km'])

    note = ' '.join(str(note or '').split())[:120]
    return ServiceLog.objects.create(car=car, part=part, km=km, date=day, note=note)


def delete_service_log(driver, log_id):
    deleted, _ = ServiceLog.objects.filter(car__driver=driver, pk=log_id).delete()
    return bool(deleted)


def service_history(car, limit=50):
    return list(car.service_logs.select_related('part')[:limit])


def add_document(driver, kind, expires_on, title=''):
    """Hujjat muddatini saqlaydi. OSAGO/ko'rik/tonirovka faol mashinaga bog'lanadi, qayta kiritilsa yangilanadi."""
    if kind not in dict(DocumentReminder.KINDS):
        raise ServiceError("Hujjat turi noto'g'ri")
    today = timezone.localdate()
    if not (today.year - 5 <= expires_on.year <= today.year + 20):
        raise ServiceError("Sana noto'g'ri")
    title = ' '.join(str(title or '').split())[:80]
    if kind == 'other' and not title:
        raise ServiceError('Hujjat nomini yozing')

    car = None
    if kind in CAR_BOUND_DOCS:
        car = driver.active_car
        if car is None:
            raise ServiceError("Avval mashina qo'shing")

    if kind == 'other':
        return DocumentReminder.objects.create(driver=driver, car=None, kind=kind, title=title, expires_on=expires_on)
    doc, _ = DocumentReminder.objects.update_or_create(
        driver=driver, car=car, kind=kind, defaults={'expires_on': expires_on}
    )
    return doc


def delete_document(driver, doc_id):
    deleted, _ = DocumentReminder.objects.filter(driver=driver, pk=doc_id).delete()
    return bool(deleted)    
