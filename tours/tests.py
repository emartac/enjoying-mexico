import datetime
import tempfile
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from . import empresa
from .models import (DiaItinerario, FechaSalida, ImagenCarrusel, PrecioHabitacion, Tour,
                     separar_punto_salida)

HOY = datetime.date.today()


def crear_tour(titulo, fechas, salidas='Metro Chabacano\nAuditorio Nacional', **extra):
    datos = dict(titulo=titulo, duracion='1 Día', lugar_salida=salidas, inicio_registro='06:30 AM',
                 hora_salida='07:00 AM', hora_regreso='10:00 PM', titulo_descripcion='Un gran día',
                 descripcion='Descripción del tour.', costo=Decimal('1299'), incluye='Transporte\nGuía',
                 no_incluye='Comidas', imagen_principal='tours/principal/x.jpg',
                 imagen_index='tours/index/x.jpg')
    datos.update(extra)
    tour = Tour.objects.create(**datos)
    for f in fechas:
        FechaSalida.objects.create(tour=tour, fecha=f)
    return tour


class SitioPublicoTests(TestCase):
    def setUp(self):
        self.en_10 = HOY + datetime.timedelta(days=10)
        self.en_45 = HOY + datetime.timedelta(days=45)
        self.peña = crear_tour('Peña de Bernal', [self.en_10, self.en_45], costo_frecuente=Decimal('1199'))
        self.tolantongo = crear_tour('Tolantongo', [self.en_45], salidas='Metro Chabacano')
        crear_tour('Ya pasó', [HOY - datetime.timedelta(days=3)])
        crear_tour('Oculto', [self.en_10], activo=False)

    def test_portada_lista_solo_tours_publicados_con_fechas_futuras(self):
        resp = self.client.get(reverse('tours:index'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([t.titulo for t in resp.context['tours']], ['Peña de Bernal', 'Tolantongo'])
        self.assertContains(resp, '$1,299.00')
        self.assertContains(resp, 'Frecuente $1,199.00')
        self.assertContains(resp, 'id="preguntas"')

    def test_filtros_de_mes_y_duracion(self):
        resp = self.client.get(reverse('tours:index'))
        mes_10 = f'{self.en_10.year}-{self.en_10.month:02d}'
        mes_45 = f'{self.en_45.year}-{self.en_45.month:02d}'
        claves_mes = [c for c, _ in resp.context['filtro_meses']]
        self.assertEqual(claves_mes, list(dict.fromkeys([mes_10, mes_45])))
        peña = resp.context['tours'][0]
        self.assertEqual(peña.chips_fechas, [self.en_10, self.en_45])
        # Todos son de un día: el filtro de duración no aparece, y el de salida ya no existe
        self.assertEqual(resp.context['filtro_duraciones'], [])
        self.assertNotContains(resp, 'data-filtro="salida"')
        self.assertNotContains(resp, 'aria-label="Filtrar por duración"')

        crear_tour('Chiapas', [self.en_45], duracion='4 días / 3 noches')
        crear_tour('Guanajuato', [self.en_45], duracion='Fin de semana, 2 noches')
        resp = self.client.get(reverse('tours:index'))
        self.assertEqual([c for c, _ in resp.context['filtro_duraciones']], ['un-dia', 'fin-de-semana', 'varios-dias'])
        self.assertContains(resp, 'aria-label="Filtrar por duración"')
        self.assertContains(resp, 'data-duracion="varios-dias"')

    def test_duracion_desde_el_texto(self):
        from .models import clave_duracion, dias_de_duracion
        casos = {'1 Día': 1, '1 dia': 1, '2 Días / 1 Noche': 2, '4 días/3 noches': 4, '3 noches': 4,
                 'Fin de semana': None, '': None}
        for texto, dias in casos.items():
            self.assertEqual(dias_de_duracion(texto), dias, texto)
        self.assertEqual(clave_duracion('1 Día'), 'un-dia')
        self.assertEqual(clave_duracion('3 días'), 'fin-de-semana')
        self.assertEqual(clave_duracion('5 días'), 'varios-dias')
        self.assertEqual(clave_duracion('Todo el día'), '')

    def test_portada_sin_tours(self):
        Tour.objects.all().delete()
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, 'Muy pronto publicaremos nuevos tours')

    def test_detalle(self):
        DiaItinerario.objects.create(tour=self.peña, dia=1, titulo='Bernal', actividades='Subida a la peña\nComida')
        resp = self.client.get(reverse('tours:detalle', args=[self.peña.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['proximas'], [self.en_10, self.en_45])
        self.assertContains(resp, 'Subida a la peña')
        self.assertContains(resp, 'Viajero frecuente')
        self.assertContains(resp, 'wa.me/525544652641')

    def test_detalle_de_tour_oculto_no_existe(self):
        oculto = Tour.objects.get(titulo='Oculto')
        resp = self.client.get(reverse('tours:detalle', args=[oculto.slug]))
        self.assertEqual(resp.status_code, 404)


class PaginasInformativasTests(TestCase):
    def test_conservan_su_direccion_y_usan_el_diseno_nuevo(self):
        for url, texto in [('/nosotros.html', 'Somos Enjoying México'),
                           ('/reserva.html', '012180004708204902'),
                           ('/terminos.html', 'Durante el viaje')]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            self.assertContains(resp, texto)
            self.assertContains(resp, 'em-whatsapp-flotante')  # plantilla nueva

    def test_miniatura_al_compartir(self):
        # La etiqueta lleva la dirección completa (WhatsApp no acepta rutas relativas)
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, '<meta property="og:image" content="https://testserver/compartir/portada.jpg">')
        self.assertContains(resp, '<meta property="og:url" content="https://testserver/">')
        resp = self.client.get('/nosotros.html')
        self.assertContains(resp, 'content="https://testserver/compartir/nosotros.jpg"')

        # Y la imagen sale en 1200×630, en JPEG y ligera
        for url in ['/compartir/portada.jpg', '/compartir/nosotros.jpg', '/compartir/reserva.jpg',
                    '/compartir/terminos.jpg']:
            resp = self.client.get(url)
            self.assertEqual(resp['Content-Type'], 'image/jpeg', url)
            self.assertLess(len(resp.content), 300 * 1024, url)
            self.assertEqual(Image.open(BytesIO(resp.content)).size, (1200, 630), url)
        self.assertEqual(self.client.get('/compartir/otra.jpg').status_code, 404)

    def test_miniatura_del_tour(self):
        tour = crear_tour('Peña de Bernal', [HOY + datetime.timedelta(days=5)])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, f'content="https://testserver/compartir/tour/{tour.slug}.jpg"')
        # Su imagen no existe en las pruebas: se usa la del inicio en lugar de fallar
        resp = self.client.get(f'/compartir/tour/{tour.slug}.jpg')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Image.open(BytesIO(resp.content)).size, (1200, 630))
        self.assertEqual(self.client.get('/compartir/tour/no-existe.jpg').status_code, 404)

    def test_terminos_completos(self):
        resp = self.client.get(reverse('tours:terminos'))
        # Las 4 secciones con todos sus puntos, copiados de la página anterior
        html = resp.content.decode()
        terminos = html[html.index('id="terminos"'):html.index('<footer')]
        self.assertEqual(terminos.count('<li>'), 56)
        self.assertContains(resp, 'info@enjoyingmexico.org')


