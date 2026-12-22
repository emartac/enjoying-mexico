"""PDF informativo de un tour, armado con sus datos (sin subir nada a mano).

Imita el folleto que Enjoying México hacía a mano: portada con foto, descripción
con íconos, itinerario con fotos escalonadas, qué incluye y puntos de reunión,
precio y formas de pago, viajero frecuente, pasos para reservar y contacto.
Usa fpdf2 y las mismas fuentes del pase de abordar.
"""
import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.utils.text import capfirst
from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos

from reservaciones.utils import FUENTES, LOGO_PDF

from . import empresa
from .models import MESES_ES, renglones

ANCHO, ALTO = 215.9, 279.4   # carta, en mm
MARGEN = 18
CONTENIDO = ANCHO - 2 * MARGEN
ALTO_PIE = 10
LIMITE = ALTO - ALTO_PIE - 6  # el contenido no baja de aquí
PX_POR_MM = 7                 # resolución de las fotos (~180 dpi)

ROSA = (214, 51, 132)
MAGENTA = (211, 41, 138)
NARANJA = (245, 145, 30)
VERDE = (64, 160, 30)
VERDE_PIE = (76, 175, 38)
AZUL = (52, 152, 219)
AMARILLO = (241, 196, 15)
ROJO = (236, 80, 80)
ROJO_OSCURO = (192, 20, 20)
TINTA = (40, 40, 40)
GRIS = (95, 95, 95)
GRIS_CLARO = (170, 170, 170)
BLANCO = (255, 255, 255)

PASOS = [
    ('Consulta', 'Contáctanos y confirma la disponibilidad de lugares.'),
    ('Reserva', 'Puedes hacer el pago completo o el apartado de tus lugares. '
                'Utiliza cualquiera de nuestros medios de pago.'),
    ('Confirma tus datos', 'Envíanos la imagen de tu comprobante junto con los datos de los viajeros: '
                           'nombre, teléfono, correo y cumpleaños (opcional).'),
    ('Recibe tu reserva', 'Recibe en tu correo tu reservación detallada.'),
    ('Liquida tu lugar', 'Haz tu pago completo para recibir tu pase de abordar.'),
]


def _dinero(valor):
    valor = Decimal(valor)
    return f'${valor:,.0f}' if valor == valor.to_integral_value() else f'${valor:,.2f}'


def _fecha(f):
    return f'{f.day} de {MESES_ES[f.month - 1]}'


def _abrir(campo):
    from PIL import Image, ImageOps
    try:
        return ImageOps.exif_transpose(Image.open(campo.path)).convert('RGB')
    except Exception:
        return None


def _jpg(img):
    buf = BytesIO()
    img.save(buf, 'JPEG', quality=82)
    buf.seek(0)
    return buf


def _foto(campo, ancho_mm, alto_mm):
    """Imagen recortada al tamaño pedido (como object-fit: cover), o None si no se puede leer."""
    from PIL import Image, ImageOps
    img = _abrir(campo)
    if img is None:
        return None
    return _jpg(ImageOps.fit(img, (int(ancho_mm * PX_POR_MM), int(alto_mm * PX_POR_MM)), Image.LANCZOS))


def _imagen_sitio(*partes):
    """Ruta a una imagen del sitio público (logos, bordados), o None si no está."""
    ruta = Path(getattr(settings, 'STATIC_SITE_ROOT', ''), 'img', *partes)
    return str(ruta) if ruta.is_file() else None


def _franja_bordado(ancho_mm, alto_mm):
    """Franja de bordado otomí (con los separadores del sitio) para la parte de arriba de la página."""
    from PIL import Image
    rutas = [r for r in (_imagen_sitio('separador1.jpg'), _imagen_sitio('separador2.jpg')) if r]
    if not rutas:
        return None
    ancho_px, alto_px = int(ancho_mm * PX_POR_MM), int(alto_mm * PX_POR_MM)
    alto_mosaico = int(alto_px * 2.2)
    mosaicos = []
    for ruta in rutas:
        img = Image.open(ruta).convert('RGB')
        mosaicos.append(img.resize((int(img.width * alto_mosaico / img.height), alto_mosaico), Image.LANCZOS))
    tira, x, i = Image.new('RGB', (ancho_px + 2 * mosaicos[0].width, alto_mosaico), 'white'), 0, 0
    while x < tira.width:
        tira.paste(mosaicos[i % len(mosaicos)], (x, 0))
        x += mosaicos[i % len(mosaicos)].width
        i += 1
    izq, arriba = (tira.width - ancho_px) // 2, (alto_mosaico - alto_px) // 2
    return _jpg(tira.crop((izq, arriba, izq + ancho_px, arriba + alto_px)))


