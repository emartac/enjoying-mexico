"""Lista de viajeros de un viaje en PDF, agrupada por habitación y lista para imprimir."""
from collections import OrderedDict

from fpdf import FPDF

from reservaciones.utils import FUENTES, MESES

VERDE = (0, 255, 0)
GRIS_FONDO = (204, 204, 204)
GRIS_LINEA = (176, 176, 176)
PALABRAS_MENORES = {'de', 'del', 'la', 'las', 'el', 'los', 'y', 'a', 'en'}

# Columnas: habitación, número, nombre, teléfono (hoja carta con márgenes de 12 mm)
ANCHOS = (46, 11, 92, 42.9)
ALTO_FILA = 8.5
MARGEN = 12


def codigo_sugerido(viaje):
    """Ej. 'HP261': iniciales del destino + año + número de salida de ese destino en el año."""
    palabras = [p for p in viaje.destino.split() if p.lower() not in PALABRAS_MENORES and p[0].isalpha()]
    iniciales = ''.join(p[0] for p in palabras[:3]).upper() or 'EM'
    numero = (type(viaje).objects
              .filter(destino__iexact=viaje.destino, fecha_salida__year=viaje.fecha_salida.year,
                      fecha_salida__lte=viaje.fecha_salida)
              .exclude(fecha_salida=viaje.fecha_salida, pk__gt=viaje.pk)
              .count())
    return f'{iniciales}{viaje.fecha_salida:%y}{numero}'


def etiqueta_habitacion(habitacion):
    return f'{habitacion.tipo.nombre} {habitacion.numero}'


def grupos_de_viajeros(viaje, camioneta=None):
    """Grupos para la lista: [{'etiqueta', 'hotel', 'filas': [(número, nombre, teléfono)]}].

    Un grupo por habitación (aunque la compartan varias reservaciones); en viajes
    de un día, uno por reservación. El coordinador y el operador van sin numerar.
    Con camioneta, solo los viajeros que van en ella, más su coordinador y su operador
    (el staff de "Habitación Staff" sale en la lista de todo el viaje)."""
    from reservaciones.models import ClienteReservacion
    grupos = OrderedDict()
    viajeros = (ClienteReservacion.objects
                .filter(reservacion__viaje=viaje)
                .exclude(reservacion__estado='cancelada')
                .select_related('cliente', 'reservacion__habitacion__tipo')
                .order_by('reservacion__creado', 'reservacion_id', '-es_titular', 'pk'))
    if camioneta:
        viajeros = viajeros.filter(camioneta=camioneta)
    for cr in viajeros:
        res = cr.reservacion
        if res.habitacion_id:
            clave, etiqueta, hotel = ('hab', res.habitacion_id), etiqueta_habitacion(res.habitacion), res.habitacion.nombre_hotel
        elif viaje.es_viaje_dia:
            clave, etiqueta, hotel = ('res', res.pk), res.codigo, ''
        else:
            clave, etiqueta, hotel = ('sin',), 'Sin habitación', ''
        grupo = grupos.setdefault(clave, {'etiqueta': etiqueta, 'hotel': hotel, 'personas': []})
        grupo['personas'].append((str(cr.cliente), cr.cliente.telefono, False))

    if camioneta:
        # La lista de una camioneta cierra con su coordinador y su operador
        for puesto, nombre in (('COORDINADOR(A)', camioneta.coordinador), ('OPERADOR', camioneta.operador)):
            if nombre:
                grupo = grupos.setdefault(('personal', puesto), {'etiqueta': '', 'hotel': '', 'personas': []})
                grupo['personas'].append((f'{puesto}: {nombre}', '', True))
    for staff in ([] if camioneta else viaje.staff.select_related('habitacion__tipo')):
        puesto = staff.get_puesto_display().upper()
        texto = f'{puesto}: {staff.nombre}' if staff.nombre else puesto
        habitacion = None if viaje.es_viaje_dia else staff.habitacion
        if habitacion:
            clave, etiqueta, hotel = ('hab', habitacion.pk), etiqueta_habitacion(habitacion), habitacion.nombre_hotel
        else:
            clave, etiqueta, hotel = ('personal', puesto), '', ''
        grupo = grupos.setdefault(clave, {'etiqueta': etiqueta, 'hotel': hotel, 'personas': []})
        grupo['personas'].append((texto, '', True))

    # La numeración sigue el orden en que se imprimen
    n = 0
    resultado = []
    for grupo in grupos.values():
        filas = []
        for nombre, telefono, es_personal in grupo['personas']:
            if not es_personal:
                n += 1
            filas.append({'numero': '' if es_personal else str(n), 'nombre': nombre,
                          'telefono': telefono, 'personal': es_personal})
        resultado.append({'etiqueta': grupo['etiqueta'], 'hotel': grupo['hotel'], 'filas': filas})
    return resultado


