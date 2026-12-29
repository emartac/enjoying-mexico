from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('reservaciones', '0007_marcas_de_envio'),
        ('viajes', '0016_camioneta'),
    ]

    operations = [
        migrations.AddField(
            model_name='clientereservacion',
            name='camioneta',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='viajeros', to='viajes.camioneta', verbose_name='Camioneta'),
        ),
    ]
