"""PDF informativo de un tour, armado con sus datos (sin subir nada a mano).

Usa fpdf2 y las mismas fuentes del pase de abordar. Páginas: portada, descripción,
itinerario, qué incluye y puntos de reunión, precio y formas de pago, pasos para
reservar y contacto.
"""
import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos

from reservaciones.utils import FUENTES, LOGO_PDF

from . import empresa
from .models import MESES_ES

ANCHO, ALTO = 215.9, 279.4   # carta, en mm
MARGEN = 18
CONTENIDO = ANCHO - 2 * MARGEN
ALTO_PIE = 10
PX_POR_MM = 7                # resolución de las fotos (~180 dpi)

ROSA = (201, 68, 136)
ROSA_CLARO = (251, 234, 242)
NARANJA = (232, 128, 20)
VERDE = (76, 168, 38)
TINTA = (43, 34, 48)
GRIS = (107, 100, 112)
CREMA = (255, 249, 244)
BLANCO = (255, 255, 255)

PASOS = [
    ('Consulta', 'Contáctanos y confirma la disponibilidad de lugares.'),
    ('Reserva', 'Haz el pago completo o el apartado de tus lugares con cualquiera de nuestros medios de pago.'),
    ('Confirma tus datos', 'Envíanos la imagen de tu comprobante junto con los datos de los viajeros: '
                           'nombre, teléfono, correo y cumpleaños (opcional).'),
    ('Recibe tu reserva', 'Recibe en tu correo tu reservación detallada.'),
    ('Liquida tu lugar', 'Haz tu pago completo hasta una semana antes del viaje para recibir tu pase de abordar.'),
]


def _dinero(valor):
    valor = Decimal(valor)
    return f'${valor:,.0f}' if valor == valor.to_integral_value() else f'${valor:,.2f}'


def _fecha(f):
    return f'{f.day} de {MESES_ES[f.month - 1]}'


def _foto(campo, ancho_mm, alto_mm):
    """Imagen recortada al tamaño pedido (como object-fit: cover), o None si no se puede leer."""
    from PIL import Image, ImageOps
    try:
        img = ImageOps.exif_transpose(Image.open(campo.path)).convert('RGB')
    except Exception:
        return None
    img = ImageOps.fit(img, (int(ancho_mm * PX_POR_MM), int(alto_mm * PX_POR_MM)), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, 'JPEG', quality=82)
    buf.seek(0)
    return buf


def _imagen_sitio(*partes):
    """Ruta a una imagen del sitio público (logos), o None si no está."""
    ruta = Path(getattr(settings, 'STATIC_SITE_ROOT', ''), 'img', *partes)
    return str(ruta) if ruta.is_file() else None


