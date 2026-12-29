from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('viajes', '0016_camioneta'),
    ]

    operations = [
        migrations.AddField(
            model_name='camioneta',
            name='coordinador',
            field=models.CharField(blank=True, max_length=80, verbose_name='Coordinador(a)'),
        ),
    ]
