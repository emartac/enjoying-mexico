from django.db import models
from django.core.validators import MinValueValidator


class TipoHabitacion(models.Model):
    nombre = models.CharField('Nombre', max_length=50)
    capacidad = models.IntegerField('Capacidad máxima (personas)', validators=[MinValueValidator(1)])
    camas = models.CharField(
        'Camas', max_length=100, blank=True,
        help_text='Así aparece en pases y confirmaciones. Ej.: 1 cama matrimonial, '
                  '2 camas individuales, 1 matrimonial + 1 individual.')
    descripcion = models.TextField('Descripción', blank=True)

    class Meta:
        verbose_name = 'Tipo de habitación'
        verbose_name_plural = 'Tipos de habitación'
        ordering = ['capacidad', 'nombre']

    def __str__(self):
        texto = f'{self.nombre} (hasta {self.capacidad} persona{"s" if self.capacidad > 1 else ""})'
        return f'{texto} · {self.camas}' if self.camas else texto


class Habitacion(models.Model):
    TAMANOS_CAMA = [
        ('individual', 'Individual'),
        ('matrimonial', 'Matrimonial'),
        ('queen', 'Queen'),
        ('king', 'King'),
    ]

    nombre_hotel = models.CharField('Hotel', max_length=200)
    tipo = models.ForeignKey(TipoHabitacion, on_delete=models.PROTECT, verbose_name='Tipo de habitación')
    numero = models.CharField('Número / Identificador', max_length=20)
    num_camas = models.PositiveIntegerField('Número de camas', default=1)
    tamano_cama = models.CharField('Tamaño de cama', max_length=20, choices=TAMANOS_CAMA, blank=True)
    descripcion = models.TextField('Descripción adicional', blank=True)
    disponible = models.BooleanField('Disponible', default=True)

    class Meta:
        verbose_name = 'Habitación'
        verbose_name_plural = 'Habitaciones'
        ordering = ['nombre_hotel', 'numero']

    def __str__(self):
        return f'Hab. {self.numero} — {self.tipo.nombre} | {self.nombre_hotel}'

    @property
    def descripcion_camas(self):
        """Las camas del tipo de habitación (ej. '1 matrimonial + 1 individual').
        Si el tipo aún no las tiene, las que se capturaban antes en la habitación."""
        if self.tipo.camas:
            return self.tipo.camas
        n = self.num_camas
        texto = f'{n} cama' + ('s' if n != 1 else '')
        if self.tamano_cama:
            tamano = self.get_tamano_cama_display().lower()
            if n != 1 and tamano in ('individual', 'matrimonial'):
                tamano += 'es'
            texto += f' {tamano}'
        return texto

    @property
    def descripcion_alojamiento(self):
        """Ej. 'Doble Estándar · 1 cama matrimonial'."""
        return f'{self.tipo.nombre} · {self.descripcion_camas}'
