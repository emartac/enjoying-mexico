import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.utils import timezone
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
        self.assertIn('<strong>Camas:</strong> 1 cama + 1 extra', mail.outbox[0].body)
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


class CambiosSolicitadosTests(TestCase):
    """Los 5 cambios del documento de solicitudes."""

    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        hoy = datetime.date.today()
        self.doble = TipoHabitacion.objects.create(nombre='Doble Estándar', capacidad=2)
        self.viaje = crear_viaje(hoy + datetime.timedelta(days=2), hoy + datetime.timedelta(days=4),
                                 nombre='Zacatecas Navideño')
        ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=self.doble,
                                             precio_por_persona=4500, precio_frecuente=4200)
        self.hab = Habitacion.objects.create(nombre_hotel='Mesón de la Merced', tipo=self.doble,
                                             numero='5', num_camas=1, tamano_cama='matrimonial')
        ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=self.hab)
        self.ana = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='a@x.com', telefono='1')
        self.ale = Cliente.objects.create(nombre='Ale', apellido='Ruiz', email='b@x.com', telefono='2')

    def test_1_busqueda_muestra_ultimo_viaje(self):
        pasado = crear_viaje(D(2025, 10, 25), D(2025, 10, 25), nombre='Monarcas y Azufres')
        reservar(pasado, self.ana)
        reservar(self.viaje, self.ana, habitacion=self.hab)  # futuro: no es "último viaje"
        d = self.client.get(reverse('clientes:buscar'), {'q': 'Ana'}).json()
        self.assertEqual(d['clientes'][0]['ultimo_viaje'], 'Monarcas y Azufres · 25/10/2025')
        d = self.client.get(reverse('clientes:buscar'), {'q': 'Ale'}).json()
        self.assertEqual(d['clientes'][0]['ultimo_viaje'], '')

    def test_2_confirmacion_y_pase_muestran_camas(self):
        self.assertEqual(self.hab.descripcion_camas, '1 cama matrimonial')
        self.hab.num_camas, self.hab.tamano_cama = 2, 'individual'
        self.assertEqual(self.hab.descripcion_camas, '2 camas individuales')
        self.hab.num_camas, self.hab.tamano_cama = 1, 'matrimonial'
        res = reservar(self.viaje, self.ana, habitacion=self.hab)
        self.client.post(reverse('reservaciones:enviar_email', args=[res.pk]))
        self.assertIn('1 cama matrimonial', mail.outbox[0].body)
        self.client.post(reverse('reservaciones:enviar_pases', args=[res.pk]))
        self.assertIn('<strong>Camas:</strong> 1 cama matrimonial', mail.outbox[1].body)

    def test_3_tablero_muestra_saldo_del_viaje(self):
        res = reservar(self.viaje, self.ana, habitacion=self.hab)
        res.pagos.create(monto=1000, fecha=datetime.date.today(), metodo='efectivo')
        html = self.client.get(reverse('home')).content.decode()
        self.assertIn('Saldo pendiente', html)
        self.assertIn('$3,500.00', html)  # 4,500 - 1,000
        self.assertIn('$4,200.00', html)  # los precios siguen, dentro de la ventana
        self.assertIn('btn-ver-precios', html)
        self.assertIn('modalPreciosViaje', html)

    def test_4_reservaciones_del_viaje_con_envios_saldo_y_viajeros(self):
        res = reservar(self.viaje, self.ana, self.ale, habitacion=self.hab)
        url = reverse('viajes:detalle', args=[self.viaje.pk])
        html = self.client.get(url).content.decode()
        self.assertIn('Confirmación no enviada', html)
        self.assertIn('Pases no enviados', html)
        self.assertIn('Doble Estándar #5', html)
        self.assertIn('Ale Ruiz', html)
        self.assertIn('$9,000.00', html)
        self.client.post(reverse('reservaciones:enviar_email', args=[res.pk]))
        self.client.post(reverse('reservaciones:enviar_pases', args=[res.pk]))
        res.refresh_from_db()
        self.assertIsNotNone(res.confirmacion_enviada_en)
        self.assertIsNotNone(res.pases_enviados_en)
        html = self.client.get(url).content.decode()
        self.assertIn('Confirmación enviada el', html)
        self.assertIn('Pases enviados el', html)

    def test_5_habitacion_compartida_muestra_a_los_dos_viajeros(self):
        r1 = reservar(self.viaje, self.ana, habitacion=self.hab)
        # La lista de habitaciones avisa que la Hab. 5 tiene un lugar libre
        r = self.client.get(reverse('reservaciones:crear'), {'viaje': self.viaje.pk})
        self.assertContains(r, 'compartida: 1 de 2 libre')
        r2 = reservar(self.viaje, self.ale, habitacion=self.hab)
        html = self.client.get(reverse('viajes:habitaciones', args=[self.viaje.pk])).content.decode()
        self.assertEqual(html.count('Hab. 5 — Doble Estándar'), 1)  # una sola tarjeta
        for texto in ('Ana Pérez', 'Ale Ruiz', r1.codigo, r2.codigo, 'Compartida', 'Llena'):
            self.assertIn(texto, html)


class EnviosTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.viaje = crear_viaje(D(2027, 3, 1), D(2027, 3, 1), nombre='Atlixco', precio_por_persona=900)
        self.ana = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='ana@x.com', telefono='1')
        self.ale = Cliente.objects.create(nombre='Ale', apellido='Ruiz', email='ale@x.com', telefono='2')
        self.leo = Cliente.objects.create(nombre='Leo', apellido='Díaz')  # sin correo
        self.res = reservar(self.viaje, self.ana, self.ale, self.leo)

    def _avisos(self, respuesta):
        from django.contrib.messages import get_messages
        return [str(m) for m in get_messages(respuesta.wsgi_request)]

    def test_todos_los_pases_llegan_a_todos_los_correos(self):
        r = self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertEqual([m.to for m in mail.outbox], [['ana@x.com'], ['ale@x.com']])
        for m in mail.outbox:
            # 3 pases: también el de Leo, que no tiene correo
            nombres = [a[0] for a in m.attachments]
            self.assertEqual(len(nombres), 3)
            for viajero in ('Ana_Pérez', 'Ale_Ruiz', 'Leo_Díaz'):
                self.assertTrue(any(viajero in n for n in nombres), (viajero, nombres))
                self.assertIn(viajero.replace('_', ' '), m.body)
        self.assertEqual(self._avisos(r), [
            'Pases enviados (3):\n• Ana Pérez\n• Ale Ruiz\n• Leo Díaz'
            '\nA estos correos:\n• Ana Pérez — ana@x.com\n• Ale Ruiz — ale@x.com'])

    def test_nombres_se_escapan_en_el_correo(self):
        self.leo.apellido = '<b>Díaz</b>'
        self.leo.save()
        self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertIn('&lt;b&gt;Díaz', mail.outbox[0].body)

    def test_si_falla_un_correo_los_demas_se_envian(self):
        from unittest import mock
        from django.core.mail import EmailMessage
        original = EmailMessage.send

        def enviar(msg, *a, **k):
            if msg.to == ['ana@x.com']:
                raise OSError('buzón no existe')
            return original(msg, *a, **k)

        with mock.patch.object(EmailMessage, 'send', enviar):
            r = self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertEqual([m.to[0] for m in mail.outbox], ['ale@x.com'])
        self.assertEqual(len(mail.outbox[0].attachments), 3)
        self.assertIn('No se pudieron enviar los pases a:\n• Ana Pérez (ana@x.com): buzón no existe', self._avisos(r))
        self.res.refresh_from_db()
        self.assertIsNotNone(self.res.pases_enviados_en)

    def test_ventana_lista_los_pases_y_los_correos(self):
        html = self.client.get(reverse('reservaciones:detalle', args=[self.res.pk])).content.decode()
        self.assertIn('los 3 pase(s)', html)
        self.assertIn('Enviar a 2 correo(s)', html)

    def test_confirmacion_lleva_terminos_y_lista_destinatarios(self):
        r = self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        self.assertIn('https://www.enjoyingmexico.org/terminos.html', mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, ['ana@x.com', 'ale@x.com'])
        self.assertIn('Correo de confirmación enviado a:\n• Ana Pérez — ana@x.com\n• Ale Ruiz — ale@x.com', self._avisos(r))
        # En la página siguiente, el aviso muestra cada destinatario en su renglón y no se cierra solo
        html = self.client.get(reverse('reservaciones:detalle', args=[self.res.pk])).content.decode()
        self.assertIn('Correo de confirmación enviado a:<br>• Ana Pérez — ana@x.com<br>• Ale Ruiz', html)
        self.assertIn('data-bs-autohide="false"', html)


class CopiaOcultaTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        viaje = crear_viaje(D(2027, 3, 1), D(2027, 3, 1), nombre='Atlixco', precio_por_persona=900)
        self.res = reservar(viaje, *[Cliente.objects.create(nombre=n, apellido='P', email=f'{n}@x.com', telefono='1')
                                     for n in ('ana', 'ale', 'leo')])

    def test_confirmacion_con_copia_oculta(self):
        self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        m = mail.outbox[0]
        self.assertEqual(m.bcc, ['reservaciones@enjoyingmexico.org'])
        # No se ve: ni encabezado Bcc ni la dirección entre los destinatarios visibles
        # (el remitente sí puede ser esa misma dirección, como en el servidor)
        msg = m.message()
        self.assertIsNone(msg['Bcc'])
        self.assertIsNone(msg['Cc'])
        self.assertNotIn('reservaciones@enjoyingmexico.org', msg['To'])

    def test_pases_una_sola_copia_oculta(self):
        self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertEqual([m.bcc for m in mail.outbox], [['reservaciones@enjoyingmexico.org'], [], []])

    def _salida_en(self, dias):
        from django.utils import timezone
        viaje = self.res.viaje
        viaje.fecha_salida = timezone.localdate() + datetime.timedelta(days=dias)
        viaje.fecha_regreso = viaje.fecha_salida + datetime.timedelta(days=2)
        viaje.save()
        return viaje

    def test_fecha_limite_es_una_semana_antes_de_la_salida(self):
        viaje = self._salida_en(30)
        limite = viaje.fecha_salida - datetime.timedelta(days=7)
        self.assertEqual(viaje.fecha_limite_pago, limite)
        self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        self.assertIn(
            f'Recuerda que el día {limite:%d/%m/%Y} es la fecha límite para liquidar tu viaje.',
            mail.outbox[0].body)

    def test_el_mismo_dia_limite_aun_se_muestra(self):
        self._salida_en(7)
        self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        self.assertIn('fecha límite', mail.outbox[0].body)

    def test_fecha_limite_ya_pasada_pide_liquidar_antes_de_salir(self):
        viaje = self._salida_en(3)
        self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        cuerpo = mail.outbox[0].body
        self.assertNotIn('fecha límite', cuerpo)
        self.assertIn(
            f'Recuerda que tu viaje debe quedar liquidado antes de la salida, el día {viaje.fecha_salida:%d/%m/%Y}.',
            cuerpo)

    def test_pases_llevan_recomendaciones(self):
        viaje = self.res.viaje
        viaje.recomendaciones = '- Lleva bloqueador\n\n• Ropa <cómoda>\n'
        viaje.save()
        self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        cuerpo = mail.outbox[0].body
        self.assertIn('Recomendaciones', cuerpo)
        self.assertIn('<li style="margin-bottom:4px">Lleva bloqueador</li>', cuerpo)
        self.assertIn('Ropa &lt;cómoda&gt;', cuerpo)

    def test_pases_sin_recomendaciones_no_muestran_la_seccion(self):
        self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertNotIn('Recomendaciones', mail.outbox[0].body)

    def test_si_falla_el_primero_la_copia_va_en_el_siguiente(self):
        from unittest import mock
        from django.core.mail import EmailMessage
        original = EmailMessage.send

        def enviar(msg, *a, **k):
            if msg.to == ['ana@x.com']:
                raise OSError('falla')
            return original(msg, *a, **k)

        with mock.patch.object(EmailMessage, 'send', enviar):
            self.client.post(reverse('reservaciones:enviar_pases', args=[self.res.pk]))
        self.assertEqual([m.bcc for m in mail.outbox], [['reservaciones@enjoyingmexico.org'], []])

    def test_se_puede_desactivar(self):
        from django.test import override_settings
        with override_settings(EMAIL_COPIA_RESERVACIONES=''):
            self.client.post(reverse('reservaciones:enviar_email', args=[self.res.pk]))
        self.assertEqual(mail.outbox[0].bcc, [])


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


