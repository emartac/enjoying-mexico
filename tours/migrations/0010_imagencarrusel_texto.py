from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tours', '0009_datos_itinerario'),
    ]

    operations = [
        migrations.AddField(
            model_name='imagencarrusel',
            name='texto',
            field=models.CharField(blank=True, help_text='Opcional, ej.: Villa Iluminada de Atlixco.', max_length=120, verbose_name='Texto sobre la foto'),
        ),
    ]