class PDFListaViajeros(FPDF):
    def __init__(self, viaje, codigo):
        super().__init__(format='Letter')
        self.viaje = viaje
        self.codigo = codigo
        self.hotel = ''
        self.set_margins(MARGEN, MARGEN, MARGEN)
        self.set_auto_page_break(False)
        self.add_font('Poppins', '', str(FUENTES / 'Poppins-Regular.ttf'))
        self.add_font('Poppins', 'B', str(FUENTES / 'Poppins-Bold.ttf'))

    def _texto(self, x, y, ancho, alto, texto, estilo='', tam=11, align='L'):
        """Una línea que se achica hasta caber en su columna."""
        self.set_font('Poppins', estilo, tam)
        while tam > 6 and self.get_string_width(texto) > ancho - 3:
            tam -= .5
            self.set_font('Poppins', estilo, tam)
        self.set_xy(x, y)
        self.cell(ancho, alto, texto, align=align)

    def header(self):
        total = sum(ANCHOS)
        self.set_draw_color(*GRIS_LINEA)
        self.set_line_width(.2)
        self.rect(MARGEN, MARGEN, ANCHOS[0], 10)
        self.rect(MARGEN + ANCHOS[0], MARGEN, total - ANCHOS[0], 10)
        salida = self.viaje.fecha_salida
        titulo = f'{self.viaje.destino} {salida.day} de {MESES[salida.month - 1]}'.upper()
        self._texto(MARGEN, MARGEN, ANCHOS[0], 10, self.codigo, 'B', 13)
        self._texto(MARGEN + ANCHOS[0], MARGEN, total - ANCHOS[0], 10, titulo, 'B', 13)
        y = MARGEN + 10
        if self.hotel:
            self._texto(MARGEN, y, total, 6, self.hotel, '', 9)
            y += 6
        self.set_fill_color(*VERDE)
        self.rect(MARGEN, y, total, 1.2, 'F')
        self.set_y(y + 1.2)

    def footer(self):
        self.set_font('Poppins', '', 8)
        self.set_text_color(110, 110, 110)
        self.set_xy(MARGEN, -11)
        self.cell(sum(ANCHOS), 5, f'Página {self.page_no()} de {{nb}}', align='R')
        self.set_text_color(0, 0, 0)

    def grupo(self, etiqueta, hotel, filas, sombreado):
        x, y = MARGEN, self.get_y()
        alto = ALTO_FILA * len(filas)
        self.set_draw_color(*GRIS_LINEA)
        self.set_line_width(.2)
        if sombreado:
            self.set_fill_color(*GRIS_FONDO)
            self.rect(x, y, sum(ANCHOS), alto, 'F')
        self.rect(x, y, ANCHOS[0], alto)
        alto_texto = 10 if hotel and alto >= 12 else 6
        y_texto = y + (alto - alto_texto) / 2
        self._texto(x, y_texto, ANCHOS[0], 6, etiqueta.upper(), 'B', 11, 'C')
        if alto_texto == 10:
            self._texto(x, y_texto + 5.5, ANCHOS[0], 4, hotel, '', 7.5, 'C')
        for i, f in enumerate(filas):
            fy, cx = y + i * ALTO_FILA, x + ANCHOS[0]
            valores = ((f['numero'], '', 'R'), (f['nombre'], 'B' if f['personal'] else '', 'L'), (f['telefono'], '', 'L'))
            for (texto, estilo, align), ancho in zip(valores, ANCHOS[1:]):
                self.rect(cx, fy, ancho, ALTO_FILA)
                self._texto(cx, fy, ancho, ALTO_FILA, texto, estilo, 11, align)
                cx += ancho
        self.set_y(y + alto)


def generar_lista_viajeros(viaje, codigo='', camioneta=None):
    grupos = grupos_de_viajeros(viaje, camioneta)
    pdf = PDFListaViajeros(viaje, codigo or codigo_sugerido(viaje))
    pdf.set_title(f'Lista de viajeros - {viaje.nombre}' + (f' - {camioneta.nombre}' if camioneta else ''))
    # Renglón bajo el título: la camioneta (si es la lista de una) y el hotel
    subtitulo = []
    if camioneta:
        subtitulo.append(camioneta.nombre)
    # Con un solo hotel se dice una vez arriba; con varios, en cada habitación
    hoteles = {g['hotel'] for g in grupos if g['hotel']}
    if len(hoteles) == 1:
        subtitulo.append(f'Hotel: {hoteles.pop()}')
        for g in grupos:
            g['hotel'] = ''
    pdf.hotel = ' · '.join(subtitulo)
    pdf.add_page()
    if not grupos:
        pdf._texto(MARGEN, pdf.get_y() + 4, sum(ANCHOS), 8,
                   'Esta camioneta aún no tiene viajeros asignados.' if camioneta
                   else 'Este viaje aún no tiene viajeros registrados.')
    limite = pdf.h - 14
    for i, g in enumerate(grupos):
        pendientes = g['filas']
        while pendientes:
            caben = int((limite - pdf.get_y()) // ALTO_FILA)
            por_hoja = int((limite - MARGEN - 18) // ALTO_FILA)
            # Una habitación no se parte entre dos hojas, salvo que no quepa en una entera
            if caben < len(pendientes) and (len(pendientes) <= por_hoja or caben < 2):
                pdf.add_page()
                caben = int((limite - pdf.get_y()) // ALTO_FILA)
            pdf.grupo(g['etiqueta'], g['hotel'], pendientes[:caben], sombreado=i % 2 == 1)
            pendientes = pendientes[caben:]
    return bytes(pdf.output())
