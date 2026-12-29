import re
import unicodedata
import datetime
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import capfirst, slugify

MESES_ES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
            'septiembre', 'octubre', 'noviembre', 'diciembre']


def _slug(texto):
    texto = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode('ascii')
    return slugify(texto)


# Hora dentro de una línea de "Lugar de salida": 7:00, 07:00 AM, 7.30 pm, 19:00 hrs
# El sufijo no debe seguir de letras, para no tomar "7:00 Ameca" como "7:00 AM" + "eca"
_HORA = re.compile(r'(?<![\d:.])(\d{1,2})[:.](\d{2})(?!\d)\s*'
                   r'((?:[ap]\.?\s?m\.?|hrs?\.?|h)(?![a-záéíóúñ]))?', re.I)
_SEPARADORES = ' -–—|,:;·'


def separar_punto_salida(linea):
    """'Estadio Azteca - 07:00 AM' → ('Estadio Azteca', '07:00 AM'). Sin hora → (lugar, '')."""
    linea = ' '.join(linea.split())
    m = _HORA.search(linea)
    if not m:
        return linea.strip(_SEPARADORES), ''
    sufijo = (m.group(3) or '').lower().replace('.', '').replace(' ', '')
    sufijo = {'am': 'AM', 'pm': 'PM'}.get(sufijo, 'h' if sufijo else '')
    hora = f'{m.group(1)}:{m.group(2)} {sufijo}'.strip()
    lugar = f'{linea[:m.start()]} {linea[m.end():]}'
    lugar = re.sub(r'\s+a\s+las?\s*$', '', lugar.strip(_SEPARADORES), flags=re.I)
    return ' '.join(lugar.split()).strip(_SEPARADORES), hora

# Duración escrita a mano ("1 Día", "4 días / 3 noches", "Fin de semana: 2 noches") → número de días
_DIAS = re.compile(r'(\d+)\s*d[ií]as?', re.I)
_NOCHES = re.compile(r'(\d+)\s*noches?', re.I)

DURACIONES = [  # (clave, nombre para el filtro de la portada)
    ('un-dia', 'Un día'),
    ('fin-de-semana', 'Fin de semana (2 o 3 días)'),
    ('varios-dias', 'Varios días (4 o más)'),
]


def dias_de_duracion(texto):
    """Días que dura el viaje según el texto de "Duración", o None si no se entiende."""
    m = _DIAS.search(texto or '')
    if m:
        return int(m.group(1))
    m = _NOCHES.search(texto or '')
    return int(m.group(1)) + 1 if m else None


def clave_duracion(texto):
    dias = dias_de_duracion(texto)
    if dias is None:
        return ''
    return 'un-dia' if dias <= 1 else 'fin-de-semana' if dias <= 3 else 'varios-dias'


def renglones(texto):
    """Un elemento por renglón, sin vacíos y empezando con mayúscula."""
    return [capfirst(l.strip()) for l in (texto or '').splitlines() if l.strip()]