class PuntosDeSalidaTests(TestCase):
    def test_separa_lugar_y_hora(self):
        casos = {
            'Estadio Azteca - 07:00 AM': ('Estadio Azteca', '07:00 AM'),
            '6:30 am Glorieta del Ángel': ('Glorieta del Ángel', '6:30 AM'),
            'Metro Tepalcates | 7.45 p.m.': ('Metro Tepalcates', '7:45 PM'),
            'Auditorio Nacional a las 19:00 hrs': ('Auditorio Nacional', '19:00 h'),
            'Metro Chabacano': ('Metro Chabacano', ''),
            'Av. Insurgentes Sur 1234': ('Av. Insurgentes Sur 1234', ''),
            '7:00 Ameca': ('Ameca', '7:00'),
        }
        for linea, esperado in casos.items():
            self.assertEqual(separar_punto_salida(linea), esperado, linea)

    def test_detalle_muestra_hora_de_cada_punto(self):
        tour = crear_tour('Valquirico', [HOY + datetime.timedelta(days=5)],
                          salidas='Estadio Azteca - 06:30 AM\nMetro Tepalcates 07:15 AM\nSin hora')
        self.assertEqual(tour.puntos_salida, [
            {'lugar': 'Estadio Azteca', 'hora': '06:30 AM'},
            {'lugar': 'Metro Tepalcates', 'hora': '07:15 AM'},
            {'lugar': 'Sin hora', 'hora': ''},
        ])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, '07:15 AM')
        # Datos del viaje: sin registro; "Salida" lleva solo la fecha y la hora va en cada punto
        from django.template.defaultfilters import capfirst, date as formato_fecha
        self.assertNotContains(resp, 'Registro')
        self.assertNotContains(resp, '07:00 AM')  # la hora general ya no se muestra
        salida = capfirst(formato_fecha(HOY + datetime.timedelta(days=5), r'l j \d\e F \d\e Y'))
        self.assertContains(resp, salida)
        # El filtro de la portada usa solo el lugar, sin la hora
        resp = self.client.get(reverse('tours:index'))
        self.assertEqual(resp.context['tours'][0].salidas, ['Estadio Azteca', 'Metro Tepalcates', 'Sin hora'])

    def test_regreso_con_fecha_en_texto_y_hora_aproximada(self):
        from django.template.defaultfilters import capfirst, date as formato_fecha
        from .models import regreso_del_tour
        d1, d2 = HOY + datetime.timedelta(days=5), HOY + datetime.timedelta(days=19)

        # Un día: regresa el mismo día; en la página va con la fecha en texto y "aprox."
        tour = crear_tour('Bernal', [d1], hora_regreso='10:00 PM')
        self.assertEqual(regreso_del_tour(tour, [d1]), {'fechas': [d1], 'hora': '10:00 PM', 'texto': '10:00 PM'})
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, capfirst(formato_fecha(d1, r'l j \d\e F \d\e Y')))
        self.assertContains(resp, '· aprox. 10:00 PM')

        # Varios días: la fecha sale de cada salida más la duración
        chiapas = crear_tour('Chiapas', [d1, d2], duracion='4 días/3 noches', hora_regreso='22:30')
        regreso = regreso_del_tour(chiapas, [d1, d2])
        self.assertEqual(regreso['fechas'], [d1 + datetime.timedelta(days=3), d2 + datetime.timedelta(days=3)])
        self.assertEqual(regreso['hora'], '22:30')
        # Con una sola salida, si se escribió la fecha se respeta
        chiapas.hora_regreso = '02:00 02/03/2027'
        self.assertEqual(regreso_del_tour(chiapas, [d1])['fechas'], [datetime.date(2027, 3, 2)])
        self.assertEqual(regreso_del_tour(chiapas, [d1])['hora'], '02:00')
        # Si no se entiende, se muestra tal cual
        chiapas.hora_regreso, chiapas.duracion = 'Domingo en la noche', 'Fin de semana'
        self.assertEqual(regreso_del_tour(chiapas, [d1]), {'fechas': [], 'hora': '', 'texto': 'Domingo en la noche'})
        self.assertEqual(self.client.get(reverse('tours:pdf', args=[chiapas.slug])).status_code, 200)

    def test_textos_capturados_en_minusculas_empiezan_con_mayuscula(self):
        tour = crear_tour('Bernal', [HOY + datetime.timedelta(days=5)],
                          salidas='metro chabacano - 07:00 AM', incluye='transporte redondo\nguía',
                          no_incluye='comidas', titulo_descripcion='un gran día')
        DiaItinerario.objects.create(tour=tour, dia=1, titulo='peña de bernal', actividades='subida a la peña')
        self.assertEqual(tour.puntos_salida[0]['lugar'], 'Metro chabacano')
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertEqual(resp.context['incluye_items'], ['Transporte redondo', 'Guía'])
        for texto in ('Comidas', 'Un gran día', 'Peña de bernal', 'Subida a la peña', 'Metro chabacano'):
            self.assertContains(resp, texto)
        self.assertEqual(self.client.get(reverse('tours:pdf', args=[tour.slug])).status_code, 200)


