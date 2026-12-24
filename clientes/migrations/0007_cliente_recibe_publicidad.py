from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('clientes', '0006_frecuente_desde'),
    ]

    operations = [
        migrations.AddField(
            model_name='cliente',
            name='recibe_publicidad',
            field=models.BooleanField(default=True, help_text='Se desactiva si el cliente se da de baja con el enlace de los correos masivos.', verbose_name='Recibe correos masivos'),
        ),
    ]