class CambiarHabitacionTests(TestCase):
    """Reservación en una Doble llena a la que se suman 2 viajeros y pasa a Cuádruple."""

    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.viaje = crear_viaje(D(2027, 1, 11), D(2027, 1, 13), nombre='Sierra Gorda')
        doble = TipoHabitacion.objects.create(nombre='Doble Compartida', capacidad=2)
        cuadruple = TipoHabitacion.objects.create(nombre='Cuádruple', capacidad=4)
        self.doble, self.cuadruple = (
            Habitacion.objects.create(nombre_hotel='Hotel', tipo=t, numero=n) for t, n in ((doble, '1'), (cuadruple, '8')))
        for h, precio in ((self.doble, 2999), (self.cuadruple, 2500)):
            ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=h)
            ViajeHabitacionPrecio.objects.create(viaje=self.viaje, tipo_habitacion=h.tipo, precio_por_persona=precio)
        self.clientes = [Cliente.objects.create(nombre=n, apellido='P', email=f'{n}@x.com', telefono='1')
                         for n in ('Ryder', 'Zuma', 'Chase', 'Marshall')]
        self.res = reservar(self.viaje, *self.clientes[:2], habitacion=self.doble)
        self.url = reverse('reservaciones:editar', args=[self.res.pk])

    def _editar(self, habitacion, clientes):
        return self.client.post(self.url, {
            'viaje': self.viaje.pk, 'habitacion': habitacion.pk, 'estado': 'confirmada',
            'clientes': [c.pk for c in clientes], 'titular': clientes[0].pk}, follow=True)

    def test_detalle_lleva_a_cambiar_la_habitacion(self):
        r = self.client.get(reverse('reservaciones:detalle', args=[self.res.pk]))
        self.assertContains(r, 'Agregar viajeros y cambiar habitación')
        self.assertContains(self.client.get(self.url), '· 4 lugares')

    def test_sumar_viajeros_y_pasar_a_cuadruple(self):
        self.res.pagos.create(monto=1000, fecha=D(2026, 12, 10), metodo='efectivo')
        self.res.pases_enviados_en = timezone.now()
        self.res.save()
        r = self._editar(self.cuadruple, self.clientes)
        self.assertContains(r, 'ya habías enviado los pases')
        self.res.refresh_from_db()
        self.assertEqual((self.res.habitacion, self.res.num_clientes), (self.cuadruple, 4))
        self.assertEqual(self.res.saldo_pendiente, Decimal('9000'))  # 4 x 2,500 - 1,000
        self.assertEqual(self.viaje.ocupados_por_habitacion()[self.doble.pk], 0)  # la Doble queda libre
        self.assertNotContains(self._editar(self.cuadruple, self.clientes), 'ya habías enviado')  # sin cambios

    def test_no_caben_en_la_doble(self):
        r = self._editar(self.doble, self.clientes)
        self.assertContains(r, 'solo tiene 2 lugar(es) libre(s)')
        self.assertEqual(self.res.clientes.count(), 2)


class QRPaseAbordajeTests(TestCase):
    def test_qr_lleva_a_terminos_y_condiciones(self):
        from unittest import mock
        from . import utils
        viaje = crear_viaje(D(2027, 3, 1), D(2027, 3, 3))
        res = reservar(viaje, Cliente.objects.create(nombre='Ana', apellido='Pérez'))
        with mock.patch.object(utils, '_qr_png', wraps=utils._qr_png) as qr:
            pdf = utils.generar_pase_abordaje(res, res.clientes_reservacion.get())
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertEqual({c.args[0] for c in qr.call_args_list},
                         {'https://www.enjoyingmexico.org/terminos.html'})

    def test_nombre_del_viaje_sin_la_fecha(self):
        from .utils import nombre_sin_fecha
        casos = {
            'Mariposas Monarca Los Azufres 09 ENE': 'Mariposas Monarca Los Azufres',
            'Huasteca Potosina 25 al 27 de dic': 'Huasteca Potosina',
            'Zacatecas 30 de mayo al 1 de junio': 'Zacatecas',
            'Grutas - 5-7 Abril 2027': 'Grutas',
            'Cascadas Tres Marías': 'Cascadas Tres Marías',
            'Pueblo Mágico 4 Mares': 'Pueblo Mágico 4 Mares',
            'Ruta 66': 'Ruta 66',
            '09 ENE': '09 ENE',
        }
        for nombre, esperado in casos.items():
            with self.subTest(nombre=nombre):
                self.assertEqual(nombre_sin_fecha(nombre), esperado)