class PDFYCarruselTests(TestCase):
    def setUp(self):
        self.tour = crear_tour('Valquirico Navideño', [HOY + datetime.timedelta(days=5)],
                               salidas='Estadio Azteca - 06:30 AM\nMetro Tepalcates - 07:15 AM',
                               costo_frecuente=Decimal('1249'), anticipo=Decimal('700'),
                               subtitulo_tarjeta='Lavanda, Chipilo y Valquirico')
        DiaItinerario.objects.create(tour=self.tour, dia=1, titulo='Lavanda y Chipilo',
                                     actividades='Rancho lavanda\nDegustación de quesos')
        ImagenCarrusel.objects.create(tour=self.tour, imagen='tours/carrusel/a.jpg', orden=1)
        ImagenCarrusel.objects.create(tour=self.tour, imagen='tours/carrusel/b.jpg', orden=2)

    def test_genera_el_pdf(self):
        # Las imágenes de prueba no existen: el PDF se arma igual, sin fotos
        resp = self.client.get(reverse('tours:pdf', args=[self.tour.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content.startswith(b'%PDF'))
        self.assertGreater(len(resp.content), 5000)

    def test_pdf_de_tour_oculto_no_existe(self):
        self.tour.activo = False
        self.tour.save()
        self.assertEqual(self.client.get(reverse('tours:pdf', args=[self.tour.slug])).status_code, 404)

    def test_carrusel_y_boton_pdf_en_el_detalle(self):
        ImagenCarrusel.objects.filter(imagen='tours/carrusel/a.jpg').update(texto='Villa Iluminada de Atlixco')
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertEqual(resp.context['fotos'], [
            {'url': '/media/tours/carrusel/a.jpg', 'texto': 'Villa Iluminada de Atlixco'},
            {'url': '/media/tours/carrusel/b.jpg', 'texto': ''},
        ])
        # La portada es solo la imagen principal; el carrusel va en "Experiencias"
        self.assertContains(resp, 'class="em-hero-foto" src="/media/tours/principal/x.jpg"')
        self.assertContains(resp, 'id="carruselExperiencias"')
        self.assertContains(resp, '<div class="em-experiencias-texto">Villa Iluminada de Atlixco</div>', html=False)
        self.assertContains(resp, reverse('tours:pdf', args=[self.tour.slug]))
        self.assertContains(resp, 'Aparta con <strong>$700.00</strong>')

    def test_pdf_con_varios_dias_fotos_y_textos_largos(self):
        # Ejercita todas las páginas: itinerario de varias hojas, actividades sin foto,
        # collage de viajero frecuente y listas largas que pasan a otra hoja
        DiaItinerario.objects.create(tour=self.tour, dia=2, titulo='Valquirico',
                                     actividades='\n'.join(f'Actividad {n}' for n in range(1, 8)))
        for n in range(3, 7):
            ImagenCarrusel.objects.create(tour=self.tour, imagen=f'tours/carrusel/{n}.jpg', orden=n)
        self.tour.descripcion = 'Un día increíble con paisajes hermosos. ' * 80
        self.tour.incluye = '\n'.join(f'Incluye {n}' for n in range(1, 25))
        self.tour.lugar_salida = '\n'.join(f'Punto {n} - 0{n}:00 AM' for n in range(1, 7))
        self.tour.save()
        resp = self.client.get(reverse('tours:pdf', args=[self.tour.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'%PDF'))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class EditorDeTourBase(TestCase):
    """Usuario del panel, un tour y los datos que manda el formulario de edición."""
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.tour = crear_tour('Bernal', [HOY + datetime.timedelta(days=5)])
        self.vieja = ImagenCarrusel.objects.create(tour=self.tour, imagen='tours/carrusel/vieja.jpg', orden=1)

    def _foto(self, nombre):
        datos = BytesIO()
        Image.new('RGB', (8, 6), 'red').save(datos, 'PNG')
        return SimpleUploadedFile(nombre, datos.getvalue(), content_type='image/png')

    def _datos(self, **extra):
        t = self.tour
        fecha = t.fechas.first()
        datos = {
            'titulo': t.titulo, 'duracion': t.duracion, 'inicio_registro': t.inicio_registro,
            'hora_regreso': t.hora_regreso,
            'lugar_salida': 'Metro Chabacano - 07:00\nAuditorio Nacional - 07:30',  # lo arman las filas del editor
            'titulo_descripcion': t.titulo_descripcion, 'descripcion': t.descripcion, 'costo': '1299',
            'incluye': t.incluye, 'no_incluye': t.no_incluye, 'texto_automatico': 'on',
            'color_fecha': '#c94488', 'sombreado': 'normal', 'activo': 'on',
            'fechas-TOTAL_FORMS': '1', 'fechas-INITIAL_FORMS': '1',
            'fechas-MIN_NUM_FORMS': '0', 'fechas-MAX_NUM_FORMS': '1000',
            'fechas-0-id': fecha.pk, 'fechas-0-tour': t.pk, 'fechas-0-fecha': fecha.fecha.isoformat(),
            'dias-TOTAL_FORMS': '0', 'dias-INITIAL_FORMS': '0',
            'dias-MIN_NUM_FORMS': '0', 'dias-MAX_NUM_FORMS': '1000',
            'habitaciones-TOTAL_FORMS': '0', 'habitaciones-INITIAL_FORMS': '0',
            'habitaciones-MIN_NUM_FORMS': '0', 'habitaciones-MAX_NUM_FORMS': '1000',
        }
        datos.update(extra)
        return datos


class CarruselEnElEditorTests(EditorDeTourBase):
    def test_el_editor_muestra_el_carrusel_y_ya_no_pide_pdf(self):
        resp = self.client.get(reverse('tours:editar', args=[self.tour.slug]))
        self.assertContains(resp, 'Fotos del carrusel')
        self.assertContains(resp, 'name="carrusel_nuevas"')
        self.assertContains(resp, f'value="{self.vieja.pk}"')
        self.assertNotContains(resp, 'pdf_info')

    def test_agrega_y_quita_fotos_al_guardar(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]), self._datos(
            carrusel_quitar=[str(self.vieja.pk)], carrusel_nuevas=[self._foto('a.png'), self._foto('b.png')]))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        fotos = list(self.tour.carrusel.all())
        self.assertEqual(len(fotos), 2)
        self.assertNotIn(self.vieja, fotos)
        self.assertLess(fotos[0].orden, fotos[1].orden)

    def test_guarda_los_textos_de_las_fotos(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]), self._datos(**{
            f'carrusel_texto_{self.vieja.pk}': '  Villa   Iluminada  ',
            'carrusel_nuevas': [self._foto('a.png'), self._foto('b.png')],
            'carrusel_nuevas_texto': ['Zócalo de Atlixco', ''],
        }))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.assertEqual([f.texto for f in self.tour.carrusel.all()], ['Villa Iluminada', 'Zócalo de Atlixco', ''])

    def test_archivo_que_no_es_imagen_no_guarda_nada(self):
        falso = SimpleUploadedFile('nota.png', b'no soy una imagen', content_type='image/png')
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(titulo='Otro', carrusel_nuevas=[falso]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'no es una imagen')
        self.tour.refresh_from_db()
        self.assertEqual(self.tour.titulo, 'Bernal')
        self.assertEqual(self.tour.carrusel.count(), 1)

    def test_la_direccion_anterior_lleva_al_editor(self):
        resp = self.client.get(reverse('tours:carrusel', args=[self.tour.slug]))
        self.assertRedirects(resp, reverse('tours:editar', args=[self.tour.slug]) + '#carrusel',
                             fetch_redirect_response=False)


