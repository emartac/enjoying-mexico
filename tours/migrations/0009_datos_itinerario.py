from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tours', '0008_quitar_pdf_info'),
    ]

    operations = [
        migrations.AddField(
            model_name='tour',
            name='tipo_transporte',
            field=models.CharField(blank=True, help_text='Ej.: Autobús de turismo de 40 pasajeros o camioneta de 20.', max_length=150, verbose_name='Tipo de transporte'),
        ),
        migrations.AddField(
            model_name='tour',
            name='hotel',
            field=models.CharField(blank=True, help_text='Vacío si es viaje de un día.', max_length=150, verbose_name='Hotel'),
        ),
        migrations.AddField(
            model_name='tour',
            name='hotel_url',
            field=models.URLField(blank=True, help_text='Opcional. El nombre del hotel se vuelve un enlace a esta página.', verbose_name='Página del hotel'),
        ),
        migrations.AddField(
            model_name='tour',
            name='tiempo_traslado',
            field=models.CharField(blank=True, help_text='Ej.: 3 horas desde la CDMX con una escala.', max_length=150, verbose_name='Tiempo de traslado'),
        ),
    ]
