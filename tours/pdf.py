"""PDF informativo de un tour, armado con sus datos (sin subir nada a mano).

Diseño "Folleto Enjoying", con los colores y la letra del sitio público:
portada con foto, "tu viaje de un vistazo", itinerario en línea de tiempo con
fotos, qué incluye y puntos de salida, precios (por habitación, anticipo, meses
y cuentas) y un cierre con códigos QR para apartar por WhatsApp o ver el tour.
"""
import datetime
import math
import urllib.parse
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos

from reservaciones.utils import FUENTES, LOGO_PDF

from . import empresa
from .models import MESES_ES, dias_del_itinerario, regreso_del_tour, renglones

ANCHO, ALTO = 215.9, 279.4   # carta, en mm
MARGEN = 18
CONTENIDO = ANCHO - 2 * MARGEN
ALTO_PIE = 12
LIMITE = ALTO - ALTO_PIE - 6  # el contenido no baja de aquí
PX_POR_MM = 7                 # resolución de las fotos (~180 dpi)

# Colores del sitio público
ROSA = (201, 68, 136)
ROSA_OSCURO = (168, 51, 111)
ROSA_CLARO = (251, 234, 242)
VERDE = (48, 150, 15)
VERDE_CLARO = (234, 246, 229)
ROJO = (200, 55, 60)
ROJO_CLARO = (252, 236, 236)
TINTA = (43, 34, 48)
GRIS = (107, 100, 112)
BORDE = (238, 229, 233)
CREMA = (255, 249, 244)
BLANCO = (255, 255, 255)
WHATSAPP = (37, 211, 102)