class ItinerarioDesplegableTests(EditorDeTourBase):

    def test_el_editor_guarda_datos_y_dias(self):
        dia = DiaItinerario.objects.create(tour=self.tour, dia=1, titulo='Salida', actividades='Salida de la CDMX')
        datos = self._datos(
            tipo_transporte='Camioneta de 20 pasajeros', hotel='Misión San Manuel',
            hotel_url='https://ejemplo.com/hotel', tiempo_traslado='7 horas desde la CDMX',
            **{'dias-TOTAL_FORMS': '2', 'dias-INITIAL_FORMS': '1',
               'dias-0-id': dia.pk, 'dias-0-tour': self.tour.pk, 'dias-0-dia': '1',
               'dias-0-titulo': 'Salida', 'dias-0-actividades': 'Salida de la CDMX - Angahuan',
               'dias-1-dia': '2', 'dias-1-titulo': '', 'dias-1-actividades': 'Pátzcuaro\nJanitzio'})
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]), datos)
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.tour.refresh_from_db()
        self.assertEqual(self.tour.hotel, 'Misión San Manuel')
        self.assertEqual([(d.dia, d.actividades) for d in self.tour.itinerario.all()],
                         [(1, 'Salida de la CDMX - Angahuan'), (2, 'Pátzcuaro\nJanitzio')])

    def test_el_editor_borra_un_dia(self):
        dia = DiaItinerario.objects.create(tour=self.tour, dia=1, actividades='Algo')
        datos = self._datos(**{'dias-TOTAL_FORMS': '1', 'dias-INITIAL_FORMS': '1',
                               'dias-0-id': dia.pk, 'dias-0-tour': self.tour.pk, 'dias-0-dia': '1',
                               'dias-0-actividades': 'Algo', 'dias-0-DELETE': 'on'})
        self.client.post(reverse('tours:editar', args=[self.tour.slug]), datos)
        self.assertFalse(self.tour.itinerario.exists())

    def test_la_pagina_muestra_el_desplegable_con_dia_de_la_semana(self):
        viernes = HOY + datetime.timedelta(days=(4 - HOY.weekday()) % 7 or 7)
        self.tour.fechas.all().delete()
        FechaSalida.objects.create(tour=self.tour, fecha=viernes)
        Tour.objects.filter(pk=self.tour.pk).update(hotel='Misión San Manuel', hotel_url='https://ejemplo.com/hotel',
                                                    tipo_transporte='Camioneta de 20 pasajeros')
        DiaItinerario.objects.create(tour=self.tour, dia=1, actividades='salida de la CDMX')
        DiaItinerario.objects.create(tour=self.tour, dia=2, actividades='Pátzcuaro')
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertContains(resp, 'id="itinerario-detalle"')
        # Todos los días a la vista, cada uno en su tarjeta
        self.assertContains(resp, 'class="em-dia"', count=2)
        self.assertContains(resp, 'Pátzcuaro')
        self.assertContains(resp, '2 días de viaje')
        self.assertNotContains(resp, 'data-bs-target="#itinerario')
        self.assertContains(resp, 'Camioneta de 20 pasajeros')
        self.assertContains(resp, 'href="https://ejemplo.com/hotel"')
        self.assertContains(resp, '(Viernes)')
        self.assertContains(resp, '(Sábado)')
        self.assertContains(resp, 'Salida de la CDMX')

    def test_tour_de_un_dia(self):
        DiaItinerario.objects.create(tour=self.tour, dia=1, actividades='Subida a la peña')
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertContains(resp, 'Subida a la peña')
        self.assertContains(resp, 'Lo que haremos durante el día')
        self.assertContains(resp, '<span class="em-dia-num">Día 1</span>')

    def test_sin_dia_de_la_semana_si_las_salidas_caen_en_dias_distintos(self):
        FechaSalida.objects.create(tour=self.tour, fecha=HOY + datetime.timedelta(days=6))
        DiaItinerario.objects.create(tour=self.tour, dia=1, actividades='Algo')
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertEqual(resp.context['dias_itinerario'][0]['semana'], '')

    def test_las_direcciones_anteriores_del_itinerario_llevan_al_editor(self):
        resp = self.client.get(reverse('tours:itinerario', args=[self.tour.slug]))
        self.assertRedirects(resp, reverse('tours:editar', args=[self.tour.slug]) + '#itinerario',
                             fetch_redirect_response=False)


class PuntosDeSalidaEnElEditorTests(EditorDeTourBase):
    """Cada punto de salida se captura en su fila, con su propia hora."""

    def test_el_editor_arma_las_filas_con_lugar_y_hora(self):
        self.tour.lugar_salida = 'Estadio Azteca - 06:30 AM\nMetro Tepalcates 7:15 pm\nÁngel 19:00 hrs'
        self.tour.save()
        resp = self.client.get(reverse('tours:editar', args=[self.tour.slug]))
        self.assertContains(resp, 'id="lista-puntos"')
        self.assertContains(resp, 'id="plantilla-punto"')
        self.assertNotContains(resp, 'name="hora_salida"')  # la hora va en cada punto
        self.assertEqual(resp.context['form'].puntos_iniciales, [
            {'lugar': 'Estadio Azteca', 'hora': '06:30'},
            {'lugar': 'Metro Tepalcates', 'hora': '19:15'},
            {'lugar': 'Ángel', 'hora': '19:00'},
        ])

    def test_guarda_cada_punto_con_su_hora(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(lugar_salida='Estadio Azteca - 06:30\n\nMetro Tepalcates - 07:15\n'))
        self.assertEqual(resp.status_code, 302)
        self.tour.refresh_from_db()
        self.assertEqual(self.tour.lugar_salida, 'Estadio Azteca - 06:30\nMetro Tepalcates - 07:15')
        self.assertEqual(self.tour.puntos_salida, [{'lugar': 'Estadio Azteca', 'hora': '06:30'},
                                                   {'lugar': 'Metro Tepalcates', 'hora': '07:15'}])

    def test_cada_punto_necesita_lugar_y_hora(self):
        url = reverse('tours:editar', args=[self.tour.slug])
        for valor, error in [('', 'Agrega al menos un punto de salida con su hora.'),
                             ('Estadio Azteca - 06:30\nMetro Tepalcates -', 'Falta la hora de salida de: Metro Tepalcates.'),
                             ('- 07:00', 'Escribe el lugar de cada punto de salida.')]:
            resp = self.client.post(url, self._datos(lugar_salida=valor))
            self.assertEqual(resp.status_code, 200, valor)
            self.assertContains(resp, error)


