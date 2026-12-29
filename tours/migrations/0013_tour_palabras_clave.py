from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tours', '0012_portada_encuadre'),
    ]

    operations = [
        migrations.AddField(
            model_name='tour',
            name='palabras_clave',
            field=models.CharField(blank=True, help_text='No se ven en la página; ayudan a que encuentren el tour en el buscador. Solo las que no estén ya en el texto, separadas por comas, ej.: mariposas, bosque, nieve.', max_length=300, verbose_name='Palabras clave para el buscador'),
        ),
    ]