class Tour(models.Model):
    titulo = models.CharField('Título', max_length=200)
    slug = models.SlugField(max_length=200, unique=True, blank=True)
    duracion = models.CharField('Duración', max_length=100, help_text='Ej: 1 Día, 2 Días / 1 Noche')
    lugar_salida = models.TextField('Lugar de salida', help_text='Un lugar por línea')
    inicio_registro = models.CharField('Inicio de registro', max_length=50, help_text='Ej: 06:30 AM')
    hora_salida = models.CharField('Hora de salida', max_length=50, help_text='Ej: 07:00 AM')
    hora_regreso = models.CharField('Hora / fecha de regreso', max_length=100, help_text='Ej: 10:30 PM')
    titulo_descripcion = models.CharField('Título de la descripción', max_length=200)
    descripcion = models.TextField('Descripción')
    palabras_clave = models.CharField(
        'Palabras clave para el buscador', max_length=300, blank=True,
        help_text='No se ven en la página; ayudan a que encuentren el tour en el buscador. '
                  'Solo las que no estén ya en el texto, separadas por comas, ej.: mariposas, bosque, nieve.')
    costo = models.DecimalField('Costo', max_digits=10, decimal_places=2)
    costo_frecuente = models.DecimalField('Costo viajero frecuente', max_digits=10, decimal_places=2,
                                          null=True, blank=True)
    anticipo = models.DecimalField('Anticipo por persona', max_digits=10, decimal_places=2,
                                   null=True, blank=True,
                                   help_text='Monto para apartar un lugar. Aparece en el sitio y en el PDF.')
    incluye = models.TextField('Incluye', help_text='Un elemento por línea')
    no_incluye = models.TextField('No incluye', help_text='Un elemento por línea')
    imagen_principal = models.ImageField('Imagen principal (portada)', upload_to='tours/principal/')
    portada_pos_x = models.PositiveSmallIntegerField(
        'Encuadre horizontal de la portada (%)', default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text='0 = izquierda, 100 = derecha. Decide qué parte se ve en celulares.')
    portada_pos_y = models.PositiveSmallIntegerField(
        'Encuadre vertical de la portada (%)', default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text='0 = arriba, 100 = abajo.')
    imagen_index = models.ImageField('Imagen para el índice', upload_to='tours/index/')
    texto_automatico = models.BooleanField(
        'Poner logo, título y fecha sobre la imagen del índice', default=True,
        help_text='Sube solo la foto: el logo, el título y la próxima fecha se agregan automáticamente. '
                  'Desactívalo si la imagen ya trae el texto.')
    titulo_tarjeta = models.CharField(
        'Título corto para la tarjeta', max_length=60, blank=True,
        help_text='Opcional. Si lo dejas vacío se usa el título del tour.')
    subtitulo_tarjeta = models.CharField(
        'Texto secundario de la tarjeta', max_length=80, blank=True,
        help_text='Opcional. Aparece debajo del título en letras pequeñas, ej. "Guanajuato" o "Minas de tiza y Tlaxcala".')
    color_fecha = models.CharField(
        'Color de la cinta de la fecha', max_length=7, default='#c94488')
    SOMBREADO = [('suave', 'Suave'), ('normal', 'Normal'), ('fuerte', 'Fuerte')]
    sombreado = models.CharField(
        'Sombreado sobre la foto', max_length=10, choices=SOMBREADO, default='normal',
        help_text='Usa "Fuerte" si la foto es muy clara y el texto no se lee bien.')
    imagen_incluye = models.ImageField('Imagen sección incluye', upload_to='tours/incluye/', blank=True)
    imagen_itinerario = models.ImageField('Imagen itinerario', upload_to='tours/itinerario/', blank=True)
    # Datos que encabezan el itinerario desplegable de la página del tour
    tipo_transporte = models.CharField(
        'Tipo de transporte', max_length=150, blank=True,
        help_text='Ej.: Autobús de turismo de 40 pasajeros o camioneta de 20.')
    hotel = models.CharField('Hotel', max_length=150, blank=True, help_text='Vacío si es viaje de un día.')
    hotel_url = models.URLField('Página del hotel', blank=True,
                                help_text='Opcional. El nombre del hotel se vuelve un enlace a esta página.')
    tiempo_traslado = models.CharField(
        'Tiempo de traslado', max_length=150, blank=True,
        help_text='Ej.: 3 horas desde la CDMX con una escala.')
    activo = models.BooleanField('Publicado', default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Tour'
        verbose_name_plural = 'Tours'
        ordering = ['titulo']

    def __str__(self):
        return self.titulo

    def save(self, *args, **kwargs):
        if not self.slug:
            base = _slug(self.titulo)
            slug, n = base, 1
            while Tour.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f'{base}-{n}'
                n += 1
            self.slug = slug
        # Fotos recién subidas: reducidas y comprimidas para que el sitio cargue rápido
        from .imagenes import MAX_LADO, optimizar_subida
        for campo in ('imagen_principal', 'imagen_index', 'imagen_incluye', 'imagen_itinerario'):
            optimizar_subida(getattr(self, campo), MAX_LADO[campo])
        super().save(*args, **kwargs)

    @property
    def texto_busqueda(self):
        """Todo lo que el buscador del sitio revisa, en minúsculas y sin acentos
        (así "Tolantongó" y "tolantongo" dan lo mismo; la ñ queda como n, igual que en el buscador)."""
        partes = [self.titulo, self.titulo_tarjeta, self.subtitulo_tarjeta, self.titulo_descripcion,
                  self.descripcion, self.incluye, self.hotel, self.palabras_clave]
        for dia in self.itinerario.all():
            partes += [dia.titulo, dia.actividades]
        texto = unicodedata.normalize('NFKD', ' '.join(p for p in partes if p))
        texto = ''.join(c for c in texto if not unicodedata.combining(c)).lower()
        return ' '.join(re.sub(r'[^a-z0-9]+', ' ', texto).split())

    @property
    def puntos_salida(self):
        """Lista de {'lugar', 'hora'} a partir de 'Lugar de salida' (una línea por punto)."""
        puntos = []
        for linea in self.lugar_salida.splitlines():
            if linea.strip():
                lugar, hora = separar_punto_salida(linea)
                puntos.append({'lugar': capfirst(lugar or linea.strip()), 'hora': hora})
        return puntos

    @property
    def proximas_fechas(self):
        hoy = datetime.date.today()
        return self.fechas.filter(fecha__gte=hoy).order_by('fecha')

    @property
    def ultima_fecha(self):
        return self.fechas.order_by('fecha').last()

    @property
    def texto_fecha_tarjeta(self):
        """Fechas próximas del mismo mes, ej. '16 de mayo' o '16 y 23 de mayo'."""
        fechas = list(self.proximas_fechas)
        if not fechas:
            return ''
        primera = fechas[0].fecha
        dias = [str(f.fecha.day) for f in fechas
                if (f.fecha.year, f.fecha.month) == (primera.year, primera.month)]
        dias = list(dict.fromkeys(dias))
        texto = dias[0] if len(dias) == 1 else ', '.join(dias[:-1]) + ' y ' + dias[-1]
        return f'{texto} de {MESES_ES[primera.month - 1]}'


class FechaSalida(models.Model):
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name='fechas')
    fecha = models.DateField('Fecha de salida')

    class Meta:
        ordering = ['fecha']

    def __str__(self):
        return self.fecha.strftime('%d/%m/%Y')