class PreciosPorHabitacionTests(EditorDeTourBase):
    def test_el_editor_guarda_y_borra_habitaciones(self):
        vieja = PrecioHabitacion.objects.create(tour=self.tour, nombre='Sencilla', personas=1, costo=Decimal('4000'))
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]), self._datos(**{
            'habitaciones-TOTAL_FORMS': '4', 'habitaciones-INITIAL_FORMS': '1',
            'habitaciones-0-id': vieja.pk, 'habitaciones-0-tour': self.tour.pk, 'habitaciones-0-nombre': 'Sencilla',
            'habitaciones-0-personas': '1', 'habitaciones-0-camas': '1', 'habitaciones-0-costo': '4000',
            'habitaciones-0-DELETE': 'on',
            'habitaciones-1-nombre': 'Doble', 'habitaciones-1-personas': '2', 'habitaciones-1-camas': '1',
            'habitaciones-1-costo': '3249', 'habitaciones-1-costo_frecuente': '3149',
            'habitaciones-2-nombre': 'Cuádruple', 'habitaciones-2-personas': '4', 'habitaciones-2-camas': '2',
            'habitaciones-2-costo': '3099', 'habitaciones-2-costo_frecuente': '',
            # Fila agregada y quitada en el editor: va marcada para borrar y sin costo
            'habitaciones-3-nombre': 'Triple', 'habitaciones-3-personas': '3', 'habitaciones-3-camas': '2',
            'habitaciones-3-costo': '', 'habitaciones-3-DELETE': 'on',
        }))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.assertEqual([(h.nombre, h.costo, h.costo_frecuente) for h in self.tour.precios_habitacion.all()],
                         [('Doble', Decimal('3249'), Decimal('3149')), ('Cuádruple', Decimal('3099'), None)])

    def test_sin_habitaciones_el_tour_se_guarda_igual(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]), self._datos(titulo='Bernal de un día'))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.assertFalse(self.tour.precios_habitacion.exists())

    def test_la_pagina_y_el_pdf_muestran_las_habitaciones(self):
        PrecioHabitacion.objects.create(tour=self.tour, nombre='Triple', personas=3, camas=2,
                                        costo=Decimal('3249'), costo_frecuente=Decimal('3149'))
        PrecioHabitacion.objects.create(tour=self.tour, nombre='Doble', personas=2, camas=1, costo=Decimal('3349'))
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertEqual([h.nombre for h in resp.context['habitaciones']], ['Doble', 'Triple'])
        self.assertContains(resp, 'Habitación Triple')
        self.assertContains(resp, '2 camas')
        self.assertContains(resp, '$3,149.00')
        self.assertContains(resp, 'bi-person-fill', count=5)
        # Muchas habitaciones: el PDF pasa las cuentas y los meses a otra hoja sin romperse
        for n in range(4, 10):
            PrecioHabitacion.objects.create(tour=self.tour, nombre=f'Para {n}', personas=n, costo=Decimal('2999'))
        resp = self.client.get(reverse('tours:pdf', args=[self.tour.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'%PDF'))

    def test_un_tour_sin_habitaciones_no_muestra_la_seccion(self):
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertNotContains(resp, 'según habitación')


class EncuadrePortadaTests(EditorDeTourBase):
    def test_guarda_el_encuadre_y_la_portada_lo_usa(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(portada_pos_x='25', portada_pos_y='45'))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.tour.refresh_from_db()
        self.assertEqual((self.tour.portada_pos_x, self.tour.portada_pos_y), (25, 45))
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertContains(resp, 'object-position: 25% 45%')

    def test_sin_encuadre_queda_centrada(self):
        self.tour.portada_pos_x, self.tour.portada_pos_y = 10, 90
        self.tour.save()
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(portada_pos_x='', portada_pos_y=''))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.tour.refresh_from_db()
        self.assertEqual((self.tour.portada_pos_x, self.tour.portada_pos_y), (50, 50))

    def test_rechaza_valores_fuera_de_rango(self):
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(portada_pos_x='150', portada_pos_y='50'))
        self.assertEqual(resp.status_code, 200)


