from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Driver(models.Model):
    """Telegram orqali ro'yxatdan o'tgan haydovchi."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='driver')
    telegram_id = models.BigIntegerField(unique=True)
    phone = models.CharField(max_length=20, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reminders_enabled = models.BooleanField(default=True)  # kunlik eslatma yoqilganmi
    last_digest_date = models.DateField(null=True, blank=True)  # oxirgi eslatma yuborilgan sana

    def __str__(self):
        return f'{self.user.username} ({self.phone})'

    @property
    def active_car(self):
        """Hozir tanlangan mashina (yo'q bo'lsa None)."""
        return self.cars.filter(is_active=True).first()


class Car(models.Model):
    """Haydovchining mashinasi. Bittasi "faol" bo'ladi: yozuvlar shu mashinaga ketadi."""

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name='cars')
    name = models.CharField(max_length=60)  # Cobalt, Malibu ...
    year = models.PositiveIntegerField(null=True, blank=True)
    current_km = models.PositiveIntegerField(default=0)  # oxirgi ma'lum probeg
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [
            # Bir haydovchida faqat bitta faol mashina bo'la oladi
            models.UniqueConstraint(
                fields=['driver'], condition=Q(is_active=True), name='one_active_car_per_driver'
            ),
        ]

    def __str__(self):
        return f'{self.name} ({self.driver_id})'


class OdometerLog(models.Model):
    """Mashina probegi tarixi: har bir spidometr rasmi va ko'rsatkichi shu yerda saqlanadi."""

    KINDS = [
        ('car_added', "Mashina qo'shildi"),
        ('trip_start', "Yo'lga chiqdi"),
        ('trip_end', "Yo'l tugadi"),
    ]

    car = models.ForeignKey(Car, on_delete=models.CASCADE, related_name='odometer_logs')
    km = models.PositiveIntegerField()
    photo = models.ImageField(upload_to='odometer/')
    kind = models.CharField(max_length=12, choices=KINDS)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at', '-id']


class Record(models.Model):
    """Daromad (taksi) yoki xarajat (benzin, gaz, moy, yuvish va boshqalar) yozuvi."""

    TYPES = [
        ('taksi', 'Taksi'),
        ('benzin', 'Benzin'),
        ('gaz', 'Gaz'),
        ('moy', 'Moy'),
        ('wash', 'Mashina yuvish'),
        ('repair', 'Ta\'mirlash'),
        ('food', 'Ovqat'),
        ('parking', 'Parkovka'),
        ('toll', 'To\'lovli yo\'l'),
        ('parts', 'Ehtiyot qismlar'),
    ]

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name='records')
    car = models.ForeignKey(Car, null=True, blank=True, on_delete=models.CASCADE, related_name='records')
    type = models.CharField(max_length=10, choices=TYPES)
    amount = models.PositiveIntegerField()
    date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']


class Trip(models.Model):
    """Mashina probegi: yo'lga chiqishdan oldin va keyin spidometr rasmi."""

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name='trips')
    car = models.ForeignKey(Car, null=True, blank=True, on_delete=models.CASCADE, related_name='trips')
    start_km = models.PositiveIntegerField()
    end_km = models.PositiveIntegerField(null=True, blank=True)
    start_photo = models.ImageField(upload_to='trips/')
    end_photo = models.ImageField(upload_to='trips/', null=True, blank=True)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-id']

    @property
    def distance(self):
        return (self.end_km - self.start_km) if self.end_km is not None else 0


class MarketplaceListing(models.Model):
    """Haydovchilar o'rtasidagi mashina e'loni."""

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name='marketplace_listings')
    name = models.CharField(max_length=100)
    plate = models.CharField(max_length=30)
    km = models.PositiveIntegerField()
    price = models.PositiveIntegerField()
    telegram = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.name} ({self.plate})'




class ServicePart(models.Model):
    """Mashina qismi/ish turi katalogi (moy, filtr, tormoz...). Intervallarni admin'dan o'zgartirish mumkin."""

    CATEGORIES = [
        ('engine', 'Dvigatel'),
        ('cooling', 'Sovutish tizimi'),
        ('transmission', 'Transmissiya'),
        ('brakes', 'Tormoz tizimi'),
        ('suspension', 'Osma va rul'),
        ('electric', 'Elektr qismlar'),
        ('body', 'Kuzov va salon'),
    ]

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    category = models.CharField(max_length=16, choices=CATEGORIES)
    description = models.CharField(max_length=200, blank=True)
    interval_km = models.PositiveIntegerField(null=True, blank=True)
    interval_months = models.PositiveIntegerField(null=True, blank=True)
    keywords = models.CharField(max_length=300, blank=True, help_text='Bot matn/ovozdan tanishi uchun, vergul bilan')
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


class ServiceLog(models.Model):
    """Qism qachon va qaysi probegda almashtirilgani."""

    car = models.ForeignKey(Car, on_delete=models.CASCADE, related_name='service_logs')
    part = models.ForeignKey(ServicePart, on_delete=models.PROTECT, related_name='logs')
    km = models.PositiveIntegerField()
    date = models.DateField(default=timezone.localdate)
    note = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['car', 'part'])]

    def __str__(self):
        return f'{self.car_id} · {self.part.name} · {self.km} km'


class DocumentReminder(models.Model):
    """Hujjat muddati: OSAGO, texnik ko'rik, guvohnoma va h.k."""

    KINDS = [
        ('osago', "OSAGO sug'urta"),
        ('inspection', "Texnik ko'rik"),
        ('license', 'Haydovchilik guvohnomasi'),
        ('taxi_permit', 'Taksi litsenziyasi'),
        ('tinting', 'Tonirovka ruxsati'),
        ('other', 'Boshqa hujjat'),
    ]

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name='documents')
    car = models.ForeignKey(Car, null=True, blank=True, on_delete=models.CASCADE, related_name='documents')
    kind = models.CharField(max_length=16, choices=KINDS)
    title = models.CharField(max_length=80, blank=True)  # faqat "boshqa" uchun
    expires_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['expires_on', 'id']

    def __str__(self):
        return f'{self.title or self.get_kind_display()} · {self.expires_on}'        
