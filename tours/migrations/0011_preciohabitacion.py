import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tours', '0010_imagencarrusel_texto'),
    ]

    operations = [
        migrations.CreateModel(
            name='PrecioHabitacion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(help_text='Ej.: Doble, Triple, Cuádruple.', max_length=60, verbose_name='Habitación')),
                ('personas', models.PositiveSmallIntegerField(default=2, verbose_name='Personas')),
                ('camas', models.PositiveSmallIntegerField(default=1, verbose_name='Camas')),
                ('costo', models.DecimalField(decimal_places=2, max_digits=10, verbose_name='Costo normal por persona')),
                ('costo_frecuente', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, verbose_name='Costo viajero frecuente por persona')),
                ('tour', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='precios_habitacion', to='tours.tour')),
            ],
            options={
                'verbose_name': 'Precio por habitación',
                'verbose_name_plural': 'Precios por habitación',
                'ordering': ['personas', 'pk'],
            },
        ),
    ]