class FolletoPDFTests(EditorDeTourBase):
    """El PDF completo con fotos de verdad, habitaciones, itinerario y códigos QR."""

    def _imagen(self, color):
        from django.core.files.base import ContentFile
        datos = BytesIO()
        Image.new('RGB', (320, 220), color).save(datos, 'JPEG')
        return ContentFile(datos.getvalue())

    def test_folleto_completo(self):
        t = self.tour
        t.imagen_principal.save('portada.jpg', self._imagen('teal'), save=False)
        t.tipo_transporte, t.hotel, t.tiempo_traslado = 'Camioneta de 20 pasajeros', 'Misión San Manuel', '7 horas'
        t.anticipo = Decimal('700')
        t.costo_frecuente = Decimal('1199')
        t.no_incluye = 'Comidas\nPropinas'
        t.save()
        ImagenCarrusel.objects.filter(tour=t).delete()
        for n, color in enumerate(['red', 'green', 'blue', 'orange', 'purple']):
            foto = ImagenCarrusel(tour=t, orden=n, texto=f'Lugar {n}' if n % 2 == 0 else '')
            foto.imagen.save(f'f{n}.jpg', self._imagen(color), save=True)
        for d in (1, 2):
            DiaItinerario.objects.create(tour=t, dia=d, titulo=f'Día de prueba {d}', actividades='Visita\nComida\nPaseo')
        PrecioHabitacion.objects.create(tour=t, nombre='Doble', personas=2, camas=1, costo=Decimal('3249'),
                                        costo_frecuente=Decimal('3149'))
        PrecioHabitacion.objects.create(tour=t, nombre='Triple', personas=3, camas=2, costo=Decimal('3199'))
        resp = self.client.get(reverse('tours:pdf', args=[t.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'%PDF'))

    def test_qr_y_dias_del_itinerario(self):
        from .pdf import PDFTour, _qr
        self.assertIsNotNone(_qr('https://wa.me/525544652641'))
        DiaItinerario.objects.create(tour=self.tour, dia=1, actividades='salida')
        pdf = PDFTour(self.tour, 'https://ejemplo.com/tour/bernal/')
        self.assertEqual(pdf.dias[0]['actividades'], ['Salida'])
        self.assertTrue(pdf.generar().startswith(b'%PDF'))


class DuplicarTourTests(TestCase):
    def test_crea_y_borra_copias_de_prueba(self):
        from io import StringIO
        from django.core.management import call_command
        original = crear_tour('Bernal', [HOY + datetime.timedelta(days=5)])
        ImagenCarrusel.objects.create(tour=original, imagen='tours/carrusel/a.jpg', texto='Peña', orden=1)
        DiaItinerario.objects.create(tour=original, dia=1, actividades='Subida')
        PrecioHabitacion.objects.create(tour=original, nombre='Doble', personas=2, costo=Decimal('3000'))
        call_command('duplicar_tour', original.slug, copias=2, stdout=StringIO())
        call_command('duplicar_tour', original.slug, copias=1, stdout=StringIO())
        copias = Tour.objects.filter(titulo__startswith='Bernal (prueba').order_by('titulo')
        self.assertEqual([c.titulo for c in copias], ['Bernal (prueba 1)', 'Bernal (prueba 2)', 'Bernal (prueba 3)'])
        primera = copias[0]
        self.assertNotEqual(primera.slug, original.slug)
        self.assertEqual(primera.fechas.get().fecha, HOY + datetime.timedelta(days=5 + 14))
        self.assertEqual(primera.carrusel.get().texto, 'Peña')
        self.assertEqual(primera.itinerario.count(), 1)
        self.assertEqual(primera.precios_habitacion.count(), 1)
        self.assertEqual(len(self.client.get(reverse('tours:index')).context['tours']), 4)

        call_command('duplicar_tour', borrar=True, stdout=StringIO())
        self.assertEqual(list(Tour.objects.values_list('titulo', flat=True)), ['Bernal'])
        self.assertEqual(original.carrusel.count(), 1)


class PagoAMesesTests(TestCase):
    def test_suma_comision_y_redondea_al_peso(self):
        # $1,299: 3 meses +11% = 480.63 → 481; 6 +15.5% = 250.06 → 250;
        # 9 +19.5% = 172.48 → 172; 12 +22% = 132.07 → 132
        pagos = empresa.pagos_a_meses(Decimal('1299'))
        self.assertEqual([(p['n'], p['cuota'], p['total']) for p in pagos],
                         [(3, 481, 1443), (6, 250, 1500), (9, 172, 1548), (12, 132, 1584)])

    def test_medio_peso_redondea_hacia_arriba(self):
        # 1350 × 1.11 / 3 = 499.50 → 500
        self.assertEqual(empresa.pagos_a_meses(Decimal('1350'))[0]['cuota'], 500)

    def test_detalle_y_formas_de_pago(self):
        tour = crear_tour('Peña de Bernal', [HOY + datetime.timedelta(days=5)])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, '$481 al mes')
        self.assertContains(resp, 'Total $1,584')
        self.assertContains(resp, 'Ya incluye la comisión bancaria')
        resp = self.client.get(reverse('tours:reserva'))
        self.assertContains(resp, 'Elige pagar en <strong>3, 6, 9 o 12 meses</strong>')
        self.assertNotContains(resp, '+15.5')  # en Reserva ya no se muestran los porcentajes


class ResenasGoogleTests(TestCase):
    RESPUESTA = {
        'rating': 4.9, 'userRatingCount': 213,
        'reviews': [
            {'rating': 5, 'text': {'text': '¡Excelente viaje a Valquirico!'}, 'relativePublishTimeDescription': 'hace 2 semanas',
             'authorAttribution': {'displayName': 'Ana P.', 'uri': 'https://maps.google.com/ana', 'photoUri': 'https://lh3/ana.jpg'}},
            {'rating': 4, 'text': {'text': 'Muy bien, pero el camión llegó tarde.'},
             'authorAttribution': {'displayName': 'Beto'}},
            {'rating': 5, 'authorAttribution': {'displayName': 'Sin texto'}},
        ],
    }

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        crear_tour('Bernal', [HOY + datetime.timedelta(days=5)])

    def _respuesta_google(self, datos):
        import io
        import json
        from unittest import mock
        respuesta = mock.MagicMock()
        respuesta.__enter__.return_value = io.BytesIO(json.dumps(datos).encode())
        return mock.patch('tours.resenas.urllib.request.urlopen', return_value=respuesta)

    def test_sin_clave_no_hay_seccion_ni_consulta(self):
        from unittest import mock
        with self.settings(GOOGLE_PLACES_API_KEY='', GOOGLE_PLACE_ID=''), \
                mock.patch('tours.resenas.urllib.request.urlopen') as urlopen:
            resp = self.client.get(reverse('tours:index'))
        urlopen.assert_not_called()
        self.assertIsNone(resp.context['resenas'])
        self.assertNotContains(resp, 'id="pasarela-resenas"')
        self.assertNotContains(resp, 'Reseñas de 5 estrellas')

    def test_muestra_solo_las_de_5_estrellas_y_consulta_una_vez(self):
        with self.settings(GOOGLE_PLACES_API_KEY='clave', GOOGLE_PLACE_ID='ChIJ123'), \
                self._respuesta_google(self.RESPUESTA) as urlopen:
            resp = self.client.get(reverse('tours:index'))
            self.client.get(reverse('tours:index'))
        self.assertEqual(urlopen.call_count, 1)  # la segunda vez sale de la caché
        resenas = resp.context['resenas']
        self.assertEqual([r['autor'] for r in resenas['resenas']], ['Ana P.'])
        self.assertEqual((resenas['calificacion'], resenas['total']), (4.9, 213))
        self.assertContains(resp, '¡Excelente viaje a Valquirico!')
        self.assertNotContains(resp, 'el camión llegó tarde')
        self.assertContains(resp, 'maps.app.goo.gl/m7bMQa9fnG3hkeBWA')

    def test_si_google_falla_la_portada_sigue_funcionando(self):
        import urllib.error
        from unittest import mock
        with self.settings(GOOGLE_PLACES_API_KEY='clave', GOOGLE_PLACE_ID='ChIJ123'), \
                mock.patch('tours.resenas.urllib.request.urlopen', side_effect=urllib.error.URLError('sin red')):
            resp = self.client.get(reverse('tours:index'))
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context['resenas'])


