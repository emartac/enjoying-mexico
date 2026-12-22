import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import DiaItinerario, FechaSalida, ImagenCarrusel, Tour, separar_punto_salida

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

    def test_filtros_de_mes_y_salida(self):
        resp = self.client.get(reverse('tours:index'))
        mes_10 = f'{self.en_10.year}-{self.en_10.month:02d}'
        mes_45 = f'{self.en_45.year}-{self.en_45.month:02d}'
        claves_mes = [c for c, _ in resp.context['filtro_meses']]
        self.assertEqual(claves_mes, list(dict.fromkeys([mes_10, mes_45])))
        self.assertEqual(resp.context['filtro_salidas'],
                         [('metro chabacano', 'Metro Chabacano'), ('auditorio nacional', 'Auditorio Nacional')])
        peña = resp.context['tours'][0]
        self.assertEqual(peña.chips_fechas, [self.en_10, self.en_45])
        self.assertEqual(peña.claves_salida, 'metro chabacano|auditorio nacional')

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
        # El filtro de la portada usa solo el lugar, sin la hora
        resp = self.client.get(reverse('tours:index'))
        self.assertEqual(resp.context['tours'][0].salidas, ['Estadio Azteca', 'Metro Tepalcates', 'Sin hora'])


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
        resp = self.client.get(reverse('tours:detalle', args=[self.tour.slug]))
        self.assertEqual(resp.context['fotos'],
                         ['/media/tours/principal/x.jpg', '/media/tours/carrusel/a.jpg', '/media/tours/carrusel/b.jpg'])
        self.assertContains(resp, 'carruselPortada')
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
