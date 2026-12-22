import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import DiaItinerario, FechaSalida, Tour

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