class OptimizarImagenesTests(EditorDeTourBase):
    """Las fotos se reducen y comprimen al subirlas, y las viejas con el comando."""

    @staticmethod
    def _bytes(tamano, modo='RGB', formato='PNG', color='red', **guardar):
        datos = BytesIO()
        Image.new(modo, tamano, color).save(datos, formato, **guardar)
        return datos.getvalue()

    def test_reduce_y_pasa_a_jpg(self):
        from .imagenes import optimizar_bytes
        nuevo, ext = optimizar_bytes(self._bytes((3000, 2000)), 1600)
        self.assertEqual(ext, '.jpg')
        with Image.open(BytesIO(nuevo)) as img:
            self.assertEqual((img.format, img.size), ('JPEG', (1600, 1067)))

    def test_con_transparencia_se_queda_en_png(self):
        from .imagenes import optimizar_bytes
        nuevo, ext = optimizar_bytes(self._bytes((2000, 1000), 'RGBA', color=(255, 0, 0, 0)), 1000)
        self.assertEqual(ext, '.png')
        with Image.open(BytesIO(nuevo)) as img:
            self.assertEqual(img.size, (1000, 500))
            self.assertEqual(img.mode, 'RGBA')

    def test_jpg_chico_no_se_toca(self):
        from .imagenes import optimizar_bytes
        self.assertIsNone(optimizar_bytes(self._bytes((800, 600), formato='JPEG'), 1600))

    def test_gira_la_foto_segun_la_camara(self):
        from .imagenes import optimizar_bytes
        exif = Image.Exif()
        exif[0x0112] = 6  # tomada con el celular de lado
        nuevo, _ = optimizar_bytes(self._bytes((400, 300), formato='JPEG', exif=exif), 1600)
        with Image.open(BytesIO(nuevo)) as img:
            self.assertEqual(img.size, (300, 400))

    def test_al_subir_desde_el_editor_quedan_ligeras(self):
        grande = SimpleUploadedFile('enorme.png', self._bytes((4000, 3000)), content_type='image/png')
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(carrusel_nuevas=[grande], imagen_principal=SimpleUploadedFile(
                                    'portada.png', self._bytes((4000, 3000), color='blue'), content_type='image/png')))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        foto = self.tour.carrusel.exclude(pk=self.vieja.pk).get()
        self.assertTrue(foto.imagen.name.startswith('tours/carrusel/enorme'))
        self.assertTrue(foto.imagen.name.endswith('.jpg'))
        with Image.open(foto.imagen.path) as img:
            self.assertEqual(img.size, (1600, 1200))
        self.tour.refresh_from_db()
        self.assertTrue(self.tour.imagen_principal.name.endswith('.jpg'))
        with Image.open(self.tour.imagen_principal.path) as img:
            self.assertEqual(img.size, (1920, 1440))

    def test_comando_optimiza_las_ya_subidas(self):
        from django.core.files.base import ContentFile
        from django.core.management import call_command
        from io import StringIO
        t = self.tour
        t.imagen_principal.save('vieja.png', ContentFile(self._bytes((3000, 2000))), save=False)
        t.save()
        copia = crear_tour('Bernal (prueba 1)', [], imagen_principal=t.imagen_principal.name)
        viejo = t.imagen_principal.name

        salida = StringIO()
        call_command('optimizar_imagenes', stdout=salida)
        self.assertIn('--aplicar', salida.getvalue())
        t.refresh_from_db()
        self.assertEqual(t.imagen_principal.name, viejo)  # sin --aplicar no cambia nada

        call_command('optimizar_imagenes', '--aplicar', stdout=StringIO())
        t.refresh_from_db()
        copia.refresh_from_db()
        self.assertTrue(t.imagen_principal.name.endswith('.jpg'))
        self.assertEqual(copia.imagen_principal.name, t.imagen_principal.name)
        self.assertFalse(t.imagen_principal.storage.exists(viejo))
        with Image.open(t.imagen_principal.path) as img:
            self.assertEqual(img.size, (1920, 1280))

        salida = StringIO()
        call_command('optimizar_imagenes', '--aplicar', stdout=salida)
        self.assertIn('ya están optimizadas', salida.getvalue())


class BarraReservaCelularTests(TestCase):
    def test_detalle_lleva_barra_fija_con_precio_y_apartar(self):
        tour = crear_tour('Atlixco', [HOY + datetime.timedelta(days=9)], anticipo=Decimal('700'))
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, 'id="barra-reserva"')
        self.assertContains(resp, 'aparta con $700')
        self.assertContains(resp, 'href="#reserva"')
        self.assertContains(resp, 'id="reserva"')

    def test_sin_botones_flotantes_de_redes(self):
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, 'em-whatsapp-flotante')
        self.assertNotContains(resp, 'Síguenos en Facebook')
        self.assertNotContains(resp, 'Síguenos en Instagram')
        self.assertNotContains(resp, 'id="barra-reserva"')  # la barra es solo del detalle

    def test_terminos_solo_en_el_pie(self):
        resp = self.client.get(reverse('tours:index'))
        self.assertNotContains(resp, '<a class="nav-link" href="/terminos.html">')
        self.assertContains(resp, '<a href="/terminos.html">Términos y condiciones</a>')


class AvisoPrivacidadTests(TestCase):
    def test_pagina_del_aviso(self):
        resp = self.client.get('/privacidad.html')
        self.assertContains(resp, '<h1>Aviso de privacidad</h1>', html=False)
        self.assertContains(resp, 'Experiencias Enjoying México')
        self.assertContains(resp, 'Píxel de Meta')
        self.assertContains(resp, 'Hoteles')
        self.assertContains(resp, 'info@enjoyingmexico.org')

    def test_enlazado_en_el_pie_y_antes_de_apartar(self):
        self.assertContains(self.client.get(reverse('tours:index')), 'href="/privacidad.html"')
        tour = crear_tour('Atlixco', [HOY + datetime.timedelta(days=9)])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertContains(resp, 'Consulta también nuestro <a href="/privacidad.html">aviso de privacidad</a>')


