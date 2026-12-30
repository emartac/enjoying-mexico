import datetime

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from reservaciones.models import Reservacion
from viajes.models import Viaje, ViajeHabitacion, ViajeHabitacionPrecio
from .models import Habitacion, TipoHabitacion


class EliminarEnUsoTests(TestCase):
    """Al borrar algo que se está usando sale solo el aviso de error, con la causa."""

    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.tipo = TipoHabitacion.objects.create(nombre='Doble Estándar', capacidad=2)
        self.hab = Habitacion.objects.create(nombre_hotel='Hacienda', tipo=self.tipo, numero='101')
        self.viaje = Viaje.objects.create(nombre='Monarcas', destino='Michoacán',
                                          fecha_salida=datetime.date(2027, 1, 9),
                                          fecha_regreso=datetime.date(2027, 1, 10))

    def _avisos(self, r):
        return [(m.level_tag, str(m)) for m in get_messages(r.wsgi_request)]

    def test_tipo_en_uso_dice_por_que(self):
        Habitacion.objects.create(nombre_hotel='Hacienda', tipo=self.tipo, numero='102')
        ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=self.tipo, precio_por_persona=2500)
        r = self.client.post(reverse('hoteles:tipos_eliminar', args=[self.tipo.pk]))
        self.assertRedirects(r, reverse('hoteles:tipos_lista'), fetch_redirect_response=False)
        self.assertTrue(TipoHabitacion.objects.filter(pk=self.tipo.pk).exists())
        avisos = self._avisos(r)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0][0], 'error')
        self.assertIn('lo usan 2 habitaciones y tiene precio en 1 viaje', avisos[0][1])

    def test_tipo_sin_uso_se_borra(self):
        libre = TipoHabitacion.objects.create(nombre='King', capacidad=2)
        r = self.client.post(reverse('hoteles:tipos_eliminar', args=[libre.pk]))
        self.assertFalse(TipoHabitacion.objects.filter(pk=libre.pk).exists())
        self.assertEqual(self._avisos(r), [('success', 'Tipo "King" eliminado.')])

    def test_habitacion_en_uso_dice_por_que(self):
        ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=self.hab)
        Reservacion.objects.create(viaje=self.viaje, habitacion=self.hab, estado='confirmada',
                                   fecha_checkin=self.viaje.fecha_salida,
                                   fecha_checkout=self.viaje.fecha_regreso)
        r = self.client.post(reverse('hoteles:habitaciones_eliminar', args=[self.hab.pk]))
        self.assertTrue(Habitacion.objects.filter(pk=self.hab.pk).exists())
        avisos = self._avisos(r)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0][0], 'error')
        self.assertIn('tiene 1 reservación y está agregada a 1 viaje', avisos[0][1])

    def test_habitacion_sin_uso_se_borra(self):
        r = self.client.post(reverse('hoteles:habitaciones_eliminar', args=[self.hab.pk]))
        self.assertFalse(Habitacion.objects.filter(pk=self.hab.pk).exists())
        self.assertEqual(self._avisos(r), [('success', 'Habitación 101 eliminada.')])


class CamasDelTipoTests(TestCase):
    """Las camas se capturan una vez en el tipo; la habitación solo pide hotel, tipo y número."""

    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.mixta = TipoHabitacion.objects.create(nombre='Doble Mixta', capacidad=3,
                                                   camas='1 matrimonial + 1 individual')

    def test_la_habitacion_toma_las_camas_del_tipo(self):
        hab = Habitacion.objects.create(nombre_hotel='Hacienda', tipo=self.mixta, numero='7')
        self.assertEqual(hab.descripcion_camas, '1 matrimonial + 1 individual')
        self.assertEqual(str(self.mixta), 'Doble Mixta (hasta 3 personas) · 1 matrimonial + 1 individual')

    def test_sin_camas_en_el_tipo_usa_las_de_la_habitacion(self):
        tipo = TipoHabitacion.objects.create(nombre='Doble', capacidad=4)
        hab = Habitacion.objects.create(nombre_hotel='Hacienda', tipo=tipo, numero='8',
                                        num_camas=2, tamano_cama='matrimonial')
        self.assertEqual(hab.descripcion_camas, '2 camas matrimoniales')
        r = self.client.get(reverse('hoteles:tipos_lista'))
        self.assertContains(r, 'Falta capturar')

    def test_formulario_de_habitacion_sin_camas(self):
        r = self.client.get(reverse('hoteles:habitaciones_crear'))
        self.assertNotContains(r, 'name="num_camas"')
        self.assertNotContains(r, 'name="tamano_cama"')
        r = self.client.post(reverse('hoteles:habitaciones_crear'), {
            'nombre_hotel': 'Hacienda', 'tipo': self.mixta.pk, 'numero': '9', 'disponible': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Habitacion.objects.get(numero='9').descripcion_camas, '1 matrimonial + 1 individual')

    def test_el_tipo_captura_sus_camas(self):
        r = self.client.post(reverse('hoteles:tipos_crear'), {
            'nombre': 'King', 'capacidad': '2', 'camas': '1 cama King Size', 'descripcion': ''})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TipoHabitacion.objects.get(nombre='King').camas, '1 cama King Size')
