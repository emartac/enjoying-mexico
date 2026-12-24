"""Correos masivos (publicidad o comunicados) a los clientes, con filtros de destinatarios."""
from django.conf import settings
from django.db import models
from django.db.models import Count, Q


class Campania(models.Model):
    BORRADOR, ENVIANDO, TERMINADA = 'borrador', 'enviando', 'terminada'
    ESTADOS = [(BORRADOR, 'Borrador'), (ENVIANDO, 'Enviando'), (TERMINADA, 'Enviado')]

    asunto = models.CharField('Asunto', max_length=150)
    titulo = models.CharField('Título dentro del correo', max_length=150, blank=True,
                              help_text='Opcional. Va en grande al inicio del correo.')
    mensaje = models.TextField(
        'Mensaje',
        help_text='Escribe {nombre} donde quieras el nombre de cada cliente. Deja una línea en blanco entre párrafos.')
    imagen = models.ImageField('Imagen', upload_to='correos/', blank=True,
                               help_text='Opcional: un banner o la foto de un tour (JPG o PNG, de preferencia horizontal).')
    boton_texto = models.CharField('Texto del botón', max_length=60, blank=True, help_text='Ej.: Ver el tour')
    boton_url = models.URLField('Enlace del botón', blank=True, help_text='Ej.: la página del tour en el sitio.')

    # Destinatarios: con "Todos" y sin marcar nada van todos los clientes con correo
    TODOS, ENJOYING, TINGO = 'todos', 'enjoying', 'tingo'
    GRUPOS = [(TODOS, 'Todos'), (ENJOYING, 'Solo Enjoying (sin Tingo)'), (TINGO, 'Solo Tingo')]
    grupo = models.CharField('Clientes', max_length=10, choices=GRUPOS, default=TODOS)
    solo_frecuentes = models.BooleanField('Solo viajeros frecuentes', default=False)
    quitar_no_deseados = models.BooleanField('Quitar a los clientes no deseados', default=True)

    estado = models.CharField('Estado', max_length=10, choices=ESTADOS, default=BORRADOR)
    creada = models.DateTimeField('Creado', auto_now_add=True)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='Creado por', null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    terminada = models.DateTimeField('Terminó de enviarse', null=True, blank=True)

    class Meta:
        ordering = ['-creada']
        verbose_name = 'Correo masivo'
        verbose_name_plural = 'Correos masivos'

    def __str__(self):
        return self.asunto

    def destinatarios(self):
        from .envio import destinatarios
        return destinatarios(self.solo_frecuentes, self.grupo, self.quitar_no_deseados)

    @property
    def filtros_texto(self):
        quienes = {self.TODOS: 'Todos los clientes', self.ENJOYING: 'Clientes Enjoying (sin Tingo)',
                   self.TINGO: 'Clientes Tingo'}.get(self.grupo, 'Todos los clientes')
        if self.solo_frecuentes:
            quienes += ', solo viajeros frecuentes'
        return quienes + (', sin no deseados' if self.quitar_no_deseados else ', incluyendo no deseados')

    def contadores(self):
        return self.envios.aggregate(
            total=Count('pk'),
            enviados=Count('pk', filter=Q(estado=Envio.ENVIADO)),
            errores=Count('pk', filter=Q(estado=Envio.ERROR)),
            pendientes=Count('pk', filter=Q(estado__in=[Envio.PENDIENTE, Envio.PROCESANDO])),
        )


class Envio(models.Model):
    """Un destinatario de un correo masivo (se crean todos al iniciar el envío)."""
    PENDIENTE, PROCESANDO, ENVIADO, ERROR = 'pendiente', 'procesando', 'enviado', 'error'
    ESTADOS = [(PENDIENTE, 'Pendiente'), (PROCESANDO, 'Enviando'), (ENVIADO, 'Enviado'), (ERROR, 'Error')]

    campania = models.ForeignKey(Campania, on_delete=models.CASCADE, related_name='envios')
    cliente = models.ForeignKey('clientes.Cliente', null=True, blank=True, on_delete=models.SET_NULL,
                                related_name='correos_masivos')
    nombre = models.CharField('Nombre', max_length=200)
    email = models.EmailField('Correo')
    estado = models.CharField('Estado', max_length=10, choices=ESTADOS, default=PENDIENTE)
    error = models.CharField('Error', max_length=255, blank=True)
    intento = models.DateTimeField(null=True, blank=True)  # cuándo se tomó para enviarse
    enviado = models.DateTimeField('Enviado', null=True, blank=True)

    class Meta:
        ordering = ['pk']
        verbose_name = 'Destinatario'
        verbose_name_plural = 'Destinatarios'
        constraints = [models.UniqueConstraint(fields=['campania', 'email'], name='correo_unico_por_envio')]

    def __str__(self):
        return f'{self.nombre} <{self.email}>'