class MensajeApartarTests(TestCase):
    def test_una_salida_ya_lleva_la_fecha_en_el_mensaje(self):
        from django.utils import dateformat
        fecha = HOY + datetime.timedelta(days=9)
        tour = crear_tour('Atlixco', [fecha])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertEqual(resp.context['mensaje_apartar'],
                         f'Hola, quiero apartar en el tour Atlixco para el {dateformat.format(fecha, r"l j \d\e F")}')
        self.assertNotContains(resp, 'id="fechas-salida"')
        self.assertContains(resp, 'data-wa-base="Hola, quiero apartar en el tour Atlixco"', count=2)

    def test_varias_salidas_se_eligen_en_el_recuadro(self):
        tour = crear_tour('Atlixco', [HOY + datetime.timedelta(days=9), HOY + datetime.timedelta(days=16)])
        resp = self.client.get(reverse('tours:detalle', args=[tour.slug]))
        self.assertEqual(resp.context['mensaje_apartar'], 'Hola, quiero apartar en el tour Atlixco')
        self.assertContains(resp, 'id="fechas-salida"')
        self.assertContains(resp, 'class="em-chip em-fecha-opcion" data-fecha=', count=2)
        self.assertContains(resp, 'Elige tu fecha de salida')

    def test_pixel_registra_los_clics_de_whatsapp(self):
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, "fbq('track', /apartar/i.test(mensaje) ? 'Lead' : 'Contact', datos)")


class CalificacionGoogleEnDetalleTests(TestCase):
    def setUp(self):
        self.tour = crear_tour('Atlixco', [HOY + datetime.timedelta(days=9)])

    def test_muestra_las_resenas_en_su_propia_seccion(self):
        from unittest import mock
        resenas = [{'texto': f'Viaje increíble número {n}', 'autor': f'Viajero {n}', 'cuando': 'hace un mes'}
                   for n in range(8)]
        datos = {'calificacion': 4.9, 'total': 120, 'url': 'https://maps.google.com/enjoying', 'resenas': resenas}
        with mock.patch('tours.resenas.obtener_resenas', return_value=datos):
            resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertContains(resp, '<strong>4.9</strong>')
        self.assertContains(resp, '<span class="em-google-total">(120)</span>')
        self.assertContains(resp, 'href="https://maps.google.com/enjoying"')
        # Versión compacta (máximo 6), dos veces: columna del contenido (computadora) y después del precio (celular)
        self.assertContains(resp, 'class="em-resena-mini"', count=12)
        self.assertContains(resp, 'Viaje increíble número 0')
        html = resp.content.decode()
        self.assertLess(html.index('id="resenas"'), html.index('id="reserva"'))
        # En celular: después del recuadro de precios y antes de "Antes de apartar"
        celular = html.index('id="resenas-celular"')
        self.assertLess(html.index('id="reserva"'), celular)
        self.assertLess(celular, html.rindex('Antes de apartar'))

    def test_sin_datos_de_google_no_aparece(self):
        from unittest import mock
        with mock.patch('tours.resenas.obtener_resenas', return_value=None):
            resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertNotContains(resp, 'id="resenas"')
        self.assertNotContains(resp, 'class="em-google-calif')


class AvisoCookiesTests(TestCase):
    def test_barra_de_aviso_en_todas_las_paginas(self):
        tour = crear_tour('Atlixco', [HOY + datetime.timedelta(days=9)])
        for url in [reverse('tours:index'), reverse('tours:detalle', args=[tour.slug]), '/nosotros.html', '/privacidad.html']:
            resp = self.client.get(url)
            self.assertContains(resp, 'id="aviso-cookies"', msg_prefix=url)
            self.assertContains(resp, 'data-cookies="rechazadas"', msg_prefix=url)
            self.assertContains(resp, 'data-cookies="aceptadas"', msg_prefix=url)
            self.assertContains(resp, 'href="/privacidad.html#cookies"', msg_prefix=url)

    def test_el_pixel_no_se_carga_si_lo_rechazaron(self):
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, "if (window.emCookies !== 'rechazadas') {")
        self.assertContains(resp, "fbq('consent', 'revoke')")
        # Sin JavaScript no se puede elegir, así que tampoco se manda el píxel
        self.assertNotContains(resp, 'facebook.com/tr?')

    def test_el_aviso_de_privacidad_permite_cambiar_la_eleccion(self):
        resp = self.client.get('/privacidad.html')
        self.assertContains(resp, 'data-cookies-reabrir')
        self.assertContains(resp, 'Google Maps')


class BuscadorDeToursTests(TestCase):
    def test_texto_de_busqueda_sin_acentos_con_itinerario_y_palabras_clave(self):
        tour = crear_tour('Santuario El Rosario', [HOY + datetime.timedelta(days=9)],
                          descripcion='Bosque de oyameles en Michoacán.', palabras_clave='Mariposas, NIEVE')
        DiaItinerario.objects.create(tour=tour, dia=1, titulo='Angangueo', actividades='Caminata con las monarcas')
        texto = tour.texto_busqueda
        for palabra in ('santuario', 'michoacan', 'oyameles', 'angangueo', 'monarcas', 'mariposas', 'nieve', 'guia'):
            self.assertIn(palabra, texto.split())
        self.assertEqual(texto, texto.lower())
        self.assertNotIn(',', texto)

    def test_la_portada_tiene_el_buscador_y_el_texto_en_cada_tarjeta(self):
        tour = crear_tour('Tolantongó', [HOY + datetime.timedelta(days=9)], descripcion='Grutas y pozas termales.')
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, 'id="buscador-tours"')
        self.assertContains(resp, 'placeholder="Busca por lugar o actividad: monarcas, cascadas, playa…"')
        self.assertContains(resp, f'data-busqueda="{tour.texto_busqueda}"')
        self.assertIn('tolantongo', tour.texto_busqueda)
        # Sin resultados de búsqueda: invita a pedirlo por WhatsApp
        self.assertContains(resp, 'id="avisame-whatsapp"')
        self.assertContains(resp, 'Hola, busco un tour de ${termino}. ¿Me avisan cuando tengan uno?')
        self.assertContains(resp, "fbq('track', 'Search', { search_string: termino })")

    def test_buscador_aunque_no_haya_filtros_de_mes(self):
        crear_tour('Atlixco', [HOY + datetime.timedelta(days=9)])
        resp = self.client.get(reverse('tours:index'))
        self.assertContains(resp, 'id="buscador-tours"')
        self.assertNotContains(resp, 'aria-label="Filtrar por mes"')  # los botones de mes


class PalabrasClaveEnElEditorTests(EditorDeTourBase):
    def test_se_capturan_en_el_editor(self):
        resp = self.client.get(reverse('tours:editar', args=[self.tour.slug]))
        self.assertContains(resp, 'name="palabras_clave"')
        resp = self.client.post(reverse('tours:editar', args=[self.tour.slug]),
                                self._datos(palabras_clave='mariposas, bosque'))
        self.assertRedirects(resp, reverse('tours:panel_lista'))
        self.tour.refresh_from_db()
        self.assertEqual(self.tour.palabras_clave, 'mariposas, bosque')
