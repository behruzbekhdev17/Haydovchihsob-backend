from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.utils import timezone
from django.utils.html import format_html
from unfold.admin import ModelAdmin
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from rest.models import User as OldUser

from .models import (
    Car,
    DocumentReminder,
    Driver,
    MarketplaceListing,
    OdometerLog,
    Record,
    ServiceLog,
    ServicePart,
    Trip,
)

User = get_user_model()


def money(value):
    """1500000 -> '1 500 000 so'm'"""
    return f'{value:,}'.replace(',', ' ') + " so'm"


def thumb(image, size=56):
    if not image:
        return '-'
    return format_html(
        '<img src="{}" style="width:{}px;height:{}px;object-fit:cover;border-radius:10px;">',
        image.url,
        size,
        size,
    )


# ---------- Django foydalanuvchi va guruhlar (Unfold dizaynida) ----------
for _model in (User, Group, OldUser):
    try:
        admin.site.unregister(_model)
    except admin.sites.NotRegistered:
        pass


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    list_display = ('username', 'first_name', 'last_name', 'is_active', 'is_staff', 'date_joined')
    list_filter = ('is_active', 'is_staff', 'is_superuser')
    search_fields = ('username', 'first_name', 'last_name')
    ordering = ('-date_joined',)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    pass


# ---------- Haydovchilar ----------
@admin.register(Driver)
class DriverAdmin(ModelAdmin):
    list_display = ('user', 'phone', 'telegram_id', 'cars_count', 'reminders_enabled', 'created_at')
    list_filter = ('reminders_enabled', 'created_at')
    search_fields = ('user__username', 'phone', 'telegram_id')
    list_select_related = ('user',)
    date_hierarchy = 'created_at'
    readonly_fields = ('created_at',)
    list_per_page = 25

    @display(description='Mashinalar')
    def cars_count(self, obj):
        return obj.cars.count()


@admin.register(Car)
class CarAdmin(ModelAdmin):
    list_display = ('name', 'year', 'driver', 'current_km_fmt', 'is_active', 'created_at')
    list_filter = ('is_active', 'year')
    search_fields = ('name', 'driver__user__username', 'driver__phone')
    list_select_related = ('driver', 'driver__user')
    autocomplete_fields = ('driver',)
    list_per_page = 25

    @display(description='Probeg', ordering='current_km')
    def current_km_fmt(self, obj):
        return f'{obj.current_km:,}'.replace(',', ' ') + ' km'


@admin.register(Record)
class RecordAdmin(ModelAdmin):
    list_display = ('kind_label', 'type', 'amount_fmt', 'driver', 'car', 'date')
    list_filter = ('type', 'date')
    search_fields = ('driver__user__username', 'driver__phone', 'car__name')
    list_select_related = ('driver', 'driver__user', 'car')
    date_hierarchy = 'date'
    autocomplete_fields = ('driver', 'car')
    list_per_page = 30

    @display(
        description='Turi',
        label={'Daromad': 'success', 'Xarajat': 'danger'},
    )
    def kind_label(self, obj):
        return 'Daromad' if obj.type == 'taksi' else 'Xarajat'

    @display(description='Summa', ordering='amount')
    def amount_fmt(self, obj):
        return money(obj.amount)


@admin.register(Trip)
class TripAdmin(ModelAdmin):
    list_display = ('driver', 'car', 'start_km', 'end_km', 'distance_fmt', 'start_img', 'end_img', 'started_at')
    list_filter = ('started_at',)
    search_fields = ('driver__user__username', 'driver__phone', 'car__name')
    list_select_related = ('driver', 'driver__user', 'car')
    date_hierarchy = 'started_at'
    list_per_page = 25

    @display(description='Masofa')
    def distance_fmt(self, obj):
        return f'{obj.distance} km' if obj.end_km is not None else 'yo\'lda'

    @display(description='Boshlanish')
    def start_img(self, obj):
        return thumb(obj.start_photo)

    @display(description='Tugash')
    def end_img(self, obj):
        return thumb(obj.end_photo)


@admin.register(OdometerLog)
class OdometerLogAdmin(ModelAdmin):
    list_display = ('car', 'km', 'kind', 'photo_img', 'created_at')
    list_filter = ('kind', 'created_at')
    search_fields = ('car__name', 'car__driver__user__username')
    list_select_related = ('car',)
    list_per_page = 25

    @display(description='Rasm')
    def photo_img(self, obj):
        return thumb(obj.photo)


@admin.register(MarketplaceListing)
class MarketplaceListingAdmin(ModelAdmin):
    list_display = ('name', 'plate', 'km', 'price_fmt', 'driver', 'phone', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'plate', 'phone', 'telegram', 'driver__user__username')
    list_select_related = ('driver', 'driver__user')
    list_per_page = 25

    @display(description='Narx', ordering='price')
    def price_fmt(self, obj):
        return money(obj.price)


# ---------- Texnik xizmat ----------
@admin.register(ServicePart)
class ServicePartAdmin(ModelAdmin):
    list_display = ('name', 'category', 'interval_km', 'interval_months', 'is_active', 'order')
    list_editable = ('interval_km', 'interval_months', 'is_active', 'order')
    list_filter = ('category', 'is_active')
    search_fields = ('name', 'slug', 'keywords')
    prepopulated_fields = {'slug': ('name',)}
    list_per_page = 50


@admin.register(ServiceLog)
class ServiceLogAdmin(ModelAdmin):
    list_display = ('car', 'part', 'km', 'date')
    list_filter = ('part__category', 'part', 'date')
    search_fields = ('car__name', 'part__name')
    list_select_related = ('car', 'part')
    date_hierarchy = 'date'
    list_per_page = 30


@admin.register(DocumentReminder)
class DocumentReminderAdmin(ModelAdmin):
    list_display = ('title_or_kind', 'driver', 'car', 'expires_on', 'status')
    list_filter = ('kind', 'expires_on')
    search_fields = ('driver__user__username', 'driver__phone', 'title')
    list_select_related = ('driver', 'driver__user', 'car')
    list_per_page = 30

    @display(description='Hujjat')
    def title_or_kind(self, obj):
        return obj.title or obj.get_kind_display()

    @display(
        description='Holati',
        label={"Muddati o'tgan": 'danger', 'Tez orada': 'warning', 'Amalda': 'success'},
    )
    def status(self, obj):
        days = (obj.expires_on - timezone.localdate()).days
        if days < 0:
            return "Muddati o'tgan"
        if days <= 14:
            return 'Tez orada'
        return 'Amalda'


# ---------- Eski "rest" ilovasi ----------
@admin.register(OldUser)
class OldUserAdmin(ModelAdmin):
    list_display = ('name', 'age', 'created_at')
    search_fields = ('name',)
