from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Car, DocumentReminder, Driver, MarketplaceListing, Record, Trip
from .services import INCOME_TYPES


def fmt(value):
    return f'{int(value or 0):,}'.replace(',', ' ')


def _sums(qs):
    data = qs.aggregate(
        income=Sum('amount', filter=Q(type__in=INCOME_TYPES)),
        expense=Sum('amount', filter=~Q(type__in=INCOME_TYPES)),
    )
    income = data['income'] or 0
    expense = data['expense'] or 0
    return income, expense, income - expense


def dashboard_callback(request, context):
    today = timezone.localdate()
    month_start = today.replace(day=1)

    # --- bugun va shu oy ---
    t_income, t_expense, t_profit = _sums(Record.objects.filter(date=today))
    m_income, m_expense, m_profit = _sums(Record.objects.filter(date__gte=month_start))

    # --- yuqori kartochkalar ---
    stats = [
        {'title': 'Haydovchilar', 'value': Driver.objects.count(),
         'note': f"Bugun +{Driver.objects.filter(created_at__date=today).count()}", 'icon': 'groups'},
        {'title': 'Mashinalar', 'value': Car.objects.count(),
         'note': f"{Car.objects.filter(is_active=True).count()} tasi faol", 'icon': 'directions_car'},
        {'title': "Bugungi yo'llar", 'value': Trip.objects.filter(started_at__date=today).count(),
         'note': f"Jami {Trip.objects.count()} ta", 'icon': 'route'},
        {'title': "Mashina bozori", 'value': MarketplaceListing.objects.filter(is_active=True).count(),
         'note': "Faol e'lonlar", 'icon': 'storefront'},
    ]

    # --- 7 kunlik daromad/xarajat grafigi ---
    start = today - timedelta(days=6)
    per_day = {
        row['date']: row
        for row in Record.objects.filter(date__gte=start)
        .values('date')
        .annotate(
            income=Sum('amount', filter=Q(type__in=INCOME_TYPES)),
            expense=Sum('amount', filter=~Q(type__in=INCOME_TYPES)),
        )
    }
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        row = per_day.get(d, {})
        days.append({'label': d.strftime('%d.%m'), 'income': row.get('income') or 0,
                     'expense': row.get('expense') or 0})
    biggest = max([x['income'] for x in days] + [x['expense'] for x in days] + [1])
    for x in days:
        x['income_h'] = max(int(x['income'] / biggest * 100), 3)
        x['expense_h'] = max(int(x['expense'] / biggest * 100), 3)
        x['income_fmt'] = fmt(x['income'])
        x['expense_fmt'] = fmt(x['expense'])

    # --- shu oy xarajatlari turlar bo'yicha ---
    labels = dict(Record.TYPES)
    rows = list(
        Record.objects.filter(date__gte=month_start)
        .exclude(type__in=INCOME_TYPES)
        .values('type')
        .annotate(total=Sum('amount'), n=Count('id'))
        .order_by('-total')[:6]
    )
    top = max([r['total'] for r in rows] + [1])
    breakdown = [
        {'name': labels.get(r['type'], r['type']), 'total': fmt(r['total']), 'n': r['n'],
         'width': max(int(r['total'] / top * 100), 4)}
        for r in rows
    ]

    # --- oxirgi qo'shilganlar ---
    recent_drivers = Driver.objects.select_related('user').order_by('-created_at')[:6]
    recent_records = Record.objects.select_related('driver__user', 'car').order_by('-id')[:8]
    recent_rows = [
        {'who': r.driver.user.username, 'type': r.get_type_display(), 'income': r.type in INCOME_TYPES,
         'amount': fmt(r.amount), 'car': r.car.name if r.car else '', 'date': r.date}
        for r in recent_records
    ]

    # --- muddati yaqin hujjatlar ---
    expiring = [
        {'title': d.title or d.get_kind_display(), 'who': d.driver.user.username, 'date': d.expires_on,
         'days': (d.expires_on - today).days}
        for d in DocumentReminder.objects.select_related('driver__user')
        .filter(expires_on__lte=today + timedelta(days=14))
        .order_by('expires_on')[:6]
    ]

    context.update(
        {
            'username': request.user.get_username(),
            'today': today,
            'stats': stats,
            't_income': fmt(t_income), 't_expense': fmt(t_expense), 't_profit': fmt(t_profit),
            'm_income': fmt(m_income), 'm_expense': fmt(m_expense), 'm_profit': fmt(m_profit),
            'days': days,
            'breakdown': breakdown,
            'recent_drivers': recent_drivers,
            'recent_rows': recent_rows,
            'expiring': expiring,
            'auth_users': get_user_model().objects.count(),
        }
    )
    return context
