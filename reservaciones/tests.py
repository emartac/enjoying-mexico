import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from clientes.models import Cliente
from hoteles.models import Habitacion, TipoHabitacion
from viajes.models import Viaje, ViajeHabitacion, ViajeHabitacionPrecio
from .forms import ReservacionForm
from .models import ClienteReservacion, Reservacion

D = datetime.date


def crear_viaje(salida, regreso, nombre='Viaje', **extra):
    return Viaje.objects.create(nombre=nombre, destino=nombre, fecha_salida=salida,
                                fecha_regreso=regreso, **extra)


def reservar(viaje, *clientes, habitacion=None, estado='confirmada', **extra):
    res = Reservacion.objects.create(viaje=viaje, habitacion=habitacion, estado=estado,
                                     fecha_checkin=viaje.fecha_salida,
                                     fecha_checkout=viaje.fecha_regreso, **extra)
    for i, c in enumerate(clientes):
        ClienteReservacion.objects.create(reservacion=res, cliente=c, es_titular=(i == 0))
    return res


class ViajeroFrecuenteTests(TestCase):
    def setUp(self):
        self.ana = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='a@x.com',
                                          telefono='1', viajero_frecuente=True)
        # Simula un cliente marcado antes de que existiera la regla
        Cliente.objects.filter(pk=self.ana.pk).update(frecuente_desde=None)
        self.ana.refresh_from_db()

    def test_sin_viajes_sigue_vigente(self):
        self.assertTrue(self.ana.frecuente_vigente(D(2030, 1, 1)))
        self.assertEqual(self.ana.estado_frecuente, ('vigente', None))

    def test_vence_un_anio_despues_del_ultimo_viaje(self):
        reservar(crear_viaje(D(2026, 3, 1), D(2026, 3, 3)), self.ana)
        self.assertTrue(self.ana.frecuente_vigente(D(2027, 3, 3)))
        self.assertFalse(self.ana.frecuente_vigente(D(2027, 3, 4)))

    def test_los_viajes_cancelados_no_cuentan(self):
        reservar(crear_viaje(D(2026, 3, 1), D(2026, 3, 3)), self.ana)
        reservar(crear_viaje(D(2027, 1, 1), D(2027, 1, 2)), self.ana, estado='cancelada')
        self.assertFalse(self.ana.frecuente_vigente(D(2027, 6, 1)))

    def test_al_vencer_no_la_recupera_con_un_viaje_nuevo(self):
        reservar(crear_viaje(D(2024, 1, 1), D(2024, 1, 3)), self.ana)
        reservar(crear_viaje(D(2026, 1, 1), D(2026, 1, 3)), self.ana)  # más de un año después
        self.assertFalse(self.ana.frecuente_vigente(D(2026, 2, 1)))
        self.assertEqual(self.ana.vencimiento_frecuente(D(2026, 2, 1)), D(2025, 1, 3))

    def test_renovar_empieza_de_nuevo(self):
        user = User.objects.create_user('admin', password='x')
        self.client.force_login(user)
        reservar(crear_viaje(D(2024, 1, 1), D(2024, 1, 3)), self.ana)
        self.assertFalse(self.ana.frecuente_vigente())
        self.client.post(reverse('clientes:renovar_frecuente', args=[self.ana.pk]))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.frecuente_desde, datetime.date.today())
        self.assertTrue(self.ana.frecuente_vigente())

    def test_marcar_y_desmarcar_guarda_la_fecha(self):
        beto = Cliente.objects.create(nombre='Beto', apellido='R', email='b@x.com')
        self.assertIsNone(beto.frecuente_desde)
        beto.viajero_frecuente = True
        beto.save()
        self.assertEqual(beto.frecuente_desde, datetime.date.today())
        beto.viajero_frecuente = False
        beto.save()
        self.assertIsNone(beto.frecuente_desde)


class DesgloseYCamaExtraTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('admin', password='x')
        self.client.force_login(self.user)
        self.sencilla = TipoHabitacion.objects.create(nombre='Sencilla', capacidad=1)
        self.doble = TipoHabitacion.objects.create(nombre='Doble', capacidad=2)
        self.viaje = crear_viaje(D(2027, 3, 1), D(2027, 3, 3), nombre='Oaxaca',
                                 costo_cama_extra=Decimal('500'))
        ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=self.doble,
                                             precio_por_persona=4500, precio_frecuente=4200)
        ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=self.sencilla,
                                             precio_por_persona=6000, precio_frecuente=5500)
        self.h_doble = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.doble, numero='101')
        self.h_sencilla = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.sencilla, numero='301')
        for h in (self.h_doble, self.h_sencilla):
            ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=h)
        self.ana = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='a@x.com',
                                          telefono='1', viajero_frecuente=True)
        self.beto = Cliente.objects.create(nombre='Beto', apellido='Ruiz', email='b@x.com')

    def test_desglose_por_pasajero(self):
        res = reservar(self.viaje, self.ana, self.beto, habitacion=self.h_doble)
        filas = res.desglose_por_cliente()
        self.assertEqual([(f['cliente'], f['tarifa'], f['precio']) for f in filas],
                         [(self.ana, 'Frecuente', Decimal('4200')), (self.beto, 'Regular', Decimal('4500'))])
        self.assertEqual(res.total, Decimal('8700'))

    def test_frecuente_vencido_paga_regular(self):
        Cliente.objects.filter(pk=self.ana.pk).update(frecuente_desde=D(2024, 6, 1))
        reservar(crear_viaje(D(2025, 1, 1), D(2025, 1, 3)), self.ana)
        res = reservar(self.viaje, self.ana, habitacion=self.h_doble)
        fila = res.desglose_por_cliente()[0]
        self.assertEqual(fila['tarifa'], 'Regular')
        self.assertTrue(fila['frecuente_vencido'])
        self.assertEqual(res.total, Decimal('4500'))

    def test_cama_extra_suma_al_total(self):
        res = reservar(self.viaje, self.beto, habitacion=self.h_sencilla, camas_extra=2)
        self.assertEqual(res.total, Decimal('6000') + 2 * Decimal('500'))
        self.assertEqual(res.desglose_precio()[-1]['etiqueta'], 'Cama extra')

    def test_pase_de_abordar_menciona_la_cama_extra(self):
        # Ana y Ale en una Doble de una cama piden una cama extra
        res = reservar(self.viaje, self.ana, self.beto, habitacion=self.h_doble, camas_extra=1)
        self.assertEqual(res.total, Decimal('4200') + Decimal('4500') + Decimal('500'))
        self.client.post(reverse('reservaciones:enviar_pases', args=[res.pk]))
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('<strong>Camas:</strong> 1 + 1 extra', mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].attachments[0][2], 'application/pdf')

    def _form(self, **datos):
        base = {'viaje': self.viaje.pk, 'habitacion': self.h_doble.pk, 'estado': 'pendiente'}
        return ReservacionForm({**base, **datos}, viaje_id=self.viaje.pk)

    def _guardar(self, form):
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.fecha_checkin = self.viaje.fecha_salida  # lo pone la vista al guardar
        form.instance.fecha_checkout = self.viaje.fecha_regreso
        return form.save()

    def test_cama_extra_en_cualquier_habitacion_con_el_costo_del_viaje(self):
        form = ReservacionForm(viaje_id=self.viaje.pk)
        self.assertEqual(form.initial['costo_cama_extra'], Decimal('500'))  # se propone el del viaje
        form = self._form(camas_extra=1)  # costo vacío: toma el del viaje
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['costo_cama_extra'], Decimal('500'))

    def test_cama_extra_requiere_habitacion(self):
        dia = crear_viaje(D(2027, 5, 1), D(2027, 5, 1), nombre='Atlixco', precio_por_persona=900)
        form = ReservacionForm({'viaje': dia.pk, 'camas_extra': 1, 'costo_cama_extra': 300,
                                'estado': 'pendiente'}, viaje_id=dia.pk)
        self.assertFalse(form.is_valid())
        self.assertIn('elige la habitación', str(form.errors['camas_extra']))

    def test_primer_costo_se_guarda_en_el_viaje(self):
        self.viaje.costo_cama_extra = None
        self.viaje.save()
        self.assertFalse(self._form(camas_extra=1).is_valid())  # sin costo en ningún lado
        form = self._form(camas_extra=1, costo_cama_extra='450')
        res = self._guardar(form)
        self.viaje.refresh_from_db()
        self.assertEqual(self.viaje.costo_cama_extra, Decimal('450'))
        self.assertEqual(res.precio_cama_extra(), (1, Decimal('450')))

    def test_cambiar_costo_del_viaje_no_altera_reservaciones_hechas(self):
        res = self._guardar(self._form(camas_extra=1))
        self.viaje.costo_cama_extra = Decimal('800')
        self.viaje.save()
        res.refresh_from_db()
        self.assertEqual(res.precio_cama_extra(), (1, Decimal('500')))

    def test_pantalla_pdf_y_correo_muestran_cada_pasajero(self):
        res = reservar(self.viaje, self.ana, self.beto, habitacion=self.h_doble)
        r = self.client.get(reverse('reservaciones:detalle', args=[res.pk]))
        self.assertContains(r, 'Pasajero')
        self.assertContains(r, 'Frecuente')
        self.assertContains(r, '$4,200.00')
        r = self.client.get(reverse('reservaciones:pdf', args=[res.pk]))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.client.post(reverse('reservaciones:enviar_email', args=[res.pk]))
        self.assertEqual(len(mail.outbox), 1)
        cuerpo = mail.outbox[0].body
        self.assertIn('Beto Ruiz', cuerpo)
        self.assertIn('Regular', cuerpo)
        self.assertIn('$4,500.00', cuerpo)


class ReservarDesdeClienteTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        hoy = datetime.date.today()
        self.doble = TipoHabitacion.objects.create(nombre='Doble', capacidad=2)
        self.viaje = crear_viaje(hoy + datetime.timedelta(days=6), hoy + datetime.timedelta(days=8),
                                 nombre='Zacatecas', costo_cama_extra=Decimal('500'))
        ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=self.doble,
                                             precio_por_persona=4500, precio_frecuente=4200)
        self.hab = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.doble, numero='204')
        ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=self.hab)
        self.ana = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='a@x.com',
                                          telefono='1', viajero_frecuente=True)

    def test_ficha_del_cliente_tiene_la_ventana(self):
        r = self.client.get(reverse('clientes:detalle', args=[self.ana.pk]))
        self.assertContains(r, 'modalReservarCliente')
        self.assertContains(r, 'Zacatecas')
        self.assertContains(r, f"/reservaciones/nueva/?clientes={self.ana.pk}&titular={self.ana.pk}'")
        # El formulario completo abre con la clienta ya elegida como titular
        r = self.client.get(reverse('reservaciones:crear'), {'clientes': self.ana.pk, 'titular': self.ana.pk})
        self.assertContains(r, '"nombre": "Ana P\\u00e9rez"')

    def test_opciones_del_viaje(self):
        r = self.client.get(reverse('reservaciones:opciones_viaje'),
                            {'viaje': self.viaje.pk, 'cliente': self.ana.pk})
        d = r.json()
        self.assertFalse(d['es_viaje_dia'])
        self.assertEqual(d['habitaciones'][0]['libres'], 2)
        self.assertEqual(d['habitaciones'][0]['tarifa'], {'precio': 4200.0, 'tarifa': 'Frecuente'})
        self.assertEqual(d['costo_cama_extra'], 500.0)

    def test_crear_desde_la_ventana(self):
        datos = {'viaje': self.viaje.pk, 'habitacion': self.hab.pk, 'camas_extra': '1',
                 'estado': 'pendiente', 'clientes': self.ana.pk, 'titular': self.ana.pk}
        r = self.client.post(reverse('reservaciones:crear'), datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertTrue(r.json()['ok'])
        res = Reservacion.objects.get()
        self.assertEqual(r.json()['redirect'], reverse('reservaciones:detalle', args=[res.pk]))
        self.assertEqual(res.titular, self.ana)
        self.assertEqual(res.total, Decimal('4700'))
        # El aviso de éxito sale como ventana emergente en la siguiente página
        r = self.client.get(r.json()['redirect'])
        self.assertContains(r, 'aviso-emergente')
        self.assertContains(r, 'creada con 1 cliente(s)')

    def test_errores_se_muestran_en_la_ventana(self):
        datos = {'viaje': self.viaje.pk, 'estado': 'pendiente',
                 'clientes': self.ana.pk, 'titular': self.ana.pk}
        r = self.client.post(reverse('reservaciones:crear'), datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 400)
        self.assertTrue(any('elige la habitación' in e for e in r.json()['errores']))
        self.assertFalse(Reservacion.objects.exists())


class TableroTests(TestCase):
    def test_proximas_salidas_muestran_precios_e_indicadores_al_final(self):
        hoy = datetime.date.today()
        user = User.objects.create_user('admin', password='x')
        self.client.force_login(user)
        doble = TipoHabitacion.objects.create(nombre='Doble', capacidad=2)
        varios = crear_viaje(hoy + datetime.timedelta(days=6), hoy + datetime.timedelta(days=8), nombre='Zacatecas')
        ViajeHabitacionPrecio.objects.create(viaje=varios, tipo_habitacion=doble,
                                             precio_por_persona=4500, precio_frecuente=4200)
        crear_viaje(hoy + datetime.timedelta(days=7), hoy + datetime.timedelta(days=7), nombre='Atlixco',
                    precio_por_persona=900, precio_frecuente=850)
        crear_viaje(hoy + datetime.timedelta(days=9), hoy + datetime.timedelta(days=9), nombre='Sin precio')
        r = self.client.get(reverse('home'))
        html = r.content.decode()
        for texto in ('$4,500.00', '$4,200.00', '$900.00', '$850.00', 'Sin precio · capturar'):
            self.assertIn(texto, html)
        self.assertNotIn('sin saldo', html)
        self.assertLess(html.index('Próximas salidas'), html.index('Por cobrar'))


class EstadosTests(TestCase):
    def test_solo_tres_estados(self):
        self.assertEqual([e for e, _ in Reservacion.ESTADOS], ['pendiente', 'confirmada', 'cancelada'])
        with self.assertRaises(NoReverseMatch):
            reverse('reservaciones:completar', args=[1])