class PDFTour(FPDF):
    def __init__(self, tour):
        super().__init__(format='Letter')
        self.tour = tour
        self.set_margins(MARGEN, 16, MARGEN)
        self.set_auto_page_break(False)  # cada página se acomoda a mano
        self.set_title(tour.titulo)
        self.set_author('Enjoying México')
        self.add_font('Poppins', '', str(FUENTES / 'Poppins-Regular.ttf'))
        self.add_font('Poppins', 'B', str(FUENTES / 'Poppins-Bold.ttf'))
        self.add_font('PoppinsSemi', '', str(FUENTES / 'Poppins-SemiBold.ttf'))
        self.add_font('Kaushan', '', str(FUENTES / 'KaushanScript-Regular.ttf'))
        hoy = datetime.date.today()
        self.fechas = sorted({f.fecha for f in tour.fechas.all() if f.fecha >= hoy})
        self.fotos = list(tour.carrusel.all())
        self.sin_pie = set()  # páginas a sangre (portada, collage, contacto)
        self._franja = None

    # ── Piezas comunes ──────────────────────────────────────────────────────
    def footer(self):
        if self.page_no() in self.sin_pie:
            return
        self.set_fill_color(*VERDE_PIE)
        self.rect(0, ALTO - ALTO_PIE, ANCHO, ALTO_PIE, 'F')
        self.texto_espaciado(empresa.SITIO.upper(), ALTO - ALTO_PIE, ALTO_PIE, 9, BLANCO)

    def texto_espaciado(self, texto, y, alto, tam, color, fuente='PoppinsSemi', espacio=2.5):
        self.set_font(fuente, '', tam)
        self.set_text_color(*color)
        self.set_char_spacing(espacio)
        self.set_xy(0, y)
        self.cell(ANCHO, alto, texto, align='C')
        self.set_char_spacing(0)

    def pagina_a_sangre(self):
        self.add_page()
        self.sin_pie.add(self.page_no())

    def franja(self):
        """Bordado de colores arriba de la página; devuelve dónde termina."""
        if self._franja is None:
            self._franja = _franja_bordado(ANCHO, 15) or False
        if self._franja:
            self._franja.seek(0)
            self.image(self._franja, x=0, y=0, w=ANCHO, h=15)
        return 15

    def titulo_centrado(self, texto, y, tam=19, color=TINTA, logo=True):
        if logo:
            self.image(str(LOGO_PDF), x=ANCHO - MARGEN - 44, y=y - 6, w=44)
        self.set_font('Poppins', 'B', tam)
        self.set_text_color(*color)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 10, texto.upper(), align='C')

    def lineas(self, ancho, alto_linea, texto):
        return len(self.multi_cell(ancho, alto_linea, texto, dry_run=True, output=MethodReturnValue.LINES))

    def texto_en(self, x, y, ancho, alto_linea, texto, alinear='L'):
        self.set_xy(x, y)
        self.multi_cell(ancho, alto_linea, texto, align=alinear, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return self.get_y()

    # ── Íconos dibujados ────────────────────────────────────────────────────
    def icono_reloj(self, cx, cy, r=9):
        self.set_fill_color(255, 244, 232)
        self.set_draw_color(*ROJO)
        self.set_line_width(2)
        self.ellipse(cx - r, cy - r, 2 * r, 2 * r, 'DF')
        self.set_line_width(1.2)
        self.line(cx, cy, cx, cy - r * .6)
        self.line(cx, cy, cx + r * .45, cy + r * .2)

    def icono_flecha(self, cx, cy, color, hacia_izquierda):
        s = 8.5
        self.set_draw_color(*color)
        self.set_fill_color(*color)
        self.set_line_width(1.8)
        if hacia_izquierda:   # salida: recuadro abierto a la derecha, flecha hacia adentro
            self.polyline([(cx + s, cy - s), (cx - s, cy - s), (cx - s, cy + s), (cx + s, cy + s)])
            self.line(cx + s * 1.05, cy, cx - s * .3, cy)
            self.polygon([(cx - s * .55, cy), (cx - s * .1, cy - s * .4), (cx - s * .1, cy + s * .4)], style='F')
        else:                 # regreso: recuadro abierto a la izquierda, flecha hacia afuera
            self.polyline([(cx - s, cy - s), (cx + s, cy - s), (cx + s, cy + s), (cx - s, cy + s)])
            self.line(cx - s * 1.05, cy, cx + s * .3, cy)
            self.polygon([(cx + s * .55, cy), (cx + s * .1, cy - s * .4), (cx + s * .1, cy + s * .4)], style='F')

    def icono_personas(self, cx, cy):
        for dx, color in ((-6, AZUL), (6, AZUL), (0, NARANJA)):
            adelante = dx == 0
            r = 3.4 if adelante else 3
            self.set_fill_color(*color)
            self.ellipse(cx + dx - r, cy - 7 + (1 if adelante else 0), 2 * r, 2 * r, 'F')
            self.rect(cx + dx - (5.5 if adelante else 4.5), cy + (1 if adelante else 0), 11 if adelante else 9, 7,
                      'F', round_corners=True, corner_radius=3)

    def icono_autobus(self, x, y):
        self.set_fill_color(*ROJO)
        self.rect(x, y, 16, 15, 'F', round_corners=True, corner_radius=2.5)
        self.set_fill_color(225, 240, 250)
        self.rect(x + 2, y + 2.5, 12, 6, 'F')
        self.set_fill_color(*TINTA)
        self.ellipse(x + 2, y + 14, 3.5, 3.5, 'F')
        self.ellipse(x + 10.5, y + 14, 3.5, 3.5, 'F')

    def icono_mapa(self, x, y):
        self.set_fill_color(232, 236, 245)
        self.set_draw_color(150, 120, 170)
        self.set_line_width(.6)
        self.polygon([(x, y + 3), (x + 5.5, y + 1), (x + 11, y + 3), (x + 16.5, y + 1), (x + 16.5, y + 14),
                      (x + 11, y + 16), (x + 5.5, y + 14), (x, y + 16)], style='DF')
        self.set_fill_color(*ROJO)
        self.ellipse(x + 8.5, y - 1, 5, 5, 'F')
        self.polygon([(x + 9, y + 2.6), (x + 13, y + 2.6), (x + 11, y + 7)], style='F')

    def icono_alerta(self, x, y, lado=18):
        self.set_fill_color(225, 20, 50)
        self.polygon([(x + lado / 2, y), (x + lado, y + lado * .88), (x, y + lado * .88)], style='F')
        self.set_font('Poppins', 'B', 15)
        self.set_text_color(*BLANCO)
        self.set_xy(x, y + 4)
        self.cell(lado, 10, '!', align='C')

    # ── Páginas ─────────────────────────────────────────────────────────────
    def portada(self):
        tour = self.tour
        self.pagina_a_sangre()
        foto = _foto(tour.imagen_principal, ANCHO, ALTO)
        if foto:
            self.image(foto, x=0, y=0, w=ANCHO, h=ALTO)
            # Oscurece un poco arriba (logo y título) y abajo (dirección web)
            with self.local_context(fill_opacity=0.28):
                self.set_fill_color(10, 10, 30)
                self.rect(0, 0, ANCHO, 140, 'F')
                self.rect(0, ALTO - 34, ANCHO, 34, 'F')
        else:
            self.set_fill_color(*MAGENTA)
            self.rect(0, 0, ANCHO, ALTO, 'F')

        logo = _imagen_sitio('logoborde.png')
        if logo:
            self.image(logo, x=(ANCHO - 76) / 2, y=14, w=76)

        # Título en letra de pincel con sombra, en una o dos líneas
        tam = 66
        self.set_font('Kaushan', '', tam)
        while self.lineas(CONTENIDO, tam * .44, tour.titulo) > 2 and tam > 36:
            tam -= 3
            self.set_font('Kaushan', '', tam)
        alto_linea = tam * .44
        for dx, dy, color in ((1, 1.2, (25, 25, 35)), (0, 0, BLANCO)):
            self.set_text_color(*color)
            y = self.texto_en(MARGEN + dx, 46 + dy, CONTENIDO, alto_linea, tour.titulo, 'C')
        y += 3
        # Trazo blanco tipo pincel bajo el título
        self.set_fill_color(*BLANCO)
        self.polygon([(ANCHO / 2 - 56, y + .6), (ANCHO / 2 + 56, y), (ANCHO / 2 + 54, y + 1.6),
                      (ANCHO / 2 - 54, y + 2.2)], style='F')
        y += 8

        subtitulo = capfirst(tour.subtitulo_tarjeta or tour.titulo_descripcion)
        if subtitulo:
            self.set_font('Poppins', 'B', 19)
            self.set_char_spacing(1.2)
            for dx, dy, color in ((.6, .7, (25, 25, 35)), (0, 0, BLANCO)):
                self.set_text_color(*color)
                fin = self.texto_en(MARGEN + dx, y + dy, CONTENIDO, 9, subtitulo.upper(), 'C')
            self.set_char_spacing(0)

        self.texto_espaciado(empresa.SITIO.upper(), ALTO - 22, 10, 15, BLANCO, fuente='Poppins', espacio=3.4)

    def descripcion(self):
        tour = self.tour
        self.add_page()
        y = self.franja() + 10
        self.set_font('Poppins', '', 17)
        self.set_text_color(*ROSA)
        y = self.texto_en(MARGEN, y, CONTENIDO, 8.5, (tour.titulo_descripcion or tour.titulo).upper(), 'C') + 5

        # Si la descripción es muy larga, la letra se achica para que quepa en la página
        tam = 11.5
        self.set_char_spacing(.35)
        self.set_font('Poppins', '', tam)
        while self.lineas(CONTENIDO, tam * .63, tour.descripcion) * tam * .63 > LIMITE - y - 4 and tam > 8.5:
            tam -= .5
            self.set_font('Poppins', '', tam)
        self.set_text_color(*GRIS)
        y = self.texto_en(MARGEN, y, CONTENIDO, tam * .63, tour.descripcion, 'J') + 8
        self.set_char_spacing(0)

        # Datos con íconos, en dos filas de tres
        celdas = []
        if tour.duracion:
            celdas.append(('reloj', 'Duración', tour.duracion))
        if tour.hora_salida:
            celdas.append(('salida', 'Salida', tour.hora_salida))
        if tour.hora_regreso:
            celdas.append(('regreso', 'Regreso', tour.hora_regreso))
        if tour.inicio_registro:
            celdas.append(('personas', 'Registro', tour.inicio_registro))
        celdas.append(('fechas', 'Fecha' if len(self.fechas) == 1 else 'Fechas', ''))

        ancho = CONTENIDO / 3
        alto_fila = 44
        if y + alto_fila * 2 > LIMITE:  # descripción muy larga: los datos van en otra página
            self.add_page()
            y = self.franja() + 12
        for i, (icono, etiqueta, valor) in enumerate(celdas):
            cx = MARGEN + ancho * (i % 3) + ancho / 2
            fila_y = y + alto_fila * (i // 3)
            if icono == 'fechas':
                self.set_font('PoppinsSemi', '', 12)
                self.set_text_color(*VERDE)
                self.set_xy(cx - ancho / 2, fila_y + 2)
                self.cell(ancho, 7, f'{etiqueta.upper()}:', align='C')
                self.set_font('PoppinsSemi', '', 12)
                self.set_text_color(*ROJO_OSCURO)
                textos = [_fecha(f).upper() for f in self.fechas[:4]] or ['PRÓXIMAMENTE']
                for n, texto in enumerate(textos):
                    self.set_xy(cx - ancho / 2, fila_y + 10 + n * 6.5)
                    self.cell(ancho, 6.5, f'•  {texto}', align='C')
                continue
            cy = fila_y + 9
            if icono == 'reloj':
                self.icono_reloj(cx, cy)
            elif icono == 'salida':
                self.icono_flecha(cx, cy, AZUL, hacia_izquierda=True)
            elif icono == 'regreso':
                self.icono_flecha(cx, cy, AMARILLO, hacia_izquierda=False)
            else:
                self.icono_personas(cx, cy)
            self.set_font('Poppins', '', 12)
            self.set_text_color(*VERDE)
            self.set_xy(cx - ancho / 2, fila_y + 21)
            self.cell(ancho, 6, etiqueta.upper(), align='C')
            self.set_text_color(*NARANJA)
            self.set_xy(cx - ancho / 2 + 2, fila_y + 27.5)
            self.multi_cell(ancho - 4, 6, valor.upper(), align='C')

    def itinerario(self):
        """Fotos escalonadas con la actividad como etiqueta, como en el folleto."""
        dias = list(self.tour.itinerario.all())
        fotos = list(self.fotos)
        if not dias and not fotos:
            return
        if not fotos:
            return self.itinerario_texto(dias)

        # Reparte las fotos entre las actividades, en orden
        bloques = []  # (número de día, [(etiqueta, foto)], [actividades sin foto])
        for dia in dias or [None]:
            actividades = renglones(dia.actividades) if dia else []
            con_foto = []
            sin_foto = []
            for actividad in actividades:
                if fotos:
                    con_foto.append((actividad, fotos.pop(0)))
                else:
                    sin_foto.append(actividad)
            bloques.append([dia.dia if dia else None, con_foto, sin_foto])
        bloques[-1][1].extend((foto.texto, foto) for foto in fotos)  # fotos de sobra: con su propio texto

        ancho_foto, alto_foto, separacion, y0 = ANCHO * .67, 68, 4, 52
        for numero, con_foto, sin_foto in bloques:
            for inicio in range(0, max(len(con_foto), 1), 3):
                self.encabezado_itinerario(numero)
                grupo = con_foto[inicio:inicio + 3]
                for n, (etiqueta, imagen) in enumerate(grupo):
                    x = 0 if n % 2 == 0 else ANCHO - ancho_foto
                    y = y0 + n * (alto_foto + separacion)
                    foto = _foto(imagen.imagen, ancho_foto, alto_foto)
                    if foto:
                        self.image(foto, x=x, y=y, w=ancho_foto, h=alto_foto)
                    else:
                        self.set_fill_color(235, 235, 235)
                        self.rect(x, y, ancho_foto, alto_foto, 'F')
                    if etiqueta:
                        self.etiqueta_foto(etiqueta, x, y, ancho_foto, alto_foto, a_la_derecha=n % 2 == 1)
                y = y0 + len(grupo) * (alto_foto + separacion)
            if sin_foto:
                self.actividades_en_lista(sin_foto, y if y < LIMITE - 30 else None, numero)

    def encabezado_itinerario(self, numero_dia):
        self.add_page()
        self.titulo_centrado('Itinerario', 16, tam=20)
        if numero_dia is not None:
            self.set_fill_color(*ROSA)
            self.rect(0, 31, 62, 15, 'F')
            self.set_font('Kaushan', '', 24)
            self.set_text_color(*BLANCO)
            self.set_xy(0, 31)
            self.cell(62, 15, f'Día {numero_dia}', align='C')

    def etiqueta_foto(self, texto, x, y, ancho_foto, alto_foto, a_la_derecha):
        self.set_font('Poppins', 'B', 14)
        ancho_max = ancho_foto * .55
        n_lineas = self.lineas(ancho_max, 7, texto.upper())
        ancho = min(max(self.get_string_width(l) for l in
                        self.multi_cell(ancho_max, 7, texto.upper(), dry_run=True, output=MethodReturnValue.LINES)),
                    ancho_max) + 6
        alto = n_lineas * 7 + 4
        ey = y + alto_foto * .55 - alto / 2
        ex = x + ancho_foto - ancho if a_la_derecha else x
        with self.local_context(fill_opacity=0.55):
            self.set_fill_color(0, 0, 0)
            self.rect(ex, ey, ancho, alto, 'F')
        self.set_text_color(*BLANCO)
        self.texto_en(ex + 3, ey + 2, ancho - 6, 7, texto.upper(), 'R' if a_la_derecha else 'L')

    def actividades_en_lista(self, actividades, y, numero_dia):
        if y is None:
            self.encabezado_itinerario(numero_dia)
            y = 54
        for actividad in actividades:
            self.set_font('Poppins', '', 11.5)
            alto = self.lineas(CONTENIDO - 8, 6, actividad) * 6 + 2
            if y + alto > LIMITE:
                self.encabezado_itinerario(numero_dia)
                y = 54
            self.set_fill_color(*ROSA)
            self.ellipse(MARGEN, y + 2, 2.4, 2.4, 'F')
            self.set_text_color(*TINTA)
            y = self.texto_en(MARGEN + 7, y, CONTENIDO - 8, 6, actividad) + 2

    def itinerario_texto(self, dias):
        for dia in dias:
            self.encabezado_itinerario(dia.dia)
            y = 54
            if dia.titulo:
                self.set_font('PoppinsSemi', '', 14)
                self.set_text_color(*TINTA)
                y = self.texto_en(MARGEN, y, CONTENIDO, 7, capfirst(dia.titulo)) + 3
            self.actividades_en_lista(renglones(dia.actividades), y, dia.dia)

    def incluye(self):
        tour = self.tour
        incluye = renglones(tour.incluye)
        no_incluye = renglones(tour.no_incluye)
        puntos = tour.puntos_salida
        self.add_page()
        y = self.franja() + 10
        self.titulo_centrado('Tu viaje incluye', y, tam=19, logo=False)
        y += 15

        x_items = MARGEN + 16
        for item in incluye:
            self.set_font('Poppins', '', 13)
            alto = self.lineas(CONTENIDO - 30, 6.5, item.upper()) * 6.5
            if y + alto > LIMITE:
                self.add_page()
                y = self.franja() + 12
            self.set_fill_color(*NARANJA)
            self.ellipse(x_items, y + 1.2, 4.2, 4.2, 'F')
            self.set_text_color(*NARANJA)
            y = self.texto_en(x_items + 10, y, CONTENIDO - 30, 6.5, item.upper()) + 3.2

        if no_incluye:
            y += 4
            self.titulo_centrado('No incluye', y, tam=15, color=ROSA, logo=False)
            y += 12
            for item in no_incluye:
                self.set_font('Poppins', '', 11.5)
                if y + self.lineas(CONTENIDO - 50, 6, f'* {item.upper()}') * 6 > LIMITE:
                    self.add_page()
                    y = self.franja() + 12
                self.set_text_color(*TINTA)
                y = self.texto_en(MARGEN + 34, y, CONTENIDO - 50, 6, f'* {item.upper()}') + 1

        # Separador con circulitos en las puntas; el bloque de horarios y puntos va al pie de la página
        alto_bloque = 14 + max(len(puntos) * 13, 26)
        if y + 6 + alto_bloque > LIMITE:
            self.add_page()
            y = 24
        y = max(y + 6, LIMITE - alto_bloque)
        self.set_draw_color(*GRIS_CLARO)
        self.set_line_width(.5)
        self.line(ANCHO / 2 - 40, y, ANCHO / 2 + 40, y)
        self.set_fill_color(*BLANCO)
        for x in (ANCHO / 2 - 40, ANCHO / 2 + 40):
            self.ellipse(x - 1.8, y - 1.8, 3.6, 3.6, 'DF')
        y += 9

        # Horarios (izquierda) y puntos de reunión con su hora (derecha)
        self.icono_autobus(MARGEN, y + 2)
        fila = y + 3
        for etiqueta, valor in (('Registro', tour.inicio_registro), ('Salida', tour.hora_salida)):
            if not valor:
                continue
            self.set_xy(MARGEN + 22, fila)
            self.set_font('Poppins', 'B', 12)
            self.set_text_color(*TINTA)
            self.cell(self.get_string_width(f'{etiqueta.upper()}: ') + 1, 7, f'{etiqueta.upper()}: ')
            self.set_font('Poppins', '', 12)
            self.cell(40, 7, valor)
            fila += 10

        if puntos:
            x = MARGEN + CONTENIDO * .5
            self.icono_mapa(x, y + 6)
            self.set_font('Poppins', 'B', 12.5)
            self.set_text_color(*TINTA)
            self.set_xy(x + 22, y - 1)
            self.cell(70, 8, 'PUNTOS DE REUNIÓN')
            fila = y + 9
            for n, punto in enumerate(puntos, start=1):
                texto = f"{n}- {punto['lugar']}"
                self.set_font('Poppins', '', 11)
                self.set_text_color(*TINTA)
                fin = self.texto_en(x + 22, fila, CONTENIDO * .5 - 22, 5.6, texto)
                if punto['hora']:
                    self.set_font('PoppinsSemi', '', 10.5)
                    self.set_text_color(*ROSA)
                    fin = self.texto_en(x + 22 + 4.5, fin, 40, 5.4, punto['hora'])
                fila = fin + 2.5

    def precios_por_habitacion(self, habitaciones, y):
        """Recuadro magenta con una fila por habitación; devuelve dónde sigue la página."""
        con_frecuente = any(h.costo_frecuente for h in habitaciones)
        fila = 10
        alto = 23 + len(habitaciones) * fila
        self.set_fill_color(*MAGENTA)
        self.rect(MARGEN, y, CONTENIDO, alto, 'F', round_corners=True, corner_radius=7)
        self.set_text_color(*BLANCO)
        self.set_font('PoppinsSemi', '', 14)
        self.set_xy(MARGEN, y + 4)
        self.cell(CONTENIDO, 8, 'PRECIO POR PERSONA', align='C')
        ancho_nombre = CONTENIDO * (.44 if con_frecuente else .58)
        columnas = 2 if con_frecuente else 1
        ancho_monto = (CONTENIDO - 16 - ancho_nombre) / columnas
        x_montos = MARGEN + 8 + ancho_nombre
        self.set_font('Poppins', '', 10)
        for i, titulo in enumerate(['Normal', 'Viajero frecuente'][:columnas]):
            self.set_xy(x_montos + i * ancho_monto, y + 13)
            self.cell(ancho_monto, 6, titulo, align='C')
        fila_y = y + 20
        for h in habitaciones:
            self.set_font('PoppinsSemi', '', 13)
            self.set_xy(MARGEN + 10, fila_y)
            self.cell(ancho_nombre - 2, fila, f'Habitación {h.nombre}  ({h.personas} pers.)')
            self.set_font('Poppins', 'B', 17)
            montos = [h.costo, h.costo_frecuente][:columnas]
            for i, monto in enumerate(montos):
                self.set_xy(x_montos + i * ancho_monto, fila_y)
                self.cell(ancho_monto, fila, _dinero(monto) if monto else '-', align='C')
            fila_y += fila
        return y + alto + 8

    def precios(self):
        tour = self.tour
        self.add_page()
        self.titulo_centrado('Precio y formas de pago', 18, tam=19)

        # Recuadro magenta con los precios (por habitación, si el tour los tiene)
        habitaciones = list(tour.precios_habitacion.all())
        if habitaciones:
            y = self.precios_por_habitacion(habitaciones, 34)
        else:
            y, alto = 34, 38
            self.set_fill_color(*MAGENTA)
            self.rect(MARGEN, y, CONTENIDO, alto, 'F', round_corners=True, corner_radius=7)
            self.set_text_color(*BLANCO)
            self.set_font('PoppinsSemi', '', 14)
            self.set_xy(MARGEN, y + 4)
            self.cell(CONTENIDO, 8, 'PRECIO POR PERSONA', align='C')
            precios = [('Normal', tour.costo)]
            if tour.costo_frecuente:
                precios.append(('Viajero\nFrecuente', tour.costo_frecuente))
            ancho = CONTENIDO / len(precios)
            for i, (etiqueta, monto) in enumerate(precios):
                x = MARGEN + i * ancho
                self.set_font('PoppinsSemi', '', 15)
                n = etiqueta.count('\n') + 1
                self.texto_en(x + 6, y + 23 - n * 3.4, ancho * .42, 6.8, etiqueta, 'C')
                self.set_font('Poppins', 'B', 30)
                self.set_xy(x + ancho * .42, y + 16)
                self.cell(ancho * .55, 14, _dinero(monto), align='C')
            y += alto + 8

        # Anticipo en recuadro de borde negro
        if tour.anticipo:
            texto = (f'Reserva tu lugar con {_dinero(tour.anticipo)} por persona '
                     'y liquida hasta una semana antes del viaje').upper()
        else:
            texto = 'Reserva tu lugar con tu anticipo y liquida hasta una semana antes del viaje'.upper()
        self.set_font('Poppins', 'B', 13)
        self.set_char_spacing(.6)
        alto = self.lineas(CONTENIDO - 20, 6.5, texto) * 6.5 + 8
        self.set_draw_color(0, 0, 0)
        self.set_line_width(1.4)
        self.rect(MARGEN, y, CONTENIDO, alto)
        self.set_text_color(0, 0, 0)
        self.texto_en(MARGEN + 10, y + 4, CONTENIDO - 20, 6.5, texto, 'C')
        self.set_char_spacing(0)
        y += alto + 8

        # Cuentas: logo con sombra, flecha y datos en el color del banco
        x_logo, lado, x_texto = 56, 24, 100
        for cuenta in empresa.CUENTAS:
            lineas_cuenta = [(_etiqueta_pdf(d['etiqueta']), d['valor']) for d in cuenta['datos']]
            if 'OXXO' in cuenta['banco']:
                lineas_cuenta.append(('Nombre', empresa.TITULAR_CUENTAS))
                lineas_cuenta.append(('Banco', 'BBVA'))
            else:
                lineas_cuenta.append(('Nombre', empresa.TITULAR_CUENTAS))
            alto = max(lado, len(lineas_cuenta) * 7) + 6
            if y + alto > LIMITE:  # muchas habitaciones: las cuentas siguen en otra hoja
                self.add_page()
                y = self.franja() + 6
            self.set_fill_color(200, 200, 200)
            self.rect(x_logo + 1.2, y + 1.2, lado, lado, 'F')
            self.set_fill_color(*BLANCO)
            self.set_draw_color(225, 225, 225)
            self.set_line_width(.3)
            self.rect(x_logo, y, lado, lado, 'DF')
            logo = _imagen_sitio('iconospagos', cuenta['logo'])
            if logo:
                try:
                    self.image(logo, x=x_logo + 2, y=y + 2, w=lado - 4, h=lado - 4, keep_aspect_ratio=True)
                except Exception:
                    pass
            self.set_fill_color(40, 40, 40)
            mitad = y + lado / 2
            self.polygon([(x_logo + lado + 8, mitad - 5), (x_logo + lado + 14, mitad), (x_logo + lado + 8, mitad + 5)],
                         style='F')
            self.set_font('Poppins', '', 11)
            self.set_text_color(*cuenta['color'])
            fila = mitad - len(lineas_cuenta) * 7 / 2
            for etiqueta, valor in lineas_cuenta:
                self.set_xy(x_texto, fila)
                self.cell(ANCHO - x_texto - MARGEN, 7, f'{etiqueta}. {valor}')
                fila += 7
            self.set_draw_color(*GRIS_CLARO)
            self.set_line_width(.35)
            self.line(x_texto, y + alto - 2, ANCHO - MARGEN - 12, y + alto - 2)
            y += alto + 2

        # Meses
        if y > LIMITE - 62:  # con muchas habitaciones, los meses pasan a otra hoja
            self.add_page()
            y = self.franja() + 6
        y += 3
        self.set_draw_color(*GRIS_CLARO)
        self.line(MARGEN + 10, y, ANCHO - MARGEN - 10, y)
        y += 5
        self.titulo_centrado('Paga a meses', y, tam=15, logo=False)
        y += 11
        tarjetas = _imagen_sitio('iconospagos', 'tarjetas.png')
        if tarjetas:
            try:
                self.image(tarjetas, x=(ANCHO - 60) / 2, y=y, w=60, h=9, keep_aspect_ratio=True)
                y += 12
            except Exception:
                pass
        self.set_font('Poppins', '', 14)
        self.set_text_color(*NARANJA)
        for i, pago in enumerate(empresa.pagos_a_meses(tour.costo)):
            self.set_xy(MARGEN + (i % 2) * CONTENIDO / 2, y + (i // 2) * 9)
            self.cell(CONTENIDO / 2, 9, f'{pago["n"]} meses  -  {_dinero(pago["cuota"])} cada mes', align='C')
        y += 20
        self.set_font('Poppins', '', 9.5)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 6, f'*Con base en el precio normal de {_dinero(tour.costo)}. '
                                'Ya incluye la comisión bancaria.', align='C')

    def viajero_frecuente(self):
        """Collage de fotos del tour con el círculo de viajero frecuente."""
        fotos = [self.tour.imagen_principal] + [f.imagen for f in self.fotos]
        if len(fotos) < 4:
            return
        self.pagina_a_sangre()
        separacion = 2
        ancho, alto = (ANCHO - separacion) / 2, (ALTO - separacion) / 2
        for i, campo in enumerate(fotos[1:5] if len(fotos) > 4 else fotos[:4]):
            foto = _foto(campo, ancho, alto)
            x, y = (i % 2) * (ancho + separacion), (i // 2) * (alto + separacion)
            if foto:
                self.image(foto, x=x, y=y, w=ancho, h=alto)
            else:
                self.set_fill_color(*(MAGENTA, NARANJA, VERDE, AZUL)[i])
                self.rect(x, y, ancho, alto, 'F')
        r = 56
        self.set_fill_color(245, 245, 245)
        self.ellipse(ANCHO / 2 - r, ALTO / 2 - r, 2 * r, 2 * r, 'F')
        lineas_sello = [('SÉ VIAJERO', (240, 75, 110)), ('FRECUENTE', (250, 180, 50)),
                     ('DESPUÉS DE TU', (140, 195, 50)), ('PRIMER', (50, 195, 215)), ('VIAJE', (50, 195, 215))]
        y = ALTO / 2 - len(lineas_sello) * 11 / 2
        self.set_font('Poppins', 'B', 21)
        for texto, color in lineas_sello:
            self.set_text_color(*color)
            self.set_xy(ANCHO / 2 - r, y)
            self.cell(2 * r, 11, texto, align='C')
            y += 11

    def pasos(self):
        self.add_page()
        y = self.franja() + 12
        self.titulo_centrado('Pasos para reservar', y, tam=19, logo=False)
        y += 18
        for n, (titulo, texto) in enumerate(PASOS, start=1):
            self.set_draw_color(70, 80, 90)
            self.set_line_width(1)
            self.set_fill_color(*BLANCO)
            self.ellipse(MARGEN + 4, y, 18, 18, 'DF')
            self.set_font('Poppins', 'B', 15)
            self.set_text_color(70, 80, 90)
            self.set_xy(MARGEN + 4, y)
            self.cell(18, 18, str(n), align='C')
            self.set_font('Poppins', 'B', 13)
            self.set_text_color(*VERDE)
            self.set_xy(MARGEN + 32, y)
            self.cell(CONTENIDO - 32, 7, f'{n}.   {titulo.upper()}')
            self.set_font('Poppins', '', 11)
            self.set_text_color(*TINTA)
            fin = self.texto_en(MARGEN + 34, y + 9, CONTENIDO - 36, 6, texto.upper())
            y = max(fin, y + 18) + 7

        y = max(y, LIMITE - 26)
        self.icono_alerta(MARGEN + 4, y)
        self.set_font('Poppins', 'B', 12.5)
        self.set_text_color(225, 40, 50)
        self.set_xy(MARGEN + 32, y + 1)
        self.cell(CONTENIDO - 32, 7, 'CONSULTA LOS TÉRMINOS Y CONDICIONES EN:')
        self.set_xy(MARGEN + 32, y + 8)
        self.cell(CONTENIDO - 32, 7, f'{empresa.SITIO}/terminos.html', link=f'https://{empresa.SITIO}/terminos.html')

    def contacto(self):
        """'Reserva ahora': foto de fondo con un panel blanco y los datos de contacto."""
        self.pagina_a_sangre()
        fondo = self.fotos[-1].imagen if self.fotos else self.tour.imagen_principal
        foto = _foto(fondo, ANCHO, ALTO)
        if foto:
            self.image(foto, x=0, y=0, w=ANCHO, h=ALTO)
        else:
            self.set_fill_color(*MAGENTA)
            self.rect(0, 0, ANCHO, ALTO, 'F')
        x0, y0 = ANCHO * .14, ALTO * .08
        with self.local_context(fill_opacity=0.84):
            self.set_fill_color(*BLANCO)
            self.rect(x0, y0, ANCHO - x0, ALTO - y0, 'F')

        self.set_font('Kaushan', '', 34)
        self.set_text_color(*VERDE)
        self.set_xy(x0 + 12, y0 + 12)
        self.cell(ANCHO - x0 - 24, 16, 'Reserva Ahora')

        filas = [
            ('facebook', 'Facebook', f'/{empresa.FACEBOOK}', f'https://www.facebook.com/{empresa.FACEBOOK}'),
            ('instagram', 'Instagram', f'@{empresa.INSTAGRAM}', f'https://www.instagram.com/{empresa.INSTAGRAM}'),
            ('whatsapp', 'WhatsApp', f'(52) {empresa.TELEFONO}', f'https://wa.me/{empresa.WHATSAPP}'),
            ('oficina', 'Oficina', empresa.OFICINA, ''),
        ]
        y = y0 + 44
        for icono, etiqueta, valor, enlace in filas:
            self.icono_contacto(icono, x0 + 24, y)
            self.set_font('Poppins', 'B', 13)
            self.set_text_color(*TINTA)
            self.set_xy(x0 + 44, y - 1)
            self.cell(100, 7, etiqueta)
            self.set_font('Poppins', '', 15)
            self.texto_en(x0 + 44, y + 6, ANCHO - x0 - 56, 7, valor)
            if enlace:
                self.link(x0 + 20, y - 2, ANCHO - x0 - 30, 18, enlace)
            self.set_draw_color(110, 110, 110)
            self.set_line_width(.4)
            self.line(x0 + 18, y + 28, ANCHO, y + 28)
            y += 44
        logo = str(LOGO_PDF)
        self.image(logo, x=x0 + (ANCHO - x0 - 52) / 2, y=ALTO - 34, w=52)

    def icono_contacto(self, tipo, x, y):
        if tipo == 'facebook':
            self.set_fill_color(59, 89, 152)
            self.rect(x, y, 14, 14, 'F', round_corners=True, corner_radius=1.5)
            self.set_font('Poppins', 'B', 17)
            self.set_text_color(*BLANCO)
            self.set_xy(x + 3, y + 1.5)
            self.cell(10, 12, 'f', align='C')
        elif tipo == 'instagram':
            self.set_fill_color(214, 41, 118)
            self.rect(x, y, 14, 14, 'F', round_corners=True, corner_radius=4)
            self.set_draw_color(*BLANCO)
            self.set_line_width(1.1)
            self.rect(x + 3, y + 3, 8, 8, 'D', round_corners=True, corner_radius=2.4)
            self.ellipse(x + 5, y + 5, 4, 4, 'D')
        elif tipo == 'whatsapp':
            self.set_fill_color(37, 211, 102)
            self.ellipse(x, y, 14, 14, 'F')
            self.polygon([(x + 1.5, y + 14.5), (x + 3, y + 9), (x + 6, y + 12.5)], style='F')
            self.set_draw_color(*BLANCO)
            self.set_line_width(1.3)
            self.ellipse(x + 3, y + 3, 8, 8, 'D')
        else:
            self.set_fill_color(*ROJO)
            self.ellipse(x + 2, y, 10, 10, 'F')
            self.polygon([(x + 2.6, y + 7), (x + 11.4, y + 7), (x + 7, y + 15)], style='F')
            self.set_fill_color(*BLANCO)
            self.ellipse(x + 5, y + 3, 4, 4, 'F')

    def generar(self):
        self.portada()
        self.descripcion()
        self.itinerario()
        self.incluye()
        self.precios()
        self.viajero_frecuente()
        self.pasos()
        self.contacto()
        return bytes(self.output())


def _etiqueta_pdf(etiqueta):
    """Etiquetas como en el folleto: 'Transferencias' en lugar de 'CLABE', 'Tarjeta' sin el banco."""
    return {'CLABE': 'Transferencias'}.get(etiqueta, etiqueta.split(' ')[0])


def generar_pdf_tour(tour):
    return PDFTour(tour).generar()
