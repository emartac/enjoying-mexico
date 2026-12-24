import datetime

from django.db import models


def un_anio_despues(fecha):
    try:
        return fecha.replace(year=fecha.year + 1)
    except ValueError:  # 29 de febrero
        return fecha.replace(year=fecha.year + 1, day=28)


class Cliente(models.Model):
    TIPO_DOC = [
        ('pasaporte', 'Pasaporte'),
        ('dni', 'DNI / INE'),
        ('cedula', 'Cédula'),
        ('otro', 'Otro'),
    ]

    nombre = models.CharField('Nombre', max_length=100)
    apellido = models.CharField('Apellido', max_length=100)
    email = models.EmailField('Correo electrónico', unique=True, null=True, blank=True)
    telefono = models.CharField('Teléfono', max_length=25, blank=True)
    tipo_documento = models.CharField('Tipo de documento', max_length=20, choices=TIPO_DOC, default='pasaporte', blank=True)
    numero_documento = models.CharField('Número de documento', max_length=50, blank=True)
    fecha_nacimiento = models.DateField('Fecha de nacimiento', null=True, blank=True, editable=False)
    nacionalidad = models.CharField('Nacionalidad', max_length=100, blank=True)
    direccion = models.TextField('Dirección', blank=True)
    viajero_frecuente = models.BooleanField(
        'Viajero frecuente', default=False,
        help_text='Se pierde si pasa más de un año sin viajar.')
    frecuente_desde = models.DateField(
        'Frecuente desde', null=True, blank=True, editable=False,
        help_text='Fecha en que se marcó como viajero frecuente. Vacía = desde antes de esta regla.')
    es_tingo = models.BooleanField('Tingo', default=False)
    no_deseado = models.BooleanField('Cliente no deseado', default=False)
    motivo_no_deseado = models.CharField('Motivo (no deseado)', max_length=255, blank=True)
    recibe_publicidad = models.BooleanField(
        'Recibe correos masivos', default=True,
        help_text='Se desactiva si el cliente se da de baja con el enlace de los correos masivos.')
    notas = models.TextField('Notas internas', blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cliente'
        verbose_name_plural = 'Clientes'
        ordering = ['apellido', 'nombre']

    def __str__(self):
        return f'{self.nombre} {self.apellido}'

    @property
    def datos_contacto_completos(self):
        """El titular de una reservación necesita correo y teléfono."""
        return bool(self.email and self.telefono)

    @property
    def datos_faltantes(self):
        return [n for n, v in (('correo', self.email), ('teléfono', self.telefono)) if not v]

    @property
    def nombre_completo(self):
        return f'{self.nombre} {self.apellido}'

    def save(self, *args, **kwargs):
        # Al marcarlo como frecuente empieza a contar de nuevo
        if self.viajero_frecuente:
            antes = Cliente.objects.filter(pk=self.pk).values_list('viajero_frecuente', flat=True).first() if self.pk else False
            if not antes:
                self.frecuente_desde = datetime.date.today()
        else:
            self.frecuente_desde = None
        super().save(*args, **kwargs)

    def ultimo_viaje(self):
        """Último viaje (no cancelado) que ya salió, o None."""
        from viajes.models import Viaje
        ids = (self.clientereservacion_set.exclude(reservacion__estado='cancelada')
               .values_list('reservacion__viaje_id', flat=True))
        return (Viaje.objects.filter(pk__in=ids, fecha_salida__lte=datetime.date.today())
                .order_by('-fecha_salida').first())

    # ── Viajero frecuente: vence si pasa más de un año sin viajar ──────────
    def _viajes_hasta(self, fecha):
        """[(salida, regreso)] de sus viajes no cancelados que terminaron antes de `fecha`,
        contando solo los que salieron después de que se marcó como frecuente."""
        from reservaciones.models import ClienteReservacion
        qs = (ClienteReservacion.objects
              .filter(cliente=self, reservacion__viaje__fecha_regreso__lt=fecha)
              .exclude(reservacion__estado='cancelada'))
        if self.frecuente_desde:
            qs = qs.filter(reservacion__viaje__fecha_salida__gte=self.frecuente_desde)
        return sorted(set(qs.values_list('reservacion__viaje__fecha_salida',
                                         'reservacion__viaje__fecha_regreso')))

    def vencimiento_frecuente(self, fecha=None):
        """Fecha en que pierde (o perdió) la condición de frecuente, vista en `fecha`.

        None si no es frecuente o si aún no tiene viajes (sigue vigente hasta su
        primer viaje). Si en algún momento pasó más de un año entre un viaje y
        el siguiente, la condición venció al cumplirse ese año."""
        if not self.viajero_frecuente:
            return None
        fecha = fecha or datetime.date.today()
        viajes = self._viajes_hasta(fecha)
        if not viajes:
            return None
        for (_, regreso), (salida_sig, _) in zip(viajes, viajes[1:]):
            if salida_sig > un_anio_despues(regreso):
                return un_anio_despues(regreso)
        return un_anio_despues(viajes[-1][1])

    def frecuente_vigente(self, fecha=None):
        """¿Le toca precio de viajero frecuente en un viaje que sale en `fecha`?"""
        if not self.viajero_frecuente:
            return False
        fecha = fecha or datetime.date.today()
        vence = self.vencimiento_frecuente(fecha)
        return vence is None or fecha <= vence

    @property
    def estado_frecuente(self):
        """Para mostrar: None, ('vigente', vence|None) o ('vencido', fecha)."""
        if not self.viajero_frecuente:
            return None
        hoy = datetime.date.today()
        vence = self.vencimiento_frecuente(hoy)
        if vence is not None and hoy > vence:
            return ('vencido', vence)
        return ('vigente', vence)
