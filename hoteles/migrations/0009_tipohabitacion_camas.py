from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('hoteles', '0008_tamano_cama'),
    ]

    operations = [
        migrations.AddField(
            model_name='tipohabitacion',
            name='camas',
            field=models.CharField(blank=True, help_text='Así aparece en pases y confirmaciones. Ej.: 1 cama matrimonial, 2 camas individuales, 1 matrimonial + 1 individual.', max_length=100, verbose_name='Camas'),
        ),
    ]
