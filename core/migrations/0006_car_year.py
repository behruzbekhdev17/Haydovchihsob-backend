from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_marketplace_phone'),
    ]

    operations = [
        migrations.AddField(
            model_name='car',
            name='year',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
