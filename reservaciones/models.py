import uuid
import datetime
import unicodedata
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Sum
from django.core.validators import MinValueValidator
from clientes.models import Cliente
from hoteles.models import Habitacion
from viajes.models import Viaje


def _generar_codigo():
    return f'RES-{uuid.uuid4().hex[:8].upper()}'


def _slug_destino(destino):
    nfkd = unicodedata.normalize('NFKD', destino)
    ascii_str = nfkd.encode('ASCII', 'ignore').decode('ASCII')
    letras = ''.join(c for c in ascii_str if c.isalpha())[:3].upper()
    return letras or 'RES'


class Reservacion(models.Model):
    ESTADOS = [
        ('pendiente', 'Pendiente'),
        ('confirmada', 'Confirmada'),
        ('cancelada', 'Cancelada'),
    ]
    AYUDA_ESTADOS = {
        'pendiente': 'Apartada: falta confirmarla (por ejemplo, esperar el anticipo).',
        'confirmada': 'El lugar está asegurado.',
        'cancelada': 'Libera el lugar y ya no cuenta en cobros ni saldos.',
    }

    codigo = models.CharField('Código', max_length=20, unique=True, default=_generar_codigo, editable=False)
    viaje = models.ForeignKey(Viaje, on_delete=models.PROTECT, verbose_name='Viaje', related_name='reservaciones')
    habitacion = models.ForeignKey(Habitacion, on_delete=models.PROTECT, verbose_name='Habitación', related_name='reservaciones', null=True, blank=True)
    clientes = models.ManyToManyField(Cliente, through='ClienteReservacion', verbose_name='Clientes')
    fecha_checkin = models.DateField('Fecha check-in')
    fecha_checkout = models.DateField('Fecha check-out')
    estado = models.CharField(
        'Estado', max_length=20, choices=ESTADOS, default='pendiente',
        help_text='Pendiente: apartada, falta confirmar · Confirmada: lugar asegurado · '
                  'Cancelada: libera el lugar y no cuenta en cobros.')
    costo_cama_extra = models.DecimalField(
        'Costo por cama extra (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
        help_text='Se llena con el costo del viaje; si el viaje no tiene, el que escribas aquí se guarda en el viaje.')
    camas_extra = models.PositiveSmallIntegerField(
        'Camas extra', default=0,
        help_text='Cada cama extra suma su costo al total de la reservación.')
    precio_personalizado = models.DecimalField(
        'Precio personalizado (MXN)', max_digits=10, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
        help_text='Si se llena, este monto reemplaza el cálculo automático.',
    )
    notas = models.TextField('Notas internas', blank=True)
    confirmacion_enviada_en = models.DateTimeField('Confirmación enviada', null=True, blank=True, editable=False)
    pases_enviados_en = models.DateTimeField('Pases enviados', null=True, blank=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Reservación'
        verbose_name_plural = 'Reservaciones'
        ordering = ['-creado']

    def __str__(self):
        return f'{self.codigo} — {self.viaje.destino}'

    def save(self, *args, **kwargs):
        if not self.pk:
            try:
                viaje = self.viaje
                slug = _slug_destino(viaje.destino)
                fecha = viaje.fecha_salida.strftime('%d%m')
                for _ in range(5):
                    sufijo = uuid.uuid4().hex[:4].upper()
                    codigo = f'{slug}-{fecha}-{sufijo}'
                    if not Reservacion.objects.filter(codigo=codigo).exists():
                        self.codigo = codigo
                        break
            except Exception:
                pass
        super().save(*args, **kwargs)
        # Si la reservación cambió de viaje, sus viajeros pasan a una camioneta del nuevo
        cambiados = (ClienteReservacion.objects.filter(reservacion=self, camioneta__isnull=False)
                     .exclude(camioneta__viaje_id=self.viaje_id))
        if cambiados.exists():
            from viajes.camionetas import camioneta_para
            cambiados.update(camioneta=None)
            for cr in self.clientes_reservacion.filter(camioneta__isnull=True):
                cr.camioneta = camioneta_para(self)
                cr.save(update_fields=['camioneta'])

    @property
    def noches(self):
        return (self.fecha_checkout - self.fecha_checkin).days

    @property
    def num_clientes(self):
        return self.clientes.count()

    def precios_unitarios(self):
        """(precio regular, precio frecuente o None) por persona, según habitación o viaje."""
        from decimal import Decimal
        if self.habitacion_id:
            # Precio por persona según el tipo de habitación (Doble, Triple…) en este viaje
            precio = self.viaje.precio_de_tipo(self.habitacion.tipo_id)
            if precio:
                return precio.precio_por_persona, precio.precio_frecuente
            # Respaldo: precio antiguo capturado en la habitación
            from viajes.models import ViajeHabitacion
            vh = ViajeHabitacion.objects.filter(viaje_id=self.viaje_id, habitacion_id=self.habitacion_id).first()
            if not vh or vh.precio_total is None:
                return Decimal(0), None
            return vh.precio_total, vh.precio_frecuente
        return (self.viaje.precio_por_persona or Decimal(0)), self.viaje.precio_frecuente

    def desglose_por_cliente(self):
        """Una fila por pasajero con su tarifa y precio.

        Paga el precio frecuente quien es viajero frecuente vigente a la fecha de
        salida de este viaje (y si el viaje tiene precio frecuente); los demás
        pagan el regular. Sin clientes se estima una persona regular."""
        regular, frecuente = self.precios_unitarios()
        salida = self.viaje.fecha_salida
        filas = []
        for cr in self.clientes_reservacion.select_related('cliente').order_by('-es_titular', 'pk'):
            c = cr.cliente
            vigente = c.frecuente_vigente(salida)
            aplica = vigente and frecuente is not None
            filas.append({
                'cr': cr, 'cliente': c, 'es_titular': cr.es_titular,
                'tarifa': 'Frecuente' if aplica else 'Regular',
                'precio': frecuente if aplica else regular,
                # Marcado como frecuente pero ya venció para este viaje
                'frecuente_vencido': c.viajero_frecuente and not vigente,
            })
        return filas

    def precio_cama_extra(self):
        """(cantidad, costo unitario) de camas extra que se cobran, o (0, 0).

        Usa el costo guardado en la reservación; las antiguas sin costo propio
        toman el del viaje."""
        from decimal import Decimal
        costo = self.costo_cama_extra if self.costo_cama_extra is not None else self.viaje.costo_cama_extra
        if self.camas_extra and costo is not None and self.habitacion_id:
            return self.camas_extra, costo
        return 0, Decimal(0)

    def desglose_precio(self):
        """Renglones agrupados del cálculo (para resúmenes cortos)."""
        filas = self.desglose_por_cliente()
        renglones = []
        if filas:
            for tarifa, etiqueta in (('Regular', 'Precio regular'), ('Frecuente', 'Viajero frecuente')):
                grupo = [f for f in filas if f['tarifa'] == tarifa]
                if grupo:
                    renglones.append({'etiqueta': etiqueta, 'cantidad': len(grupo),
                                      'unitario': grupo[0]['precio'],
                                      'subtotal': sum((f['precio'] for f in grupo), 0)})
        else:
            regular, _ = self.precios_unitarios()
            renglones.append({'etiqueta': 'Precio regular', 'cantidad': 1,
                              'unitario': regular, 'subtotal': regular})
        camas, costo = self.precio_cama_extra()
        if camas:
            renglones.append({'etiqueta': 'Cama extra', 'cantidad': camas,
                              'unitario': costo, 'subtotal': costo * camas})
        return renglones

    @property
    def costo_habitacion(self):
        if self.precio_personalizado is not None:
            return self.precio_personalizado
        return sum((r['subtotal'] for r in self.desglose_precio()), 0)

    @property
    def titular(self):
        cr = self.clientes_reservacion.filter(es_titular=True).select_related('cliente').first()
        return cr.cliente if cr else None

    @property
    def costo_viaje(self):
        return 0

    @property
    def total(self):
        return self.costo_habitacion + self.costo_viaje

    @property
    def total_pagado(self):
        result = self.pagos.filter(estado='completado').aggregate(total=Sum('monto'))['total']
        return result or 0

    @property
    def saldo_pendiente(self):
        return self.total - self.total_pagado


class ClienteReservacion(models.Model):
    reservacion = models.ForeignKey(Reservacion, on_delete=models.CASCADE, related_name='clientes_reservacion')
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT)
    es_titular = models.BooleanField('Es titular', default=False)
    # En qué camioneta va (cuando el viaje lleva más de una); vacío = sin asignar
    camioneta = models.ForeignKey(
        'viajes.Camioneta', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Camioneta', related_name='viajeros')

    class Meta:
        verbose_name = 'Cliente en reservación'
        verbose_name_plural = 'Clientes en reservación'
        unique_together = ['reservacion', 'cliente']

    def __str__(self):
        return f'{self.cliente} en {self.reservacion.codigo}'

    def save(self, *args, **kwargs):
        # Cada viajero nuevo entra solo a una camioneta del viaje (normalmente la única)
        if self._state.adding and self.camioneta_id is None:
            from viajes.camionetas import camioneta_para
            self.camioneta = camioneta_para(self.reservacion)
        super().save(*args, **kwargs)


def almacenamiento_privado():
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


def _ruta_comprobante(instance, filename):
    # Nombre aleatorio: no se puede adivinar ni choca con otros archivos
    hoy = datetime.date.today()
    return f'comprobantes/{hoy:%Y/%m}/{uuid.uuid4().hex}.jpg'


class Pago(models.Model):
    METODOS = [
        ('efectivo', 'Efectivo'),
        ('tarjeta_credito', 'Tarjeta de crédito'),
        ('tarjeta_debito', 'Tarjeta de débito'),
        ('transferencia', 'Transferencia bancaria'),
        ('paypal', 'PayPal'),
        ('otro', 'Otro'),
    ]
    ESTADOS = [
        ('pendiente', 'Pendiente'),
        ('completado', 'Completado'),
        ('fallido', 'Fallido'),
        ('reembolsado', 'Reembolsado'),
    ]

    reservacion = models.ForeignKey(
        Reservacion, on_delete=models.CASCADE,
        related_name='pagos', verbose_name='Reservación',
    )
    monto = models.DecimalField('Monto (MXN)', max_digits=10, decimal_places=2, validators=[MinValueValidator(0.01)])
    fecha = models.DateField('Fecha del pago')
    metodo = models.CharField('Método de pago', max_length=20, choices=METODOS)
    estado = models.CharField('Estado', max_length=20, choices=ESTADOS, default='completado')
    referencia = models.CharField('Referencia / Comprobante', max_length=100, blank=True)
    notas = models.TextField('Notas', blank=True)
    comprobante = models.ImageField(
        'Comprobante', upload_to=_ruta_comprobante, storage=almacenamiento_privado,
        blank=True, help_text='Imagen PNG o JPG. Se reduce automáticamente para ahorrar espacio.')
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Pago'
        verbose_name_plural = 'Pagos'
        ordering = ['-fecha']

    def __str__(self):
        return f'${self.monto} — {self.reservacion.codigo}'