class ImagenCarrusel(models.Model):
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name='carrusel')
    imagen = models.ImageField('Imagen', upload_to='tours/carrusel/')
    texto = models.CharField('Texto sobre la foto', max_length=120, blank=True,
                             help_text='Opcional, ej.: Villa Iluminada de Atlixco.')
    orden = models.PositiveIntegerField('Orden', default=0)

    class Meta:
        ordering = ['orden']

    def save(self, *args, **kwargs):
        from .imagenes import MAX_LADO, optimizar_subida
        optimizar_subida(self.imagen, MAX_LADO['imagen'])
        super().save(*args, **kwargs)


class DiaItinerario(models.Model):
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name='itinerario')
    dia = models.PositiveIntegerField('Día')
    titulo = models.CharField('Título del día', max_length=200, blank=True)
    actividades = models.TextField('Actividades', help_text='Una actividad por línea')

    class Meta:
        ordering = ['dia']

    def __str__(self):
        return f'Día {self.dia}'


class PrecioHabitacion(models.Model):
    """Precio por persona según la habitación (Doble, Triple...). Opcional: los viajes
    de un día no lo usan y se quedan con el costo general del tour."""
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name='precios_habitacion')
    nombre = models.CharField('Habitación', max_length=60, help_text='Ej.: Doble, Triple, Cuádruple.')
    personas = models.PositiveSmallIntegerField('Personas', default=2)
    camas = models.PositiveSmallIntegerField('Camas', default=1)
    costo = models.DecimalField('Costo normal por persona', max_digits=10, decimal_places=2)
    costo_frecuente = models.DecimalField('Costo viajero frecuente por persona', max_digits=10,
                                          decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['personas', 'pk']
        verbose_name = 'Precio por habitación'
        verbose_name_plural = 'Precios por habitación'

    def __str__(self):
        return f'Habitación {self.nombre}'


DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']


_FECHA = re.compile(r'(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)')


def regreso_del_tour(tour, proximas):
    """{'fechas', 'hora', 'texto'} del regreso: la hora sale del campo "Regreso" y la fecha de cada
    salida más la duración (4 días → 3 días después). Si el campo trae una fecha (26/02/2027) y hay
    una sola salida, se usa esa. 'texto' es lo capturado, por si no se entiende nada."""
    texto = (tour.hora_regreso or '').strip()
    _, hora = separar_punto_salida(texto)
    fechas = []
    m = _FECHA.search(texto)
    if m and len(proximas) <= 1:
        try:
            fechas = [datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))]
        except ValueError:
            fechas = []
    if not fechas:
        dias = dias_de_duracion(tour.duracion)
        if dias:
            fechas = [f + datetime.timedelta(days=dias - 1) for f in proximas]
    return {'fechas': fechas, 'hora': hora, 'texto': texto}


def dias_del_itinerario(tour, proximas):
    """[{'dia', 'semana', 'titulo', 'actividades'}] para la página del tour y el PDF.

    El día de la semana sale de las próximas salidas (o de todas, si ya pasaron) y solo
    se pone si todas caen en el mismo día: si una sale viernes y otra sábado, no se sabe."""
    fechas = proximas or [f.fecha for f in tour.fechas.all()]
    inicio = {f.weekday() for f in fechas}
    inicio = inicio.pop() if len(inicio) == 1 else None
    return [{
        'dia': d.dia,
        'semana': DIAS_SEMANA[(inicio + d.dia - 1) % 7] if inicio is not None else '',
        'titulo': capfirst(d.titulo),
        'actividades': renglones(d.actividades),
    } for d in tour.itinerario.all()]
