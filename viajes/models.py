import datetime
from django.db import models
from django.utils import timezone
from django.core.validators import MinValueValidator


class Viaje(models.Model):
    nombre = models.CharField('Nombre del viaje', max_length=200)
    destino = models.CharField('Destino', max_length=200)
    descripcion = models.TextField('Descripción', blank=True)
    fecha_salida = models.DateField('Fecha de salida')
    fecha_regreso = models.DateField('Fecha de regreso')
    # Solo si son menos que las noches del viaje (por ejemplo, si sale de noche)
    noches_hotel = models.PositiveSmallIntegerField(
        'Noches de alojamiento', null=True, blank=True,
        help_text='Vacío = todas las noches del viaje. Si sale de noche, pon una menos.')
    precio_por_persona = models.DecimalField(
        'Precio por persona (MXN)', max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)], default=0,
    )
    precio_frecuente = models.DecimalField(
        'Precio viajero frecuente por persona (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
    )
    incluye = models.TextField('¿Qué incluye?', blank=True, help_text='Lista de servicios incluidos')
    recomendaciones = models.TextField(
        'Recomendaciones', blank=True,
        help_text='Qué llevar, vestimenta, avisos, etc. Una por renglón. Se envían en el correo de los pases de abordaje.')
    capacidad_maxima = models.PositiveIntegerField('Capacidad máxima de viajeros', default=0)
    costo_cama_extra = models.DecimalField(
        'Costo por cama extra (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
        help_text='Monto fijo por cada cama extra, en los tipos de habitación que la permiten. Se cobra por reservación.')
    imagen_pase = models.ImageField(
        'Imagen para el pase de abordaje', upload_to='viajes/pase/', blank=True,
        help_text='Opcional. Foto horizontal del destino; aparece arriba del pase de abordaje.')
    activo = models.BooleanField('Activo', default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Viaje'
        verbose_name_plural = 'Viajes'
        ordering = ['fecha_salida']

    def __str__(self):
        return f'{self.nombre} — {self.destino} ({self.fecha_salida})'

    DIAS_LIMITE_PAGO = 7

    @property
    def fecha_limite_pago(self):
        """Regla de la agencia: se liquida una semana antes de la salida."""
        return self.fecha_salida - datetime.timedelta(days=self.DIAS_LIMITE_PAGO)

    @property
    def fecha_limite_pago_vigente(self):
        """La fecha límite, o None si ya pasó (no tiene caso recordarla)."""
        limite = self.fecha_limite_pago
        return limite if limite >= timezone.localdate() else None

    @property
    def lista_recomendaciones(self):
        """Una recomendación por renglón, sin viñetas escritas a mano ni renglones vacíos."""
        return [r.strip().lstrip('-•*·').strip() for r in self.recomendaciones.splitlines()
                if r.strip().lstrip('-•*·').strip()]

    @property
    def es_viaje_dia(self):
        return self.fecha_salida == self.fecha_regreso

    def save(self, *args, **kwargs):
        creando = self._state.adding
        super().save(*args, **kwargs)
        # Las reservaciones guardan su check-in y check-out: que sigan a las del viaje
        self.reservaciones.update(fecha_checkin=self.checkin, fecha_checkout=self.checkout)
        # Todo viaje nace con una camioneta; si llena otra, se agrega en "Camionetas"
        if creando and not self.camionetas.exists():
            Camioneta.objects.create(viaje=self, nombre='Camioneta 1', orden=1)

    @property
    def noches_viaje(self):
        return max((self.fecha_regreso - self.fecha_salida).days, 0)

    @property
    def checkin(self):
        """Con menos noches de hotel, las de carretera son las primeras (sale de noche)."""
        if self.noches_hotel and self.noches_hotel < self.noches_viaje:
            return self.fecha_regreso - datetime.timedelta(days=self.noches_hotel)
        return self.fecha_salida

    @property
    def checkout(self):
        return self.fecha_regreso

    @property
    def noches(self):
        """Noches de hotel (no cuenta las que se viaja en carretera)."""
        return max((self.checkout - self.checkin).days, 0)

    @property
    def duracion_dias(self):
        """Días del viaje contando salida y regreso: del 4 al 6 = 3 días."""
        return self.noches_viaje + 1

    @property
    def duracion_texto(self):
        if self.es_viaje_dia:
            return '1 día'
        return f'{self.duracion_dias} días / {self.noches} noche{"s" if self.noches != 1 else ""}'

    @property
    def ocupacion_actual(self):
        return self.reservaciones.exclude(estado='cancelada').values_list(
            'clientes', flat=True
        ).distinct().count()

    def precio_de_tipo(self, tipo_id):
        """Precio por persona de un tipo de habitación en este viaje (o None)."""
        return self.precios.filter(tipo_habitacion_id=tipo_id).first()

    def ocupados_por_habitacion(self, sin_reservacion=None, con_staff=True):
        """Counter {habitacion_id: personas}: viajeros de reservaciones no canceladas
        y staff (coordinador y operador), que también ocupan lugar."""
        from collections import Counter
        from reservaciones.models import ClienteReservacion
        viajeros = (ClienteReservacion.objects
                    .filter(reservacion__viaje=self, reservacion__habitacion__isnull=False)
                    .exclude(reservacion__estado='cancelada'))
        if sin_reservacion:
            viajeros = viajeros.exclude(reservacion_id=sin_reservacion)
        ocupados = Counter(viajeros.values_list('reservacion__habitacion_id', flat=True))
        if con_staff:
            ocupados.update(self.staff.filter(habitacion__isnull=False).values_list('habitacion_id', flat=True))
        return ocupados

    @property
    def cupo_por_habitaciones(self):
        """Lugares para viajeros: capacidad de las habitaciones menos los que usa el staff."""
        habitaciones = [vh.habitacion for vh in self.viaje_habitaciones.select_related('habitacion__tipo')]
        staff = self.staff.filter(habitacion__in=habitaciones).count()
        return max(sum(h.tipo.capacidad for h in habitaciones) - staff, 0)

    @property
    def lugares_disponibles(self):
        if self.capacidad_maxima == 0:
            return None
        return self.capacidad_maxima - self.ocupacion_actual


class ViajeHabitacion(models.Model):
    viaje = models.ForeignKey(Viaje, on_delete=models.CASCADE, related_name='viaje_habitaciones')
    habitacion = models.ForeignKey(
        'hoteles.Habitacion', on_delete=models.PROTECT, verbose_name='Habitación',
        related_name='viaje_habitaciones',
    )
    # Precios antiguos por habitación. Ahora el precio se captura por tipo de
    # habitación (ViajeHabitacionPrecio); estos solo se usan si el viaje no
    # tiene precio para el tipo de la habitación.
    precio_total = models.DecimalField(
        'Precio por persona anterior (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
    )
    precio_frecuente = models.DecimalField(
        'Precio viajero frecuente anterior (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
    )

    class Meta:
        verbose_name = 'Habitación del viaje'
        verbose_name_plural = 'Habitaciones del viaje'
        unique_together = ['viaje', 'habitacion']

    def __str__(self):
        return f'{self.habitacion} — {self.viaje.nombre}'


class StaffViaje(models.Model):
    """Coordinador y operador del viaje, con la habitación donde se hospedan."""
    PUESTOS = [('coordinador', 'Coordinador(a)'), ('operador', 'Operador')]

    viaje = models.ForeignKey(Viaje, on_delete=models.CASCADE, related_name='staff')
    puesto = models.CharField('Puesto', max_length=20, choices=PUESTOS)
    nombre = models.CharField('Nombre', max_length=80, blank=True)
    habitacion = models.ForeignKey(
        'hoteles.Habitacion', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Habitación', related_name='staff',
    )

    class Meta:
        verbose_name = 'Staff del viaje'
        verbose_name_plural = 'Staff del viaje'
        unique_together = ['viaje', 'puesto']
        ordering = ['puesto']

    def __str__(self):
        return f'{self.get_puesto_display()}: {self.nombre}' if self.nombre else self.get_puesto_display()


class Camioneta(models.Model):
    """Unidad de transporte del viaje. Cuando un viaje llena más de una, los viajeros
    se acomodan en cada una arrastrándolos en la página de camionetas."""
    viaje = models.ForeignKey(Viaje, on_delete=models.CASCADE, related_name='camionetas')
    nombre = models.CharField('Nombre', max_length=60)
    asientos = models.PositiveSmallIntegerField(
        'Asientos para viajeros', default=0, help_text='0 = sin límite.')
    operador = models.CharField('Operador', max_length=80, blank=True)
    coordinador = models.CharField('Coordinador(a)', max_length=80, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Camioneta'
        verbose_name_plural = 'Camionetas'
        ordering = ['orden', 'pk']

    def __str__(self):
        return self.nombre


class PuntoAbordaje(models.Model):
    viaje = models.ForeignKey(Viaje, on_delete=models.CASCADE, related_name='puntos_abordaje')
    punto = models.CharField('Punto de abordaje', max_length=200)
    hora_abordaje = models.TimeField('Hora de abordaje')
    hora_salida = models.TimeField('Hora de salida')

    class Meta:
        verbose_name = 'Punto de abordaje'
        verbose_name_plural = 'Puntos de abordaje'
        ordering = ['hora_abordaje']

    def __str__(self):
        return f'{self.punto} — {self.hora_abordaje:%H:%M}'


class ViajeHabitacionPrecio(models.Model):
    viaje = models.ForeignKey(Viaje, on_delete=models.CASCADE, related_name='precios')
    tipo_habitacion = models.ForeignKey(
        'hoteles.TipoHabitacion', on_delete=models.PROTECT, verbose_name='Tipo de habitación'
    )
    precio_por_persona = models.DecimalField(
        'Precio por persona (MXN)', max_digits=10, decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    precio_frecuente = models.DecimalField(
        'Precio viajero frecuente por persona (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
    )

    class Meta:
        verbose_name = 'Precio por tipo de habitación'
        verbose_name_plural = 'Precios por tipo de habitación'
        unique_together = ['viaje', 'tipo_habitacion']

    def __str__(self):
        return f'{self.viaje.nombre} — {self.tipo_habitacion.nombre}: ${self.precio_por_persona}'