PASOS = [
    ('Elige tu fecha', 'Escríbenos por WhatsApp y te confirmamos los lugares disponibles.'),
    ('Aparta tu lugar', 'Paga el anticipo y envíanos tu comprobante con los datos de los viajeros.'),
    ('Liquida y viaja', 'Liquida una semana antes y recibe tu pase de abordar por correo.'),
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


def _qr(texto):
    """Código QR en PNG, o None si falta la librería segno."""
    try:
        import segno
    except ImportError:
        return None
    buf = BytesIO()
    segno.make(texto, error='m', micro=False).save(buf, kind='png', scale=10, border=1, dark='#2B2230')
    buf.seek(0)
    return buf


def _etiqueta_cuenta(etiqueta):
    """'Tarjeta BBVA' → 'Tarjeta', 'Cuenta' y 'CLABE' se quedan."""
    return etiqueta.split(' ')[0]


class PDFTour(FPDF):
    def __init__(self, tour, url_tour=''):
        super().__init__(format='Letter')
        self.tour = tour
        self.url_tour = url_tour or f'https://{empresa.SITIO}/tour/{tour.slug}/'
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
        self.habitaciones = list(tour.precios_habitacion.all())
        self.dias = dias_del_itinerario(tour, self.fechas)
        self.regreso = self.texto_regreso()
        self.sin_pie = set()  # páginas con diseño propio (portada y cierre)
        self._franja = None

    def texto_regreso(self):
        """'26 de febrero · aprox. 22:00' (o solo lo capturado si no se entiende)."""
        regreso = self.datos_regreso = regreso_del_tour(self.tour, self.fechas)
        if not regreso['fechas'] and not regreso['hora']:
            return regreso['texto']
        fechas = ', '.join(_fecha(f) for f in regreso['fechas'][:4])
        if len(regreso['fechas']) > 4:
            fechas += ' y más'
        if regreso['hora']:
            return f"{fechas} · aprox. {regreso['hora']}" if fechas else f"Aprox. {regreso['hora']}"
        return fechas

    # ── Piezas comunes ──────────────────────────────────────────────────────
    def footer(self):
        if self.page_no() in self.sin_pie:
            return
        y = ALTO - ALTO_PIE
        self.set_draw_color(*BORDE)
        self.set_line_width(.3)
        self.line(MARGEN, y, ANCHO - MARGEN, y)
        self.set_font('Poppins', '', 8)
        self.set_text_color(*GRIS)
        self.set_xy(MARGEN, y + 1.5)
        self.cell(CONTENIDO / 3, 6, empresa.SITIO)
        self.cell(CONTENIDO / 3, 6, str(self.page_no()), align='C')
        self.cell(CONTENIDO / 3, 6, f'WhatsApp {empresa.TELEFONO}', align='R')
        self.set_fill_color(*ROSA)
        self.rect(0, ALTO - 1.8, ANCHO, 1.8, 'F')

    def pagina_a_sangre(self):
        self.add_page()
        self.sin_pie.add(self.page_no())

    def franja(self):
        """Bordado de colores arriba de la página; devuelve dónde termina."""
        if self._franja is None:
            self._franja = _franja_bordado(ANCHO, 12) or False
        if self._franja:
            self._franja.seek(0)
            self.image(self._franja, x=0, y=0, w=ANCHO, h=12)
        else:
            self.set_fill_color(*ROSA)
            self.rect(0, 0, ANCHO, 4, 'F')
        return 12

    def nueva_pagina(self, titulo, ceja=''):
        """Página con bordado, frase de adorno, título y logo; devuelve dónde empieza el contenido."""
        self.add_page()
        y = self.franja() + 9
        if ceja:
            self.set_font('Kaushan', '', 15)
            self.set_text_color(*ROSA)
            self.set_xy(MARGEN, y)
            self.cell(CONTENIDO * .7, 7, ceja)
            y += 7
        self.set_font('Poppins', 'B', 22)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO * .74, 11, titulo)
        self.image(str(LOGO_PDF), x=ANCHO - MARGEN - 34, y=y - 5, w=34)
        return y + 17

    ALTO_TITULO_SECCION = 31

    def seccion(self, y, titulo, ceja, alto_minimo=40):
        """Empieza una sección: sigue en la misma página (con su título y una línea arriba) si caben
        el título y al menos `alto_minimo` de contenido; si no, en una página nueva. Así no quedan
        medias hojas en blanco entre secciones."""
        if y is None or y + self.ALTO_TITULO_SECCION + alto_minimo > LIMITE:
            return self.nueva_pagina(titulo, ceja)
        y += 4
        self.set_draw_color(*BORDE)
        self.set_line_width(.3)
        self.line(MARGEN, y, ANCHO - MARGEN, y)
        y += 6
        self.set_font('Kaushan', '', 13)
        self.set_text_color(*ROSA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 6, ceja)
        y += 6
        self.set_font('Poppins', 'B', 18)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 9, titulo)
        return y + 15

    def lineas(self, ancho, alto_linea, texto):
        return len(self.multi_cell(ancho, alto_linea, texto, dry_run=True, output=MethodReturnValue.LINES))

    def texto_en(self, x, y, ancho, alto_linea, texto, alinear='L'):
        self.set_xy(x, y)
        self.multi_cell(ancho, alto_linea, texto, align=alinear, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return self.get_y()

    def ajustar_fuente(self, familia, estilo, tam, texto, ancho, minimo=7):
        """Achica la letra hasta que el texto quepa en una línea del ancho dado."""
        self.set_font(familia, estilo, tam)
        while self.get_string_width(texto) > ancho and tam > minimo:
            tam -= .5
            self.set_font(familia, estilo, tam)
        return tam

    def tarjeta(self, x, y, w, h, fondo=BLANCO, borde=BORDE, radio=4):
        self.set_fill_color(*fondo)
        if borde:
            self.set_draw_color(*borde)
            self.set_line_width(.3)
        self.rect(x, y, w, h, 'DF' if borde else 'F', round_corners=True, corner_radius=radio)

    def pastilla(self, x, y, texto, fondo, color, fuente=('PoppinsSemi', '', 10), alto=9, opacidad=None):
        """Etiqueta redondeada; devuelve el ancho que ocupó."""
        self.set_font(*fuente)
        ancho = self.get_string_width(texto) + alto * 1.2
        if opacidad is None:
            self.set_fill_color(*fondo)
            self.rect(x, y, ancho, alto, 'F', round_corners=True, corner_radius=alto / 2)
        else:
            with self.local_context(fill_opacity=opacidad):
                self.set_fill_color(*fondo)
                self.rect(x, y, ancho, alto, 'F', round_corners=True, corner_radius=alto / 2)
        self.set_text_color(*color)
        self.set_xy(x, y)
        self.cell(ancho, alto, texto, align='C')
        return ancho

    def nota(self, y, texto):
        self.set_font('Poppins', '', 8)
        self.set_text_color(*GRIS)
        return self.texto_en(MARGEN, y, CONTENIDO, 4.2, texto)

    # ── Íconos dibujados (rosa sobre un círculo rosa claro) ─────────────────
    def icono(self, tipo, cx, cy, r=6):
        self.set_fill_color(*ROSA_CLARO)
        self.ellipse(cx - r, cy - r, 2 * r, 2 * r, 'F')
        self.set_draw_color(*ROSA)
        self.set_fill_color(*ROSA)
        self.set_line_width(.6)
        if tipo == 'reloj':
            self.ellipse(cx - 3.2, cy - 3.2, 6.4, 6.4, 'D')
            self.line(cx, cy, cx, cy - 2.1)
            self.line(cx, cy, cx + 1.6, cy + .8)
        elif tipo == 'calendario':
            self.rect(cx - 3.2, cy - 2.6, 6.4, 5.6, 'D')
            self.rect(cx - 3.2, cy - 2.6, 6.4, 1.6, 'F')
            self.line(cx - 1.6, cy - 3.6, cx - 1.6, cy - 2.2)
            self.line(cx + 1.6, cy - 3.6, cx + 1.6, cy - 2.2)
        elif tipo in ('salida', 'regreso'):
            s = 1 if tipo == 'salida' else -1
            self.line(cx - 3 * s, cy, cx + 1.6 * s, cy)
            self.polygon([(cx + 3.4 * s, cy), (cx + 1.2 * s, cy - 1.9), (cx + 1.2 * s, cy + 1.9)], style='F')
        elif tipo == 'registro':
            self.persona(cx, cy - .4, 6.4, ROSA)
        elif tipo == 'bus':
            self.rect(cx - 3.3, cy - 3.2, 6.6, 5.6, 'F', round_corners=True, corner_radius=1)
            self.set_fill_color(*BLANCO)
            self.rect(cx - 2.5, cy - 2.4, 5, 2, 'F')
            self.set_fill_color(*ROSA_OSCURO)
            self.ellipse(cx - 2.7, cy + 1.8, 1.8, 1.8, 'F')
            self.ellipse(cx + .9, cy + 1.8, 1.8, 1.8, 'F')
        elif tipo == 'hotel':
            self.rect(cx - 2.8, cy - 3.6, 5.6, 7.2, 'F')
            self.set_fill_color(*BLANCO)
            for fila in range(3):
                for col in range(2):
                    self.rect(cx - 1.8 + col * 2.2, cy - 2.7 + fila * 2, 1.4, 1.2, 'F')
        elif tipo == 'ruta':
            self.ellipse(cx - 2.3, cy - 3.8, 4.6, 4.6, 'F')
            self.polygon([(cx - 2, cy - .8), (cx + 2, cy - .8), (cx, cy + 3.4)], style='F')
            self.set_fill_color(*BLANCO)
            self.ellipse(cx - .9, cy - 2.4, 1.8, 1.8, 'F')
        elif tipo == 'dinero':
            self.set_font('Poppins', 'B', 11)
            self.set_text_color(*ROSA)
            self.set_xy(cx - r, cy - r)
            self.cell(2 * r, 2 * r, '$', align='C')

    def persona(self, cx, cy, s, color):
        self.set_fill_color(*color)
        self.ellipse(cx - s * .26, cy - s * .52, s * .52, s * .52, 'F')
        self.rect(cx - s * .42, cy + s * .04, s * .84, s * .5, 'F', round_corners=True, corner_radius=s * .2)

    def palomita(self, x, y, s=3.6):
        self.set_draw_color(*VERDE)
        self.set_line_width(.8)
        self.polyline([(x, y + s * .55), (x + s * .38, y + s * .92), (x + s, y + s * .1)])

    def tache(self, x, y, s=3):
        self.set_draw_color(*ROJO)
        self.set_line_width(.8)
        self.line(x, y, x + s, y + s)
        self.line(x + s, y, x, y + s)

    def icono_contacto(self, tipo, x, y, lado=11):
        """Íconos de redes y oficina dibujados (no dependen de fuentes de íconos)."""
        if tipo == 'facebook':
            self.set_fill_color(24, 119, 242)
            self.ellipse(x, y, lado, lado, 'F')
            self.set_font('Poppins', 'B', lado * 1.25)
            self.set_text_color(*BLANCO)
            self.set_xy(x, y + lado * .06)
            self.cell(lado, lado, 'f', align='C')
        elif tipo == 'instagram':
            self.set_fill_color(214, 41, 118)
            self.rect(x, y, lado, lado, 'F', round_corners=True, corner_radius=lado * .3)
            self.set_draw_color(*BLANCO)
            self.set_line_width(.8)
            self.rect(x + lado * .2, y + lado * .2, lado * .6, lado * .6, 'D', round_corners=True, corner_radius=lado * .17)
            self.ellipse(x + lado * .36, y + lado * .36, lado * .28, lado * .28, 'D')
        elif tipo == 'whatsapp':
            # Círculo verde, globo de diálogo blanco con su colita y el auricular adentro
            self.set_fill_color(*WHATSAPP)
            self.ellipse(x, y, lado, lado, 'F')
            cx, cy = x + lado / 2, y + lado / 2
            self.set_draw_color(*BLANCO)
            self.set_fill_color(*BLANCO)
            self.set_line_width(lado * .075)
            self.ellipse(cx - lado * .3, cy - lado * .3, lado * .6, lado * .6, 'D')
            self.polygon([(cx - lado * .24, cy + lado * .13), (cx - lado * .34, cy + lado * .34),
                          (cx - lado * .11, cy + lado * .27)], style='F')
            # Auricular: un arco grueso (de arriba a la izquierda a abajo a la derecha) con sus extremos
            ax, ay, r, grosor = cx + lado * .03, cy - lado * .03, lado * .12, lado * .06
            angulos = [math.radians(70 + i * 130 / 12) for i in range(13)]
            exterior = [(ax + (r + grosor / 2) * math.cos(t), ay + (r + grosor / 2) * math.sin(t)) for t in angulos]
            interior = [(ax + (r - grosor / 2) * math.cos(t), ay + (r - grosor / 2) * math.sin(t)) for t in angulos]
            self.polygon(exterior + interior[::-1], style='F')
            for t in (angulos[0], angulos[-1]):
                ex, ey, er = ax + r * math.cos(t), ay + r * math.sin(t), lado * .055
                self.ellipse(ex - er, ey - er, 2 * er, 2 * er, 'F')
        else:
            self.set_fill_color(*ROSA)
            self.ellipse(x + lado * .15, y, lado * .7, lado * .7, 'F')
            self.polygon([(x + lado * .2, y + lado * .5), (x + lado * .8, y + lado * .5), (x + lado * .5, y + lado)],
                         style='F')
            self.set_fill_color(*BLANCO)
            self.ellipse(x + lado * .36, y + lado * .2, lado * .28, lado * .28, 'F')

    # ── 1. Portada ──────────────────────────────────────────────────────────
    def portada(self):
        tour = self.tour
        self.pagina_a_sangre()
        foto = _foto(tour.imagen_principal, ANCHO, ALTO)
        if foto:
            self.image(foto, x=0, y=0, w=ANCHO, h=ALTO)
        else:
            self.set_fill_color(*ROSA)
            self.rect(0, 0, ANCHO, ALTO, 'F')
        # Velo arriba para el logo y degradado oscuro abajo para el texto
        with self.local_context(fill_opacity=.22):
            self.set_fill_color(*TINTA)
            self.rect(0, 0, ANCHO, 42, 'F')
        y0, bandas = ALTO * .4, 16
        alto_banda = (ALTO - y0) / bandas
        for i in range(bandas):
            with self.local_context(fill_opacity=min(.85, .05 + i * .055)):
                self.set_fill_color(*TINTA)
                self.rect(0, y0 + i * alto_banda, ANCHO, alto_banda, 'F')

        logo = _imagen_sitio('logoborde.png')
        if logo:
            self.image(logo, x=MARGEN, y=12, w=62)

        # De abajo hacia arriba: dirección web, etiquetas, título y subtítulo
        self.set_font('Poppins', '', 9)
        self.set_text_color(*BLANCO)
        self.set_char_spacing(2)
        self.set_xy(MARGEN, ALTO - 18)
        self.cell(CONTENIDO, 6, empresa.SITIO.upper())
        self.set_char_spacing(0)

        y_etiquetas = ALTO - 42
        x = MARGEN
        if tour.duracion:
            x += self.pastilla(x, y_etiquetas, tour.duracion, BLANCO, BLANCO, opacidad=.22) + 3
        if self.fechas:
            fecha = _fecha(self.fechas[0]).capitalize()
            if len(self.fechas) > 1:
                fecha += f' y {len(self.fechas) - 1} fecha{"s" if len(self.fechas) > 2 else ""} más'
        else:
            fecha = 'Próximas fechas muy pronto'
        x += self.pastilla(x, y_etiquetas, fecha, BLANCO, BLANCO, opacidad=.22) + 3
        self.pastilla(x, y_etiquetas, f'Desde {_dinero(tour.costo)} por persona', ROSA, BLANCO,
                      fuente=('Poppins', 'B', 10.5))

        tam = 40
        self.set_font('Poppins', 'B', tam)
        while self.lineas(CONTENIDO, tam * .44, tour.titulo) > 3 and tam > 24:
            tam -= 2
            self.set_font('Poppins', 'B', tam)
        alto_linea = tam * .44
        alto_titulo = self.lineas(CONTENIDO, alto_linea, tour.titulo) * alto_linea
        y_titulo = y_etiquetas - 7 - alto_titulo
        self.set_text_color(*BLANCO)
        self.texto_en(MARGEN, y_titulo, CONTENIDO, alto_linea, tour.titulo)

        subtitulo = tour.subtitulo_tarjeta or tour.titulo_descripcion
        if subtitulo:
            self.set_font('PoppinsSemi', '', 11)
            self.set_char_spacing(1.5)
            self.set_text_color(255, 214, 236)
            self.set_xy(MARGEN, y_titulo - 9)
            self.cell(CONTENIDO, 7, subtitulo.upper())
            self.set_char_spacing(0)

    # ── 2. Tu viaje de un vistazo ───────────────────────────────────────────
    def vistazo(self):
        tour = self.tour
        y = self.nueva_pagina('Tu viaje de un vistazo', ceja='Conoce')
        if self.fechas:
            fechas = ', '.join(_fecha(f) for f in self.fechas[:6]) + (' y más' if len(self.fechas) > 6 else '')
        else:
            fechas = 'Próximamente'
        celdas = [
            ('reloj', 'Duración', tour.duracion),
            ('calendario', 'Fecha de salida' if len(self.fechas) == 1 else 'Fechas de salida', fechas),
            ('registro', 'Registro', tour.inicio_registro),
            ('regreso', 'Regreso', self.regreso),
            ('bus', 'Transporte', tour.tipo_transporte),
            ('hotel', 'Hotel', tour.hotel),
            ('ruta', 'Tiempo de traslado', tour.tiempo_traslado),
            ('dinero', 'Anticipo', f'{_dinero(tour.anticipo)} por persona' if tour.anticipo else ''),
        ]
        celdas = [c for c in celdas if c[2]]

        ancho = (CONTENIDO - 6) / 2
        ancho_valor = ancho - 25
        for i in range(0, len(celdas), 2):
            fila = celdas[i:i + 2]
            self.set_font('PoppinsSemi', '', 10.5)
            alto = max(max(self.lineas(ancho_valor, 5, c[2]) for c in fila) * 5 + 13, 21)
            for n, (icono, etiqueta, valor) in enumerate(fila):
                x = MARGEN + n * (ancho + 6)
                self.tarjeta(x, y, ancho, alto)
                self.icono(icono, x + 11, y + alto / 2)
                self.set_font('Poppins', '', 7.5)
                self.set_char_spacing(.5)
                self.set_text_color(*GRIS)
                self.set_xy(x + 21, y + 4)
                self.cell(ancho_valor, 5, etiqueta.upper())
                self.set_char_spacing(0)
                self.set_font('PoppinsSemi', '', 10.5)
                self.set_text_color(*TINTA)
                self.texto_en(x + 21, y + 9, ancho_valor, 5, valor)
            y += alto + 4
        y += 4
        return self.descripcion(y)

    def descripcion(self, y):
        """Recuadro crema con la descripción; si no cabe, va en su propia página."""
        tour = self.tour
        titulo = tour.titulo_descripcion or 'Sobre este viaje'
        ancho = CONTENIDO - 16

        def alto_con(tam):
            self.set_font('PoppinsSemi', '', 13)
            alto = self.lineas(ancho, 6.5, titulo) * 6.5 + 4
            self.set_font('Poppins', '', tam)
            return alto + self.lineas(ancho, tam * .53, tour.descripcion) * tam * .53 + 14

        tam = 10.5
        while alto_con(tam) > LIMITE - y and tam > 8.5:
            tam -= .5
        if alto_con(tam) > LIMITE - y:
            y = self.nueva_pagina('Sobre este viaje', ceja='Conoce')
            tam = 10.5
            while alto_con(tam) > LIMITE - y and tam > 7:
                tam -= .5
        alto = min(alto_con(tam), LIMITE - y)
        self.tarjeta(MARGEN, y, CONTENIDO, alto, fondo=CREMA, borde=None, radio=5)
        self.set_fill_color(*ROSA)
        self.rect(MARGEN, y + 6, 1.6, 12, 'F')
        self.set_font('PoppinsSemi', '', 13)
        self.set_text_color(*ROSA_OSCURO)
        fin = self.texto_en(MARGEN + 8, y + 6, ancho, 6.5, titulo) + 4
        self.set_font('Poppins', '', tam)
        self.set_text_color(*GRIS)
        self.texto_en(MARGEN + 8, fin, ancho, tam * .53, tour.descripcion, 'J')
        return y + alto + 2

    # ── 3. Itinerario en línea de tiempo ────────────────────────────────────
    def itinerario(self, y=None):
        fotos = list(self.fotos)
        if not self.dias and not fotos:
            return y
        y = self.seccion(y, 'Itinerario', 'Disfruta', alto_minimo=48)
        x_linea = MARGEN + 4
        x_texto = MARGEN + 13
        hay_fotos = bool(fotos)
        ancho_foto = CONTENIDO * .36
        alto_foto = ancho_foto * .62
        ancho_texto = (CONTENIDO * .6 - 13) if hay_fotos else CONTENIDO - 13

        for n, dia in enumerate(self.dias):
            foto = fotos.pop(0) if fotos else None
            encabezado = f"Día {dia['dia']}" + (f" ({dia['semana']})" if dia['semana'] else '')
            self.set_font('Poppins', 'B', 11)
            alto_texto = 7 + (self.lineas(ancho_texto, 5.4, dia['titulo']) * 5.4 + 1 if dia['titulo'] else 0)
            self.set_font('Poppins', '', 10)
            alto_texto += sum(self.lineas(ancho_texto - 5, 5, a) * 5 + 1.6 for a in dia['actividades'])
            alto = max(alto_texto, alto_foto + 2 if foto else 0) + 7
            if y + min(alto, max(40, alto_foto + 2 if foto else 0)) > LIMITE:  # la foto del día no se sale
                y = self.nueva_pagina('Itinerario', ceja='Disfruta')
            inicio = y

            # Punto de la línea de tiempo y encabezado del día
            self.set_fill_color(*ROSA_CLARO)
            self.ellipse(x_linea - 3.4, y, 6.8, 6.8, 'F')
            self.set_fill_color(*ROSA)
            self.ellipse(x_linea - 1.9, y + 1.5, 3.8, 3.8, 'F')
            self.set_font('Poppins', 'B', 13)
            self.set_text_color(*TINTA)
            self.set_xy(x_texto, y)
            self.cell(ancho_texto, 7, encabezado)
            y += 7.5
            if dia['titulo']:
                self.set_font('PoppinsSemi', '', 11)
                self.set_text_color(*ROSA_OSCURO)
                y = self.texto_en(x_texto, y, ancho_texto, 5.4, dia['titulo']) + 1

            if foto:
                self.foto_con_texto(foto, MARGEN + CONTENIDO - ancho_foto, inicio, ancho_foto, alto_foto)

            for actividad in dia['actividades']:
                self.set_font('Poppins', '', 10)
                alto_act = self.lineas(ancho_texto - 5, 5, actividad) * 5
                if y + alto_act > LIMITE:  # día muy largo: sigue en otra página
                    self.linea_tiempo(x_linea, inicio, LIMITE)
                    y = inicio = self.nueva_pagina('Itinerario', ceja='Disfruta')
                self.set_fill_color(*ROSA)
                self.ellipse(x_texto, y + 2, 1.6, 1.6, 'F')
                self.set_text_color(*TINTA)
                y = self.texto_en(x_texto + 5, y, ancho_texto - 5, 5, actividad) + 1.6

            if foto and y < inicio + alto_foto + 2:
                y = inicio + alto_foto + 2
            if n < len(self.dias) - 1:
                self.linea_tiempo(x_linea, inicio, y + 7)
            y += 7

        if fotos:
            y = self.galeria(fotos, y)
        if self.dias and y + 8 <= LIMITE:
            y = self.nota(y, 'Los horarios son aproximados y pueden variar por clima, tráfico u otros imprevistos.') + 2
        return y

    def linea_tiempo(self, x, desde, hasta):
        self.set_draw_color(*BORDE)
        self.set_line_width(.8)
        self.line(x, desde + 7.5, x, hasta)

    def foto_con_texto(self, foto, x, y, ancho, alto):
        imagen = _foto(foto.imagen, ancho, alto)
        if imagen:
            self.image(imagen, x=x, y=y, w=ancho, h=alto)
        else:
            self.set_fill_color(*BORDE)
            self.rect(x, y, ancho, alto, 'F')
        if foto.texto:
            with self.local_context(fill_opacity=.6):
                self.set_fill_color(*TINTA)
                self.rect(x, y + alto - 9, ancho, 9, 'F')
            self.ajustar_fuente('PoppinsSemi', '', 9.5, foto.texto, ancho - 6)
            self.set_text_color(*BLANCO)
            self.set_xy(x + 3, y + alto - 9)
            self.cell(ancho - 6, 9, foto.texto, align='C')

    def galeria(self, fotos, y):
        """Fotos que sobran del itinerario: como máximo 4, en pares (dos por fila). Si queda una
        sola en la última fila, va centrada al mismo tamaño en lugar de estirarse."""
        separacion = 6
        ancho = (CONTENIDO - separacion) / 2
        alto = ancho * .66
        fotos = fotos[:4]
        y += 2  # sin título: las fotos siguen al itinerario
        for i in range(0, len(fotos), 2):
            fila = fotos[i:i + 2]
            if y + alto > LIMITE:
                y = self.nueva_pagina('Itinerario', ceja='Disfruta')
            x = MARGEN if len(fila) == 2 else MARGEN + (CONTENIDO - ancho) / 2
            for foto in fila:
                self.foto_con_texto(foto, x, y, ancho, alto)
                x += ancho + separacion
            y += alto + separacion
        return y

    # ── 4. Qué incluye y puntos de salida ───────────────────────────────────
    def incluye(self, y=None):
        tour = self.tour
        incluye = renglones(tour.incluye)
        no_incluye = renglones(tour.no_incluye)
        ancho = (CONTENIDO - 8) / 2

        def alto_lista(items, ancho_texto):
            self.set_font('Poppins', '', 10.5)
            return 16 + sum(self.lineas(ancho_texto, 5.4, i) * 5.4 + 2.4 for i in items)

        alto_inc = alto_lista(incluye, ancho - 18)
        alto_no = alto_lista(no_incluye, ancho - 18) if no_incluye else 0
        # Las dos tarjetas lado a lado si caben (aquí o en una página nueva); si no, en lista corrida
        alto_tarjetas = max(alto_inc, alto_no)
        y = self.seccion(y, '¿Qué incluye tu viaje?', 'Todo listo',
                         alto_minimo=alto_tarjetas if no_incluye and alto_tarjetas < 150 else 40)
        if no_incluye and alto_tarjetas <= LIMITE - y:
            alto = max(alto_inc, alto_no)
            self.lista_en_tarjeta(incluye, MARGEN, y, ancho, alto, incluido=True)
            self.lista_en_tarjeta(no_incluye, MARGEN + ancho + 8, y, ancho, alto, incluido=False)
            y += alto + 10
        else:
            y = self.lista_corrida(incluye, y, incluido=True)
            if no_incluye:
                y = self.lista_corrida(no_incluye, y + 4, incluido=False)
            y += 6
        return self.puntos_salida(y)

    def lista_en_tarjeta(self, items, x, y, ancho, alto, incluido):
        self.tarjeta(x, y, ancho, alto, fondo=VERDE_CLARO if incluido else ROJO_CLARO, borde=None, radio=5)
        self.set_font('Poppins', 'B', 12)
        self.set_text_color(*(VERDE if incluido else ROJO))
        self.set_xy(x + 8, y + 5)
        self.cell(ancho - 16, 7, 'Incluye' if incluido else 'No incluye')
        fila = y + 15
        for item in items:
            if incluido:
                self.palomita(x + 8, fila + 1)
            else:
                self.tache(x + 8.3, fila + 1.2)
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*TINTA)
            fila = self.texto_en(x + 15, fila, ancho - 18, 5.4, item) + 2.4

    def lista_corrida(self, items, y, incluido):
        """Lista a todo lo ancho que puede seguir en otra página (cuando es muy larga)."""
        titulo = 'Incluye' if incluido else 'No incluye'
        self.set_font('Poppins', 'B', 13)
        self.set_text_color(*(VERDE if incluido else ROJO))
        if y + 20 > LIMITE:
            y = self.nueva_pagina('¿Qué incluye tu viaje?', ceja='Todo listo')
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 8, titulo)
        y += 10
        for item in items:
            self.set_font('Poppins', '', 10.5)
            alto = self.lineas(CONTENIDO - 10, 5.4, item) * 5.4
            if y + alto > LIMITE:
                y = self.nueva_pagina('¿Qué incluye tu viaje?', ceja='Todo listo')
            if incluido:
                self.palomita(MARGEN, y + 1)
            else:
                self.tache(MARGEN + .3, y + 1.2)
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*TINTA)
            y = self.texto_en(MARGEN + 8, y, CONTENIDO - 10, 5.4, item) + 2.4
        return y

    def puntos_salida(self, y):
        tour = self.tour
        puntos = tour.puntos_salida
        hora_regreso = self.datos_regreso['hora']  # en la pastilla solo la hora, para que no sea muy larga
        horarios = [(e, v) for e, v in (('Registro', tour.inicio_registro),
                                        ('Regreso', f'aprox. {hora_regreso}' if hora_regreso else self.regreso)) if v]
        if not puntos and not horarios:
            return y
        if y + 40 > LIMITE:
            y = self.nueva_pagina('Puntos de salida', ceja='Nos vemos en')
        else:
            self.icono('ruta', MARGEN + 5, y + 4, r=5)
            self.set_font('Poppins', 'B', 14)
            self.set_text_color(*TINTA)
            self.set_xy(MARGEN + 13, y)
            self.cell(CONTENIDO - 13, 8, 'Puntos de salida')
            y += 12
        x = MARGEN
        for etiqueta, valor in horarios:
            x += self.pastilla(x, y, f'{etiqueta} {valor}', ROSA_CLARO, ROSA_OSCURO, fuente=('PoppinsSemi', '', 9),
                               alto=7.5) + 3
        if horarios:
            y += 12
        for n, punto in enumerate(puntos, start=1):
            self.set_font('Poppins', '', 10.5)
            ancho_lugar = CONTENIDO - 12 - (32 if punto['hora'] else 0)
            alto = max(self.lineas(ancho_lugar, 5.4, punto['lugar']) * 5.4, 7) + 4
            if y + alto > LIMITE:
                y = self.nueva_pagina('Puntos de salida', ceja='Nos vemos en')
            self.set_fill_color(*ROSA)
            self.ellipse(MARGEN, y, 7, 7, 'F')
            self.set_font('Poppins', 'B', 8.5)
            self.set_text_color(*BLANCO)
            self.set_xy(MARGEN, y)
            self.cell(7, 7, str(n), align='C')
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*TINTA)
            self.texto_en(MARGEN + 11, y + .8, ancho_lugar, 5.4, punto['lugar'])
            if punto['hora']:
                self.set_font('PoppinsSemi', '', 9.5)
                ancho_hora = self.get_string_width(punto['hora']) + 8
                self.pastilla(ANCHO - MARGEN - ancho_hora, y, punto['hora'], ROSA_CLARO, ROSA_OSCURO,
                              fuente=('PoppinsSemi', '', 9.5), alto=7)
            y += alto
            self.set_draw_color(*BORDE)
            self.set_line_width(.3)
            self.line(MARGEN + 11, y - 2, ANCHO - MARGEN, y - 2)
        return y + 4

    # ── 5. Precios, anticipo, meses y cuentas ───────────────────────────────
    def precios(self, y=None):
        tour = self.tour
        alto_precio = (50 if any(h.costo_frecuente for h in self.habitaciones) else 41) if self.habitaciones else 34
        y = self.seccion(y, 'Precios', 'Por persona', alto_minimo=alto_precio + 30)
        y = self.tarjetas_habitacion(y) if self.habitaciones else self.precio_general(y)
        con_frecuente = tour.costo_frecuente or any(h.costo_frecuente for h in self.habitaciones)
        if con_frecuente:
            y = self.nota(y - 2, 'Precio de viajero frecuente: lo obtienes después de tu primer viaje con '
                                 'nosotros y se mantiene si vuelves a viajar antes de un año.') + 5
        y = self.anticipo(y)
        y = self.meses(y)
        self.cuentas(y)

    def precio_general(self, y):
        tour = self.tour
        alto = 34
        self.tarjeta(MARGEN, y, CONTENIDO, alto, fondo=ROSA, borde=None, radio=6)
        columnas = [('Precio normal', tour.costo)]
        if tour.costo_frecuente:
            columnas.append(('Viajero frecuente', tour.costo_frecuente))
        ancho = CONTENIDO / len(columnas)
        for i, (etiqueta, monto) in enumerate(columnas):
            x = MARGEN + i * ancho
            self.set_font('Poppins', '', 10)
            self.set_text_color(255, 214, 236)
            self.set_xy(x, y + 6)
            self.cell(ancho, 6, etiqueta.upper(), align='C')
            self.set_font('Poppins', 'B', 28)
            self.set_text_color(*BLANCO)
            self.set_xy(x, y + 13)
            self.cell(ancho, 14, _dinero(monto), align='C')
        if len(columnas) == 2:
            self.set_draw_color(255, 214, 236)
            self.set_line_width(.3)
            self.line(MARGEN + ancho, y + 8, MARGEN + ancho, y + alto - 8)
        return y + alto + 8

    def tarjetas_habitacion(self, y):
        n = len(self.habitaciones)
        por_fila = 2 if n in (2, 4) else min(3, n)
        separacion = 5
        ancho = (CONTENIDO - (por_fila - 1) * separacion) / por_fila
        con_frecuente = any(h.costo_frecuente for h in self.habitaciones)
        alto = 50 if con_frecuente else 41
        for i in range(0, n, por_fila):
            if y + alto > LIMITE:
                y = self.nueva_pagina('Precios', ceja='Por persona')
            for col, h in enumerate(self.habitaciones[i:i + por_fila]):
                x = MARGEN + col * (ancho + separacion)
                self.tarjeta(x, y, ancho, alto)
                # Banda rosa con el nombre (esquinas de abajo cuadradas)
                self.set_fill_color(*ROSA)
                self.rect(x, y, ancho, 11, 'F', round_corners=True, corner_radius=4)
                self.rect(x, y + 6, ancho, 5, 'F')
                nombre = f'Habitación {h.nombre}'
                self.ajustar_fuente('PoppinsSemi', '', 10.5, nombre, ancho - 6)
                self.set_text_color(*BLANCO)
                self.set_xy(x, y)
                self.cell(ancho, 11, nombre, align='C')
                # Una figura por persona y las camas
                personas = min(h.personas, 8)
                paso = 4.4
                x0 = x + ancho / 2 - (personas - 1) * paso / 2
                for p in range(personas):
                    self.persona(x0 + p * paso, y + 17, 4.2, ROSA)
                self.set_font('Poppins', '', 8)
                self.set_text_color(*GRIS)
                self.set_xy(x, y + 20.5)
                self.cell(ancho, 5, f'{h.personas} personas · {h.camas} cama{"s" if h.camas != 1 else ""}', align='C')
                self.set_font('Poppins', 'B', 19)
                self.set_text_color(*TINTA)
                self.set_xy(x, y + 27)
                self.cell(ancho, 10, _dinero(h.costo), align='C')
                if h.costo_frecuente:
                    texto = f'Frecuente {_dinero(h.costo_frecuente)}'
                    self.set_font('PoppinsSemi', '', 8.5)
                    ancho_p = self.get_string_width(texto) + 9
                    self.pastilla(x + (ancho - ancho_p) / 2, y + 39.5, texto, VERDE_CLARO, VERDE,
                                  fuente=('PoppinsSemi', '', 8.5), alto=7)
            y += alto + 5
        return y + 3

    def anticipo(self, y):
        tour = self.tour
        if tour.anticipo:
            titulo = f'Aparta con {_dinero(tour.anticipo)} por persona'
        else:
            titulo = 'Aparta tu lugar con un anticipo'
        if len(self.fechas) == 1:
            limite = self.fechas[0] - datetime.timedelta(days=7)
            detalle = f'y liquida a más tardar el {_fecha(limite)}. Al liquidar recibes tu pase de abordar.'
        else:
            detalle = 'y liquida a más tardar una semana antes de tu salida. Al liquidar recibes tu pase de abordar.'
        alto = 21
        if y + alto > LIMITE:
            y = self.nueva_pagina('Precios', ceja='Por persona')
        self.tarjeta(MARGEN, y, CONTENIDO, alto, fondo=ROSA_CLARO, borde=None, radio=5)
        self.icono('dinero', MARGEN + 11, y + alto / 2, r=6)
        self.set_fill_color(*BLANCO)
        self.set_font('Poppins', 'B', 12)
        self.set_text_color(*ROSA_OSCURO)
        self.set_xy(MARGEN + 21, y + 3.5)
        self.cell(CONTENIDO - 26, 7, titulo)
        self.set_font('Poppins', '', 9)
        self.set_text_color(*TINTA)
        self.texto_en(MARGEN + 21, y + 10.5, CONTENIDO - 26, 4.6, detalle)
        return y + alto + 8

    def meses(self, y):
        pagos = empresa.pagos_a_meses(self.tour.costo)
        alto = 25
        if y + 12 + alto + 8 > LIMITE:
            y = self.nueva_pagina('Formas de pago', ceja='Facilidades')
        self.set_font('Poppins', 'B', 13)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 7, 'Paga a meses con tarjeta')
        y += 10
        separacion = 4
        ancho = (CONTENIDO - (len(pagos) - 1) * separacion) / len(pagos)
        for i, pago in enumerate(pagos):
            x = MARGEN + i * (ancho + separacion)
            self.tarjeta(x, y, ancho, alto)
            self.set_font('PoppinsSemi', '', 9)
            self.set_text_color(*ROSA)
            self.set_xy(x, y + 3)
            self.cell(ancho, 5, f'{pago["n"]} meses', align='C')
            self.set_font('Poppins', 'B', 15)
            self.set_text_color(*TINTA)
            self.set_xy(x, y + 8.5)
            self.cell(ancho, 7, _dinero(pago['cuota']), align='C')
            self.set_font('Poppins', '', 7.5)
            self.set_text_color(*GRIS)
            self.set_xy(x, y + 16)
            self.cell(ancho, 5, f'al mes · total {_dinero(pago["total"])}', align='C')
        y += alto + 2
        return self.nota(y, f'*Con base en el precio de {_dinero(self.tour.costo)}. Ya incluye la comisión bancaria. '
                            'Aceptamos tarjetas de bancos participantes en Clip y PayPal.') + 6

    def cuentas(self, y):
        cuentas = empresa.CUENTAS
        separacion = 4
        ancho = (CONTENIDO - (len(cuentas) - 1) * separacion) / len(cuentas)
        alto = 18 + max(len(c['datos']) for c in cuentas) * 9
        if y + 10 + alto + 8 > LIMITE:
            y = self.nueva_pagina('Formas de pago', ceja='Facilidades')
        self.set_font('Poppins', 'B', 13)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 7, 'Depósito o transferencia')
        y += 10
        for i, cuenta in enumerate(cuentas):
            x = MARGEN + i * (ancho + separacion)
            self.tarjeta(x, y, ancho, alto)
            self.set_fill_color(*cuenta['color'])
            self.rect(x + 5, y, ancho - 10, 1.4, 'F')
            logo = _imagen_sitio('iconospagos', cuenta['logo'])
            if logo:
                try:
                    self.image(logo, x=x + 5, y=y + 4, w=22, h=9, keep_aspect_ratio=True)
                except Exception:
                    logo = None
            if not logo:
                self.set_font('PoppinsSemi', '', 10)
                self.set_text_color(*cuenta['color'])
                self.set_xy(x + 5, y + 4)
                self.cell(ancho - 10, 9, cuenta['banco'])
            fila = y + 16
            for dato in cuenta['datos']:
                self.set_font('Poppins', '', 7)
                self.set_text_color(*GRIS)
                self.set_xy(x + 5, fila)
                self.cell(ancho - 10, 3.6, _etiqueta_cuenta(dato['etiqueta']).upper())
                self.ajustar_fuente('PoppinsSemi', '', 9.5, dato['valor'], ancho - 10)
                self.set_text_color(*TINTA)
                self.set_xy(x + 5, fila + 3.8)
                self.cell(ancho - 10, 4.6, dato['valor'])
                fila += 9
        y += alto + 3
        self.set_font('Poppins', '', 9)
        self.set_text_color(*GRIS)
        self.set_xy(MARGEN, y)
        self.cell(CONTENIDO, 5, f'A nombre de {empresa.TITULAR_CUENTAS}', align='C')

    # ── 6. Cierre: ¿Listo para viajar? ──────────────────────────────────────
    def cierre(self):
        tour = self.tour
        self.pagina_a_sangre()
        alto_foto = 92
        fondo = self.fotos[-1].imagen if self.fotos else tour.imagen_principal
        foto = _foto(fondo, ANCHO, alto_foto)
        if foto:
            self.image(foto, x=0, y=0, w=ANCHO, h=alto_foto)
        else:
            self.set_fill_color(*ROSA)
            self.rect(0, 0, ANCHO, alto_foto, 'F')
        bandas = 10
        for i in range(bandas):
            with self.local_context(fill_opacity=min(.8, .08 + i * .07)):
                self.set_fill_color(*TINTA)
                self.rect(0, alto_foto * .35 + i * alto_foto * .065, ANCHO, alto_foto * .065, 'F')
        logo = _imagen_sitio('logoborde.png')
        if logo:
            self.image(logo, x=MARGEN, y=10, w=48)
        self.set_font('Poppins', 'B', 30)
        self.set_text_color(*BLANCO)
        self.set_xy(MARGEN, alto_foto - 32)
        self.cell(CONTENIDO, 14, '¿Listo para viajar?')
        self.set_font('Poppins', '', 12)
        self.set_text_color(255, 214, 236)
        self.set_xy(MARGEN, alto_foto - 18)
        self.cell(CONTENIDO, 7, f'Aparta tu lugar en {tour.titulo}')

        # Códigos QR: apartar por WhatsApp y ver el tour en línea
        y = alto_foto + 9
        mensaje = urllib.parse.quote(f'Hola, quiero apartar en el tour {tour.titulo}')
        enlace_wa = f'https://wa.me/{empresa.WHATSAPP}?text={mensaje}'
        tarjetas = [
            ('Aparta por WhatsApp', 'Escanea el código y mándanos un mensaje.', f'(52) {empresa.TELEFONO}', enlace_wa),
            ('Ve el tour en línea', 'Fotos, fechas e itinerario siempre actualizados.',
             self.url_tour.split('://')[-1].rstrip('/').replace('/', '\n/', 1), self.url_tour),
        ]
        ancho = (CONTENIDO - 8) / 2
        alto = 56
        for i, (titulo, texto, dato, enlace) in enumerate(tarjetas):
            x = MARGEN + i * (ancho + 8)
            self.tarjeta(x, y, ancho, alto, radio=5)
            qr = _qr(enlace)
            lado_qr = 34
            if qr:
                self.image(qr, x=x + 6, y=y + 6, w=lado_qr, h=lado_qr)
                x_texto = x + 6 + lado_qr + 5
            else:
                x_texto = x + 7
            ancho_texto = x + ancho - 5 - x_texto
            self.set_font('Poppins', 'B', 11.5)
            self.set_text_color(*TINTA)
            fin = self.texto_en(x_texto, y + 9, ancho_texto, 5.6, titulo)
            self.set_font('Poppins', '', 8.5)
            self.set_text_color(*GRIS)
            fin = self.texto_en(x_texto, fin + 1.5, ancho_texto, 4.4, texto)
            # Teléfono o dirección del tour debajo del QR, a todo lo ancho de la tarjeta
            # (la dirección va en dos renglones: dominio y ruta; si aun así no cabe, se parte)
            self.set_font('PoppinsSemi', '', 8.5)
            self.set_text_color(*ROSA)
            self.texto_en(x + 6, max(y + 6 + lado_qr + 3, fin + 2), ancho - 12, 4.4, dato)
            self.link(x, y, ancho, alto, enlace)
        y += alto + 10

        # Tres pasos para apartar
        ancho = (CONTENIDO - 12) / 3
        for i, (titulo, texto) in enumerate(PASOS):
            x = MARGEN + i * (ancho + 6)
            self.set_fill_color(*ROSA)
            self.ellipse(x, y, 9, 9, 'F')
            self.set_font('Poppins', 'B', 11)
            self.set_text_color(*BLANCO)
            self.set_xy(x, y)
            self.cell(9, 9, str(i + 1), align='C')
            self.set_font('PoppinsSemi', '', 10.5)
            self.set_text_color(*TINTA)
            self.set_xy(x + 12, y + 1.5)
            self.cell(ancho - 12, 6, titulo)
            self.set_font('Poppins', '', 8.5)
            self.set_text_color(*GRIS)
            self.texto_en(x, y + 12, ancho, 4.4, texto)
        y += 34

        # Contacto en dos columnas
        self.set_draw_color(*BORDE)
        self.set_line_width(.3)
        self.line(MARGEN, y, ANCHO - MARGEN, y)
        y += 6
        filas = [
            ('facebook', 'Facebook', f'/{empresa.FACEBOOK}', f'https://www.facebook.com/{empresa.FACEBOOK}'),
            ('instagram', 'Instagram', f'@{empresa.INSTAGRAM}', f'https://www.instagram.com/{empresa.INSTAGRAM}'),
            ('whatsapp', 'WhatsApp', f'(52) {empresa.TELEFONO}', f'https://wa.me/{empresa.WHATSAPP}'),
            ('oficina', 'Oficina', empresa.OFICINA, ''),
        ]
        ancho = (CONTENIDO - 8) / 2
        for i, (icono, etiqueta, valor, enlace) in enumerate(filas):
            x = MARGEN + (i % 2) * (ancho + 8)
            fila_y = y + (i // 2) * 17
            self.icono_contacto(icono, x, fila_y)
            self.set_font('Poppins', '', 7.5)
            self.set_text_color(*GRIS)
            self.set_xy(x + 15, fila_y - .5)
            self.cell(ancho - 15, 4, etiqueta.upper())
            self.set_font('PoppinsSemi', '', 9.5)
            self.set_text_color(*TINTA)
            self.texto_en(x + 15, fila_y + 3.8, ancho - 15, 4.6, valor)
            if enlace:
                self.link(x, fila_y - 1, ancho, 13, enlace)
        y += 36

        self.set_font('Poppins', '', 8.5)
        self.set_text_color(*GRIS)
        self.set_xy(MARGEN, y)
        terminos = f'{empresa.SITIO}/terminos.html'
        self.cell(CONTENIDO, 5, f'Consulta los términos y condiciones en {terminos}', align='C',
                  link=f'https://{terminos}')
        self.set_fill_color(*ROSA)
        self.rect(0, ALTO - 6, ANCHO, 6, 'F')

    def generar(self):
        self.portada()
        y = self.vistazo()
        y = self.itinerario(y)
        y = self.incluye(y)
        self.precios(y)
        self.cierre()
        return bytes(self.output())


def generar_pdf_tour(tour, url_tour=''):
    return PDFTour(tour, url_tour).generar()
