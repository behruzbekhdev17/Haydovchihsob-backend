from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0004_marketplace_listing'),
    ]

    operations = [
        migrations.AddField(
            model_name='marketplacelisting',
            name='phone',
            field=models.CharField(blank=True, max_length=20, default=''),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name='marketplacelisting',
            name='telegram',
            field=models.CharField(blank=True, max_length=100),
        ),
    ]
