import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from clientes.models import Cliente
from hoteles.models import Habitacion, TipoHabitacion
from reservaciones.models import ClienteReservacion, Pago, Reservacion
from viajes.models import Viaje, ViajeHabitacion

D = datetime.date


class LimpiarDatosTests(TestCase):
    def setUp(self):
        self.url = reverse('limpiar_datos')
        self.tipo = TipoHabitacion.objects.create(nombre='Doble', capacidad=2)
        self._crear_datos()

    def _crear_datos(self):
        hab = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.tipo, numero='101')
        viaje = Viaje.objects.create(nombre='Oaxaca', destino='Oaxaca',
                                     fecha_salida=D(2027, 3, 1), fecha_regreso=D(2027, 3, 3))
        ViajeHabitacion.objects.create(viaje=viaje, habitacion=hab)
        n = Cliente.objects.count() + 1  # el correo es único
        cliente = Cliente.objects.create(nombre='Ana', apellido='Pérez', email=f'ana{n}@x.com')
        res = Reservacion.objects.create(viaje=viaje, habitacion=hab, estado='confirmada',
                                         fecha_checkin=viaje.fecha_salida,
                                         fecha_checkout=viaje.fecha_regreso)
        ClienteReservacion.objects.create(reservacion=res, cliente=cliente, es_titular=True)
        return res

    def _entrar(self, superusuario=True):
        if superusuario:
            user = User.objects.create_superuser('jefe', password='x')
        else:
            user = User.objects.create_user('staff', password='x', is_staff=True)
        self.client.force_login(user)

    def test_solo_superusuarios(self):
        self._entrar(superusuario=False)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.post(self.url, {'confirmacion': 'BORRAR'})
        self.assertEqual(Reservacion.objects.count(), 1)

    def test_pagina_muestra_conteos(self):
        self._entrar()
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Reservaciones')
        self.assertContains(resp, 'BORRAR')

    def test_sin_la_palabra_no_borra_nada(self):
        self._entrar()
        self.client.post(self.url, {'confirmacion': 'borrar'})
        self.assertEqual(Reservacion.objects.count(), 1)
        self.assertEqual(Cliente.objects.count(), 1)

    def test_borra_todo_y_reinicia_ids(self):
        self._entrar()
        self._crear_datos()  # segundo juego, para que los IDs pasen de 1
        resp = self.client.post(self.url, {'confirmacion': 'BORRAR'})
        self.assertRedirects(resp, reverse('home'), fetch_redirect_response=False)
        for modelo in (Reservacion, ClienteReservacion, Pago, Viaje, ViajeHabitacion,
                       Cliente, Habitacion):
            self.assertFalse(modelo.objects.exists(), modelo.__name__)
        self.assertEqual(TipoHabitacion.objects.count(), 1)

        res = self._crear_datos()
        self.assertEqual(res.pk, 1)
        self.assertEqual(res.viaje.pk, 1)
        self.assertEqual(Cliente.objects.get().pk, 1)
        self.assertEqual(Habitacion.objects.get().pk, 1)
