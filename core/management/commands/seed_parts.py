from django.core.management.base import BaseCommand

from core.models import ServicePart
from core.parts_catalog import PARTS


class Command(BaseCommand):
    help = "Mashina qismlari katalogini yuklaydi. Mavjudlarini o'zgartirmaydi (--update bilan yangilaydi)."

    def add_arguments(self, parser):
        parser.add_argument('--update', action='store_true', help="Mavjud qismlarni ham katalogdagi qiymatga qaytaradi")

    def handle(self, *args, **options):
        created = updated = 0
        for order, (slug, name, category, km, months, description, keywords) in enumerate(PARTS, start=1):
            defaults = {
                'name': name, 'category': category, 'interval_km': km, 'interval_months': months,
                'description': description, 'keywords': keywords, 'order': order,
            }
            if options['update']:
                _, was_created = ServicePart.objects.update_or_create(slug=slug, defaults=defaults)
                updated += 0 if was_created else 1
            else:
                _, was_created = ServicePart.objects.get_or_create(slug=slug, defaults=defaults)
            created += 1 if was_created else 0
        self.stdout.write(self.style.SUCCESS(f"Yangi: {created}, yangilangan: {updated}, jami katalog: {len(PARTS)}"))