class PDFTour(FPDF):
    def __init__(self, tour):
        super().__init__(format='Letter')
        self.tour = tour
        self.set_margins(MARGEN, 16, MARGEN)
        self.set_auto_page_break(True, ALTO_PIE + 10)
        self.set_title(tour.titulo)
        self.set_author('Enjoying México')
        self.add_font('Poppins', '', str(FUENTES / 'Poppins-Regular.ttf'))
        self.add_font('Poppins', 'B', str(FUENTES / 'Poppins-Bold.ttf'))
        self.add_font('PoppinsSemi', '', str(FUENTES / 'Poppins-SemiBold.ttf'))
        self.add_font('Kaushan', '', str(FUENTES / 'KaushanScript-Regular.ttf'))
        hoy = datetime.date.today()
        self.fechas = sorted({f.fecha for f in tour.fechas.all() if f.fecha >= hoy})

    # ── Piezas comunes ──────────────────────────────────────────────────────
    def footer(self):
        if self.page_no() == 1:  # la portada lleva su propio pie
            return
        self.set_fill_color(*VERDE)
        self.rect(0, ALTO - ALTO_PIE, ANCHO, ALTO_PIE, 'F')
        self.texto_espaciado(empresa.SITIO.upper(), ALTO - ALTO_PIE, ALTO_PIE, 9, BLANCO)

    def texto_espaciado(self, texto, y, alto, tam, color):
        self.set_font('PoppinsSemi', '', tam)
        self.set_text_color(*color)
        self.set_char_spacing(2.5)
        self.set_xy(0, y)
        self.cell(ANCHO, alto, texto, align='C')
        self.set_char_spacing(0)

    def pagina(self, titulo):
        """Página nueva con título y logo arriba a la derecha."""
        self.add_page()
        self.image(str(LOGO_PDF), x=ANCHO - MARGEN - 44, y=12, w=44)
        self.set_font('Poppins', 'B', 18)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, 15)
        self.cell(CONTENIDO - 50, 10, titulo.upper())
        self.set_y(38)

    def restante(self):
        return ALTO - ALTO_PIE - 10 - self.get_y()

    def asegurar(self, alto):
        if self.restante() < alto:
            self.add_page()

    def lineas(self, ancho, alto_linea, texto):
        return len(self.multi_cell(ancho, alto_linea, texto, dry_run=True, output=MethodReturnValue.LINES))

    def subtitulo(self, texto, color=ROSA, tam=13):
        self.asegurar(16)
        self.set_font('Poppins', 'B', tam)
        self.set_text_color(*color)
        self.set_x(MARGEN)
        self.cell(CONTENIDO, 9, texto.upper(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.5)

    def parrafo(self, texto, tam=10.5, color=GRIS, alinear='J', alto_linea=6):
        self.set_font('Poppins', '', tam)
        self.set_text_color(*color)
        self.set_x(MARGEN)
        self.multi_cell(CONTENIDO, alto_linea, texto, align=alinear, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def vineta(self, texto, color_punto=ROSA, color_texto=TINTA, tam=10.5, sangria=0):
        self.set_font('Poppins', '', tam)
        x = MARGEN + sangria
        self.asegurar(self.lineas(CONTENIDO - sangria - 6, 5.8, texto) * 5.8 + 1.5)
        y = self.get_y()
        self.set_fill_color(*color_punto)
        self.ellipse(x + .4, y + 2.1, 2.2, 2.2, 'F')
        self.set_text_color(*color_texto)
        self.set_xy(x + 6, y)
        self.multi_cell(CONTENIDO - sangria - 6, 5.8, texto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.2)

    # ── Páginas ─────────────────────────────────────────────────────────────
    def portada(self):
        tour = self.tour
        self.add_page()
        self.set_auto_page_break(False)
        foto = _foto(tour.imagen_principal, ANCHO, ALTO)
        if foto:
            self.image(foto, x=0, y=0, w=ANCHO, h=ALTO)
            with self.local_context(fill_opacity=0.38):
                self.set_fill_color(20, 14, 24)
                self.rect(0, 0, ANCHO, ALTO, 'F')
        else:
            self.set_fill_color(*ROSA)
            self.rect(0, 0, ANCHO, ALTO, 'F')

        logo = _imagen_sitio('logoborde.png')
        if logo:
            self.image(logo, x=(ANCHO - 88) / 2, y=22, w=88)

        # Título en letra de pincel con sombra; se achica y se parte si es largo
        tam = 58
        self.set_font('Kaushan', '', tam)
        while self.get_string_width(tour.titulo) > CONTENIDO * 1.9 and tam > 34:
            tam -= 2
            self.set_font('Kaushan', '', tam)
        alto_linea = tam * 0.45
        y = 66
        for dx, dy, color in ((0.9, 1.1, (30, 24, 34)), (0, 0, BLANCO)):
            self.set_text_color(*color)
            self.set_xy(MARGEN + dx, y + dy)
            self.multi_cell(CONTENIDO, alto_linea, tour.titulo, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        y = self.get_y() + 4
        self.set_fill_color(*BLANCO)
        self.rect((ANCHO - 120) / 2, y, 120, 1.4, 'F')
        y += 7

        subtitulo = tour.subtitulo_tarjeta or tour.titulo_descripcion
        if subtitulo:
            self.set_font('PoppinsSemi', '', 15)
            self.set_text_color(*BLANCO)
            self.set_char_spacing(1)
            self.set_xy(MARGEN, y)
            self.multi_cell(CONTENIDO, 8, subtitulo.upper(), align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_char_spacing(0)

        if self.fechas:
            texto = ' · '.join(_fecha(f) for f in self.fechas[:4]).upper()
            self.set_font('PoppinsSemi', '', 12)
            ancho = min(self.get_string_width(texto) + 20, CONTENIDO)
            self.set_fill_color(*ROSA)
            self.rect((ANCHO - ancho) / 2, ALTO - 46, ancho, 11, 'F')
            self.set_text_color(*BLANCO)
            self.set_xy((ANCHO - ancho) / 2, ALTO - 46)
            self.cell(ancho, 11, texto, align='C')

        self.texto_espaciado(empresa.SITIO.upper(), ALTO - 24, 10, 13, BLANCO)
        self.set_auto_page_break(True, ALTO_PIE + 10)

    def descripcion(self):
        tour = self.tour
        self.add_page()
        self.set_y(24)
        self.set_font('PoppinsSemi', '', 16)
        self.set_text_color(*ROSA)
        self.multi_cell(CONTENIDO, 8, (tour.titulo_descripcion or tour.titulo).upper(), align='C',
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(5)
        self.parrafo(tour.descripcion, tam=11, alto_linea=6.6)
        self.ln(8)

        datos = [(etiqueta, valor) for etiqueta, valor in (
            ('Duración', tour.duracion), ('Registro', tour.inicio_registro),
            ('Salida', tour.hora_salida), ('Regreso', tour.hora_regreso),
        ) if valor]
        columnas, separacion, alto = 2, 6, 22
        ancho = (CONTENIDO - separacion * (columnas - 1)) / columnas
        for i in range(0, len(datos), columnas):
            self.asegurar(alto + separacion)
            y = self.get_y()
            for j, (etiqueta, valor) in enumerate(datos[i:i + columnas]):
                self.tarjeta_dato(MARGEN + j * (ancho + separacion), y, ancho, alto, etiqueta, valor)
            self.set_y(y + alto + separacion)

        fechas = ', '.join(_fecha(f) for f in self.fechas) or 'Próximamente nuevas fechas'
        self.set_font('PoppinsSemi', '', 12)
        alto = 12 + self.lineas(CONTENIDO - 12, 6, fechas) * 6
        self.asegurar(alto)
        self.tarjeta_dato(MARGEN, self.get_y(), CONTENIDO, alto, 'Fechas de salida', fechas)
        self.set_y(self.get_y() + alto)

    def tarjeta_dato(self, x, y, ancho, alto, etiqueta, valor):
        self.set_fill_color(*CREMA)
        self.rect(x, y, ancho, alto, 'F', round_corners=True, corner_radius=3)
        self.set_font('PoppinsSemi', '', 8.5)
        self.set_text_color(*ROSA)
        self.set_char_spacing(.6)
        self.set_xy(x + 6, y + 3.5)
        self.cell(ancho - 12, 5, etiqueta.upper())
        self.set_char_spacing(0)
        self.set_font('PoppinsSemi', '', 12)
        self.set_text_color(*TINTA)
        self.set_xy(x + 6, y + 9.5)
        self.multi_cell(ancho - 12, 6, valor)

    def itinerario(self):
        tour = self.tour
        dias = list(tour.itinerario.all())
        fotos = list(tour.carrusel.all())[:6]
        if not dias and not fotos:
            return
        self.pagina('Itinerario')
        for dia in dias:
            self.asegurar(30)
            y = self.get_y()
            self.set_fill_color(*ROSA)
            self.rect(MARGEN, y, 38, 10, 'F')
            self.set_font('Kaushan', '', 16)
            self.set_text_color(*BLANCO)
            self.set_xy(MARGEN, y)
            self.cell(38, 10, f'Día {dia.dia}', align='C')
            if dia.titulo:
                self.set_font('PoppinsSemi', '', 12.5)
                self.set_text_color(*TINTA)
                self.set_xy(MARGEN + 44, y)
                self.cell(CONTENIDO - 44, 10, dia.titulo)
            self.set_y(y + 14)
            for actividad in dia.actividades.splitlines():
                if actividad.strip():
                    self.vineta(actividad.strip(), sangria=2)
            self.ln(4)

        if fotos:
            separacion = 5
            ancho = (CONTENIDO - separacion) / 2
            alto = ancho * 0.64
            self.ln(2)
            for i in range(0, len(fotos), 2):
                self.asegurar(alto + separacion)
                y = self.get_y()
                for j, img in enumerate(fotos[i:i + 2]):
                    foto = _foto(img.imagen, ancho, alto)
                    if foto:
                        self.image(foto, x=MARGEN + j * (ancho + separacion), y=y, w=ancho, h=alto)
                self.set_y(y + alto + separacion)

    def incluye(self):
        tour = self.tour
        incluye = [l.strip() for l in tour.incluye.splitlines() if l.strip()]
        no_incluye = [l.strip() for l in tour.no_incluye.splitlines() if l.strip()]
        self.pagina('Tu viaje incluye')
        for item in incluye:
            self.vineta(item, color_punto=VERDE)
        if no_incluye:
            self.ln(5)
            self.subtitulo('No incluye')
            for item in no_incluye:
                self.vineta(item, color_punto=GRIS, color_texto=GRIS)

        puntos = tour.puntos_salida
        horarios = [(e, v) for e, v in (('Registro', tour.inicio_registro), ('Salida', tour.hora_salida),
                                        ('Regreso', tour.hora_regreso)) if v]
        self.ln(6)
        self.asegurar(20 + 9 * max(len(puntos), len(horarios)))
        self.set_draw_color(*ROSA_CLARO)
        self.set_line_width(.6)
        self.line(MARGEN, self.get_y(), ANCHO - MARGEN, self.get_y())
        self.ln(7)
        y0 = self.get_y()

        # Columna izquierda: horarios
        ancho_izq = CONTENIDO * 0.36
        self.set_font('Poppins', 'B', 12)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN, y0)
        self.cell(ancho_izq, 8, 'HORARIOS')
        y = y0 + 10
        for etiqueta, valor in horarios:
            self.set_xy(MARGEN, y)
            self.set_font('PoppinsSemi', '', 10.5)
            self.set_text_color(*ROSA)
            self.cell(24, 7, f'{etiqueta}:')
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*TINTA)
            self.multi_cell(ancho_izq - 24, 7, valor, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            y = self.get_y() + 1
        y_izq = y

        # Columna derecha: puntos de reunión con su hora
        x = MARGEN + CONTENIDO * 0.42
        ancho_der = CONTENIDO * 0.58
        self.set_font('Poppins', 'B', 12)
        self.set_text_color(*TINTA)
        self.set_xy(x, y0)
        self.cell(ancho_der, 8, 'PUNTOS DE REUNIÓN')
        y = y0 + 10
        for n, punto in enumerate(puntos, start=1):
            ancho_hora = 0
            if punto['hora']:
                self.set_font('PoppinsSemi', '', 10.5)
                ancho_hora = self.get_string_width(punto['hora']) + 4
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*TINTA)
            self.set_xy(x, y)
            self.multi_cell(ancho_der - ancho_hora, 6, f"{n}. {punto['lugar']}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            y_fin = self.get_y()
            if punto['hora']:
                self.set_font('PoppinsSemi', '', 10.5)
                self.set_text_color(*ROSA)
                self.set_xy(x + ancho_der - ancho_hora, y)
                self.cell(ancho_hora, 6, punto['hora'], align='R')
            y = y_fin + 2
        self.set_y(max(y_izq, y))

    def precios(self):
        tour = self.tour
        self.pagina('Precio y formas de pago')

        # Recuadro de precios
        y = self.get_y()
        alto = 32
        self.set_fill_color(*ROSA)
        self.rect(MARGEN, y, CONTENIDO, alto, 'F', round_corners=True, corner_radius=5)
        self.set_text_color(*BLANCO)
        self.set_font('PoppinsSemi', '', 11)
        self.set_char_spacing(.8)
        self.set_xy(MARGEN, y + 4)
        self.cell(CONTENIDO, 6, 'PRECIO POR PERSONA', align='C')
        self.set_char_spacing(0)
        precios = [('Normal', tour.costo)]
        if tour.costo_frecuente:
            precios.append(('Viajero frecuente', tour.costo_frecuente))
        ancho = CONTENIDO / len(precios)
        for i, (etiqueta, monto) in enumerate(precios):
            x = MARGEN + i * ancho
            self.set_font('PoppinsSemi', '', 11)
            self.set_xy(x, y + 13)
            self.cell(ancho, 5, etiqueta, align='C')
            self.set_font('Poppins', 'B', 22)
            self.set_xy(x, y + 19)
            self.cell(ancho, 10, _dinero(monto), align='C')
        self.set_y(y + alto + 6)

        # Anticipo
        if tour.anticipo:
            texto = (f'Reserva tu lugar con {_dinero(tour.anticipo)} por persona '
                     'y liquida hasta una semana antes del viaje')
        else:
            texto = 'Aparta tu lugar con tu anticipo y liquida hasta una semana antes del viaje'
        self.set_font('Poppins', 'B', 11)
        alto = self.lineas(CONTENIDO - 16, 6, texto.upper()) * 6 + 8
        y = self.get_y()
        self.set_draw_color(*TINTA)
        self.set_line_width(.8)
        self.rect(MARGEN, y, CONTENIDO, alto)
        self.set_text_color(*TINTA)
        self.set_xy(MARGEN + 8, y + 4)
        self.multi_cell(CONTENIDO - 16, 6, texto.upper(), align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_y(y + alto + 6)

        # Cuentas
        self.subtitulo('Depósito o transferencia', color=TINTA, tam=12)
        self.set_font('Poppins', '', 9.5)
        self.set_text_color(*GRIS)
        self.cell(CONTENIDO, 5, f'Todas las cuentas a nombre de {empresa.TITULAR_CUENTAS}',
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(3)
        for cuenta in empresa.CUENTAS:
            alto = max(16, 6 + 6 * len(cuenta['datos']))
            self.asegurar(alto + 4)
            y = self.get_y()
            logo = _imagen_sitio('iconospagos', cuenta['logo'])
            if logo:
                try:
                    self.image(logo, x=MARGEN + 2, y=y + (alto - 14) / 2, h=14, keep_aspect_ratio=True, w=26)
                except Exception:
                    logo = None
            self.set_font('PoppinsSemi', '', 11)
            self.set_text_color(*TINTA)
            self.set_xy(MARGEN + 34, y + 1)
            self.cell(60, 6, cuenta['banco'])
            fila = y + 1
            for dato in cuenta['datos']:
                self.set_xy(MARGEN + 96, fila)
                self.set_font('Poppins', '', 9.5)
                self.set_text_color(*GRIS)
                self.cell(26, 6, dato['etiqueta'])
                self.set_font('PoppinsSemi', '', 11)
                self.set_text_color(*TINTA)
                self.cell(CONTENIDO - 122, 6, dato['valor'])
                fila += 6
            self.set_draw_color(*ROSA_CLARO)
            self.set_line_width(.4)
            self.line(MARGEN, y + alto + 1.5, ANCHO - MARGEN, y + alto + 1.5)
            self.set_y(y + alto + 4)

        # Meses
        self.ln(3)
        self.subtitulo('Paga a meses con tarjeta', color=TINTA, tam=12)
        self.asegurar(26)
        ancho = CONTENIDO / 2
        y = self.get_y()
        for i, n in enumerate((3, 6, 9, 12)):
            self.set_xy(MARGEN + (i % 2) * ancho, y + (i // 2) * 8)
            self.set_font('Poppins', '', 12)
            self.set_text_color(*NARANJA)
            self.cell(ancho, 8, f'{n} meses  -  {_dinero(round(tour.costo / n, 2))} cada mes')
        self.set_y(y + 18)
        self.parrafo(f'*Calculado sobre el precio normal de {_dinero(tour.costo)}. Aplica comisión bancaria '
                     f'según los meses. También aceptamos PayPal: {empresa.PAYPAL}', tam=8.5, alinear='L',
                     alto_linea=4.8)

    def pasos_y_contacto(self):
        self.pagina('Pasos para reservar')
        for n, (titulo, texto) in enumerate(PASOS, start=1):
            self.set_font('Poppins', '', 10.5)
            alto = 8 + self.lineas(CONTENIDO - 18, 5.8, texto) * 5.8
            self.asegurar(alto + 4)
            y = self.get_y()
            self.set_fill_color(*ROSA)
            self.ellipse(MARGEN, y, 11, 11, 'F')
            self.set_font('Poppins', 'B', 12)
            self.set_text_color(*BLANCO)
            self.set_xy(MARGEN, y)
            self.cell(11, 11, str(n), align='C')
            self.set_text_color(*VERDE)
            self.set_xy(MARGEN + 18, y)
            self.cell(CONTENIDO - 18, 7, titulo.upper())
            self.set_font('Poppins', '', 10.5)
            self.set_text_color(*GRIS)
            self.set_xy(MARGEN + 18, y + 7.5)
            self.multi_cell(CONTENIDO - 18, 5.8, texto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_y(max(self.get_y(), y + 11) + 4)

        url_terminos = f'https://{empresa.SITIO}/terminos.html'
        self.ln(2)
        self.set_font('Poppins', 'B', 10.5)
        self.set_text_color(*ROSA)
        self.cell(CONTENIDO, 6, 'Consulta los términos y condiciones en:', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.cell(CONTENIDO, 6, f'{empresa.SITIO}/terminos.html', link=url_terminos,
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        # Recuadro de contacto
        alto = 66
        self.ln(8)
        self.asegurar(alto)
        y = self.get_y()
        self.set_fill_color(*CREMA)
        self.rect(MARGEN, y, CONTENIDO, alto, 'F', round_corners=True, corner_radius=5)
        self.set_font('Kaushan', '', 24)
        self.set_text_color(*VERDE)
        self.set_xy(MARGEN + 10, y + 5)
        self.cell(CONTENIDO - 20, 12, 'Reserva ahora')
        datos = [
            ('WhatsApp', empresa.TELEFONO, f'https://wa.me/{empresa.WHATSAPP}'),
            ('Correo', empresa.CORREO, f'mailto:{empresa.CORREO}'),
            ('Facebook', f'/{empresa.FACEBOOK}', f'https://www.facebook.com/{empresa.FACEBOOK}'),
            ('Instagram', f'@{empresa.INSTAGRAM}', f'https://www.instagram.com/{empresa.INSTAGRAM}'),
            ('Oficina', empresa.OFICINA, ''),
            ('Horario', empresa.HORARIO, ''),
        ]
        ancho = (CONTENIDO - 20) / 2
        for i, (etiqueta, valor, enlace) in enumerate(datos):
            x = MARGEN + 10 + (i % 2) * ancho
            fila = y + 21 + (i // 2) * 14
            self.set_font('PoppinsSemi', '', 8.5)
            self.set_text_color(*ROSA)
            self.set_xy(x, fila)
            self.cell(ancho - 4, 4.5, etiqueta.upper())
            self.set_font('PoppinsSemi', '', 10)
            self.set_text_color(*TINTA)
            self.set_xy(x, fila + 4.8)
            self.multi_cell(ancho - 4, 4.6, valor, link=enlace)
        self.set_y(y + alto)

    def generar(self):
        self.portada()
        self.descripcion()
        self.itinerario()
        self.incluye()
        self.precios()
        self.pasos_y_contacto()
        return bytes(self.output())


def generar_pdf_tour(tour):
    return PDFTour(tour).generar()
