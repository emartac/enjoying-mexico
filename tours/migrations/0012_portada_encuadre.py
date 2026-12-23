import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tours', '0011_preciohabitacion'),
    ]

    operations = [
        migrations.AddField(
            model_name='tour',
            name='portada_pos_x',
            field=models.PositiveSmallIntegerField(
                default=50,
                help_text='0 = izquierda, 100 = derecha. Decide qué parte se ve en celulares.',
                validators=[django.core.validators.MinValueValidator(0),
                            django.core.validators.MaxValueValidator(100)],
                verbose_name='Encuadre horizontal de la portada (%)'),
        ),
        migrations.AddField(
            model_name='tour',
            name='portada_pos_y',
            field=models.PositiveSmallIntegerField(
                default=50,
                help_text='0 = arriba, 100 = abajo.',
                validators=[django.core.validators.MinValueValidator(0),
                            django.core.validators.MaxValueValidator(100)],
                verbose_name='Encuadre vertical de la portada (%)'),
        ),
    ]
