from django.db import migrations, models


def de_casilla_a_grupo(apps, schema_editor):
    """Los correos que tenían "Solo clientes Tingo" quedan en el grupo Tingo; los demás en Todos."""
    Campania = apps.get_model('correos', 'Campania')
    Campania.objects.filter(solo_tingo=True).update(grupo='tingo')


def de_grupo_a_casilla(apps, schema_editor):
    Campania = apps.get_model('correos', 'Campania')
    Campania.objects.filter(grupo='tingo').update(solo_tingo=True)


class Migration(migrations.Migration):

    dependencies = [
        ('correos', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='campania',
            name='grupo',
            field=models.CharField(choices=[('todos', 'Todos'), ('enjoying', 'Solo Enjoying (sin Tingo)'),
                                            ('tingo', 'Solo Tingo')],
                                   default='todos', max_length=10, verbose_name='Clientes'),
        ),
        migrations.RunPython(de_casilla_a_grupo, de_grupo_a_casilla),
        migrations.RemoveField(
            model_name='campania',
            name='solo_tingo',
        ),
    ]
