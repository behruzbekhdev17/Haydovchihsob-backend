from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0002_cars_and_odometer'),
    ]

    operations = [
        migrations.AlterField(
            model_name='record',
            name='type',
            field=models.CharField(
                choices=[
                    ('taksi', 'Taksi'),
                    ('benzin', 'Benzin'),
                    ('gaz', 'Gaz'),
                    ('moy', 'Moy'),
                    ('wash', 'Mashina yuvish'),
                    ('repair', "Ta'mirlash"),
                    ('food', 'Ovqat'),
                    ('parking', 'Parkovka'),
                    ('toll', "To'lovli yo'l"),
                    ('parts', 'Ehtiyot qismlar'),
                ],
                max_length=10,
            ),
        ),
    ]
