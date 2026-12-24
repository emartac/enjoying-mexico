import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('clientes', '0007_cliente_recibe_publicidad'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Campania',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('asunto', models.CharField(max_length=150, verbose_name='Asunto')),
                ('titulo', models.CharField(blank=True, help_text='Opcional. Va en grande al inicio del correo.', max_length=150, verbose_name='Título dentro del correo')),
                ('mensaje', models.TextField(help_text='Escribe {nombre} donde quieras el nombre de cada cliente. Deja una línea en blanco entre párrafos.', verbose_name='Mensaje')),
                ('imagen', models.ImageField(blank=True, help_text='Opcional: un banner o la foto de un tour (JPG o PNG, de preferencia horizontal).', upload_to='correos/', verbose_name='Imagen')),
                ('boton_texto', models.CharField(blank=True, help_text='Ej.: Ver el tour', max_length=60, verbose_name='Texto del botón')),
                ('boton_url', models.URLField(blank=True, help_text='Ej.: la página del tour en el sitio.', verbose_name='Enlace del botón')),
                ('solo_frecuentes', models.BooleanField(default=False, verbose_name='Solo viajeros frecuentes')),
                ('solo_tingo', models.BooleanField(default=False, verbose_name='Solo clientes Tingo')),
                ('quitar_no_deseados', models.BooleanField(default=True, verbose_name='Quitar a los clientes no deseados')),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('enviando', 'Enviando'), ('terminada', 'Enviado')], default='borrador', max_length=10, verbose_name='Estado')),
                ('creada', models.DateTimeField(auto_now_add=True, verbose_name='Creado')),
                ('terminada', models.DateTimeField(blank=True, null=True, verbose_name='Terminó de enviarse')),
                ('creada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Creado por')),
            ],
            options={
                'verbose_name': 'Correo masivo',
                'verbose_name_plural': 'Correos masivos',
                'ordering': ['-creada'],
            },
        ),
        migrations.CreateModel(
            name='Envio',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=200, verbose_name='Nombre')),
                ('email', models.EmailField(max_length=254, verbose_name='Correo')),
                ('estado', models.CharField(choices=[('pendiente', 'Pendiente'), ('procesando', 'Enviando'), ('enviado', 'Enviado'), ('error', 'Error')], default='pendiente', max_length=10, verbose_name='Estado')),
                ('error', models.CharField(blank=True, max_length=255, verbose_name='Error')),
                ('intento', models.DateTimeField(blank=True, null=True)),
                ('enviado', models.DateTimeField(blank=True, null=True, verbose_name='Enviado')),
                ('campania', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='envios', to='correos.campania')),
                ('cliente', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='correos_masivos', to='clientes.cliente')),
            ],
            options={
                'verbose_name': 'Destinatario',
                'verbose_name_plural': 'Destinatarios',
                'ordering': ['pk'],
                'constraints': [models.UniqueConstraint(fields=('campania', 'email'), name='correo_unico_por_envio')],
            },
        ),
    ]
