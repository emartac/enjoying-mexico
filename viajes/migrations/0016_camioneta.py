from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('viajes', '0015_fecha_limite_automatica'),
    ]

    operations = [
        migrations.CreateModel(
            name='Camioneta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=60, verbose_name='Nombre')),
                ('asientos', models.PositiveSmallIntegerField(default=0, help_text='0 = sin límite.', verbose_name='Asientos para viajeros')),
                ('operador', models.CharField(blank=True, max_length=80, verbose_name='Operador')),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('viaje', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='camionetas', to='viajes.viaje')),
            ],
            options={
                'verbose_name': 'Camioneta',
                'verbose_name_plural': 'Camionetas',
                'ordering': ['orden', 'pk'],
            },
        ),
    ]
