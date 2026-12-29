import datetime
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from clientes.models import Cliente
from hoteles.models import Habitacion, TipoHabitacion
from reservaciones.models import ClienteReservacion, Reservacion
from .models import StaffViaje, Viaje, ViajeHabitacion, ViajeHabitacionPrecio


class PreciosPorTipoTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('admin', password='x')
        self.client.force_login(self.user)
        self.doble = TipoHabitacion.objects.create(nombre='Doble', capacidad=2)
        self.triple = TipoHabitacion.objects.create(nombre='Triple', capacidad=3)

    def _datos_viaje(self, **extra):
        datos = {
            'nombre': 'Oaxaca', 'destino': 'Oaxaca',
            'fecha_salida': '2027-03-01', 'fecha_regreso': '2027-03-03',
            'capacidad_maxima': '0', 'activo': 'on',
            'abordaje-TOTAL_FORMS': '0', 'abordaje-INITIAL_FORMS': '0',
            'abordaje-MIN_NUM_FORMS': '0', 'abordaje-MAX_NUM_FORMS': '1000',
            f'precios-precio_{self.doble.pk}': '4500',
            f'precios-frecuente_{self.doble.pk}': '4200',
            f'precios-precio_{self.triple.pk}': '4000',
            f'precios-frecuente_{self.triple.pk}': '',
        }
        datos.update(extra)
        return datos

    def test_crear_viaje_guarda_precios_por_tipo(self):
        r = self.client.post(reverse('viajes:crear'), self._datos_viaje())
        self.assertEqual(r.status_code, 302)
        viaje = Viaje.objects.get()
        doble = viaje.precio_de_tipo(self.doble.pk)
        self.assertEqual(doble.precio_por_persona, Decimal('4500'))
        self.assertEqual(doble.precio_frecuente, Decimal('4200'))
        self.assertIsNone(viaje.precio_de_tipo(self.triple.pk).precio_frecuente)

    def test_frecuente_sin_precio_normal_es_error(self):
        datos = self._datos_viaje(**{f'precios-precio_{self.doble.pk}': ''})
        r = self.client.post(reverse('viajes:crear'), datos)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Viaje.objects.exists())
        self.assertContains(r, 'el frecuente solo no basta')

    def test_viaje_de_un_dia_ignora_precios_por_tipo(self):
        datos = self._datos_viaje(fecha_regreso='2027-03-01', precio_por_persona='900')
        r = self.client.post(reverse('viajes:crear'), datos)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(ViajeHabitacionPrecio.objects.exists())

    def test_editar_borra_precio_vacio_y_exige_precio_si_hay_habitaciones(self):
        self.client.post(reverse('viajes:crear'), self._datos_viaje())
        viaje = Viaje.objects.get()
        url = reverse('viajes:editar', args=[viaje.pk])
        # Quitar el precio de Triple (no tiene habitaciones): se borra
        r = self.client.post(url, self._datos_viaje(**{f'precios-precio_{self.triple.pk}': ''}))
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(viaje.precio_de_tipo(self.triple.pk))
        # Con una habitación Doble asignada, no se puede dejar Doble sin precio
        hab = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.doble, numero='101')
        ViajeHabitacion.objects.create(viaje=viaje, habitacion=hab)
        r = self.client.post(url, self._datos_viaje(**{
            f'precios-precio_{self.doble.pk}': '', f'precios-frecuente_{self.doble.pk}': ''}))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'escribe su precio')

    def test_agregar_habitacion_sin_precio(self):
        self.client.post(reverse('viajes:crear'), self._datos_viaje())
        viaje = Viaje.objects.get()
        r = self.client.post(reverse('viajes:habitacion_agregar_ajax', args=[viaje.pk]), {
            'modo': 'nueva', 'nombre_hotel': 'Mesón', 'tipo': self.doble.pk,
            'numero': '101', 'num_camas': '2'})
        self.assertTrue(r.json()['ok'])
        self.assertEqual(r.json()['precio'], [4500.0, 4200.0])
        r = self.client.get(reverse('viajes:detalle', args=[viaje.pk]))
        self.assertContains(r, '4500')

    def test_reservacion_en_viaje_de_varios_dias_sin_habitaciones_avisa(self):
        from reservaciones.forms import ReservacionForm
        self.client.post(reverse('viajes:crear'), self._datos_viaje())
        viaje = Viaje.objects.get()
        self.assertEqual(viaje.duracion_texto, '3 días / 2 noches')  # del 1 al 3 de marzo
        r = self.client.get(reverse('reservaciones:crear') + f'?viaje={viaje.pk}')
        self.assertContains(r, 'Este viaje de 3 días aún no tiene habitaciones')
        self.assertNotContains(r, 'Sin habitación (viaje de un día)')
        form = ReservacionForm({'viaje': viaje.pk, 'estado': 'pendiente'}, viaje_id=viaje.pk)
        self.assertFalse(form.is_valid())
        self.assertIn('habitacion', form.errors)

    def test_registrar_habitacion_desde_reservacion(self):
        # Viaje sin precio para Triple: la reservación debe exigirlo y guardarlo
        self.client.post(reverse('viajes:crear'), self._datos_viaje(**{
            f'precios-precio_{self.triple.pk}': ''}))
        viaje = Viaje.objects.get()
        r = self.client.get(reverse('reservaciones:crear') + f'?viaje={viaje.pk}')
        self.assertContains(r, 'Registrar habitación')
        self.assertContains(r, 'modalNuevaHabitacion')
        url = reverse('viajes:habitacion_agregar_ajax', args=[viaje.pk])
        datos = {'modo': 'nueva', 'nombre_hotel': 'Mesón', 'tipo': self.triple.pk,
                 'numero': '201', 'num_camas': '3', 'exigir_precio': '1'}
        r = self.client.post(url, datos)
        self.assertEqual(r.status_code, 400)
        self.assertIn('precio_tipo', r.json()['errors'])
        self.assertFalse(Habitacion.objects.exists())  # no se creó a medias
        r = self.client.post(url, {**datos, 'precio_tipo': '4000', 'frecuente_tipo': '3700'})
        self.assertEqual(r.json()['precio'], [4000.0, 3700.0])
        self.assertEqual(viaje.precio_de_tipo(self.triple.pk).precio_por_persona, Decimal('4000'))
        # Ya aparece para elegir en la reservación
        r = self.client.get(reverse('reservaciones:crear') + f'?viaje={viaje.pk}')
        self.assertContains(r, 'Hab. 201')
        self.assertNotContains(r, 'aún no tiene habitaciones')
        # Agregar otra vez la misma habitación da un error claro
        hab = Habitacion.objects.get()
        r = self.client.post(url, {'modo': 'existente', 'habitacion_id': hab.pk})
        self.assertIn('ya está en este viaje', r.json()['errors']['habitacion_id'])

    def test_reservacion_en_viaje_de_un_dia_no_pide_habitacion(self):
        from reservaciones.forms import ReservacionForm
        datos = self._datos_viaje(fecha_regreso='2027-03-01', precio_por_persona='900')
        self.client.post(reverse('viajes:crear'), datos)
        viaje = Viaje.objects.get()
        form = ReservacionForm({'viaje': viaje.pk, 'estado': 'pendiente'}, viaje_id=viaje.pk)
        self.assertTrue(form.is_valid(), form.errors)
        r = self.client.get(reverse('reservaciones:crear') + f'?viaje={viaje.pk}')
        self.assertNotContains(r, 'modalNuevaHabitacion')
        self.assertContains(r, 'Sin habitación (viaje de un día)')

    def test_costo_de_reservacion_usa_precio_del_tipo(self):
        self.client.post(reverse('viajes:crear'), self._datos_viaje())
        viaje = Viaje.objects.get()
        hab = Habitacion.objects.create(nombre_hotel='Mesón', tipo=self.doble, numero='101')
        ViajeHabitacion.objects.create(viaje=viaje, habitacion=hab)
        a = Cliente.objects.create(nombre='Ana', apellido='Pérez', email='a@x.com', telefono='1')
        b = Cliente.objects.create(nombre='Beto', apellido='Ruiz', email='b@x.com', telefono='2')
        res = Reservacion.objects.create(
            viaje=viaje, habitacion=hab,
            fecha_checkin=viaje.fecha_salida, fecha_checkout=viaje.fecha_regreso)
        ClienteReservacion.objects.create(reservacion=res, cliente=a, es_titular=True)
        ClienteReservacion.objects.create(reservacion=res, cliente=b)
        self.assertEqual(res.costo_habitacion, Decimal('9000'))
        # Cada viajero frecuente paga su precio frecuente; los demás el normal
        a.viajero_frecuente = True
        a.save()
        self.assertEqual(res.costo_habitacion, Decimal('8700'))
        # El formulario de reservación muestra el precio junto a la habitación
        r = self.client.get(reverse('reservaciones:crear') + f'?viaje={viaje.pk}')
        self.assertContains(r, '$4,500.00 p/p')


class ListaViajerosTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.doble = TipoHabitacion.objects.create(nombre='Doble', capacidad=4)
        self.sencilla = TipoHabitacion.objects.create(nombre='Sencilla', capacidad=2)
        self.viaje = self._viaje(datetime.date(2026, 1, 30), datetime.date(2026, 2, 2))
        self.d1, self.s1, self.s2 = (
            Habitacion.objects.create(nombre_hotel='Hotel', tipo=t, numero=n)
            for t, n in ((self.doble, '1'), (self.sencilla, '1'), (self.sencilla, '2')))
        for h in (self.d1, self.s1, self.s2):
            ViajeHabitacion.objects.create(viaje=self.viaje, habitacion=h)

    def _viaje(self, salida, regreso):
        return Viaje.objects.create(nombre='Huasteca', destino='Huasteca Potosina',
                                    fecha_salida=salida, fecha_regreso=regreso)

    def _reservar(self, viaje, habitacion, *nombres, estado='confirmada'):
        res = Reservacion.objects.create(viaje=viaje, habitacion=habitacion, estado=estado,
                                         fecha_checkin=viaje.fecha_salida, fecha_checkout=viaje.fecha_regreso)
        for i, n in enumerate(nombres):
            c = Cliente.objects.create(nombre=n, apellido='X', telefono='55' if i == 0 else '')
            ClienteReservacion.objects.create(reservacion=res, cliente=c, es_titular=i == 0)
        return res

    def _resumen(self, viaje):
        from .lista_viajeros import grupos_de_viajeros
        return [(g['etiqueta'], [(f['numero'], f['nombre'], f['telefono']) for f in g['filas']])
                for g in grupos_de_viajeros(viaje)]

    def test_agrupa_por_habitacion_y_numera_corrido(self):
        self._reservar(self.viaje, self.s1, 'Ana')
        self._reservar(self.viaje, self.d1, 'Beto', 'Caro')
        self._reservar(self.viaje, self.s1, 'Dani')  # comparte la Sencilla 1
        self._reservar(self.viaje, self.s2, 'Eva', estado='cancelada')
        StaffViaje.objects.create(viaje=self.viaje, puesto='coordinador', habitacion=self.d1)
        StaffViaje.objects.create(viaje=self.viaje, puesto='operador', nombre='Luis', habitacion=self.s2)
        self.assertEqual(
            self._resumen(self.viaje),
            [('Sencilla 1', [('1', 'Ana X', '55'), ('2', 'Dani X', '55')]),
             ('Doble 1', [('3', 'Beto X', '55'), ('4', 'Caro X', ''), ('', 'COORDINADOR(A)', '')]),
             ('Sencilla 2', [('', 'OPERADOR: Luis', '')])])

    def test_viaje_de_un_dia_agrupa_por_reservacion(self):
        dia = self._viaje(datetime.date(2026, 5, 1), datetime.date(2026, 5, 1))
        res = self._reservar(dia, None, 'Ana', 'Beto')
        self.assertEqual(self._resumen(dia), [(res.codigo, [('1', 'Ana X', '55'), ('2', 'Beto X', '')])])

    def test_codigo_sugerido(self):
        from .lista_viajeros import codigo_sugerido
        otro = self._viaje(datetime.date(2026, 6, 1), datetime.date(2026, 6, 3))
        self.assertEqual(codigo_sugerido(self.viaje), 'HP261')
        self.assertEqual(codigo_sugerido(otro), 'HP262')

    def test_pdf_y_boton(self):
        url = reverse('viajes:lista_viajeros', args=[self.viaje.pk])
        self.assertTrue(self.client.get(url).content.startswith(b'%PDF'))  # sin viajeros
        self._reservar(self.viaje, self.d1, *[f'Viajero{i}' for i in range(70)])
        r = self.client.get(url, {'codigo': 'HP261'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF'))
        html = self.client.get(reverse('viajes:detalle', args=[self.viaje.pk])).content.decode()
        self.assertIn('modalListaViajeros', html)
        self.assertIn('value="HP261"', html)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def _guardar_staff(self, **datos):
        return self.client.post(reverse('viajes:staff_guardar', args=[self.viaje.pk]), datos, follow=True)

    def test_staff_se_guarda_y_aparece_en_habitaciones(self):
        self._guardar_staff(coordinador_hab=self.s1.pk, coordinador='Daniel', operador_hab=self.s1.pk, operador='Noé')
        self.assertEqual({(x.puesto, x.nombre, x.habitacion_id) for x in self.viaje.staff.all()},
                         {('coordinador', 'Daniel', self.s1.pk), ('operador', 'Noé', self.s1.pk)})
        ctx = self.client.get(reverse('viajes:habitaciones', args=[self.viaje.pk]))
        self.assertContains(ctx, 'Daniel')
        tarjeta = next(h for h in ctx.context['habitaciones'] if h['habitacion'] == self.s1)
        self.assertTrue(tarjeta['llena'])
        html = self.client.get(reverse('viajes:detalle', args=[self.viaje.pk])).content.decode()
        self.assertIn('Habitación Staff', html)
        self.assertIn('value="Noé"', html)
        # "No asignado" lo quita
        self._guardar_staff(coordinador_hab='', operador_hab='sin', operador='Noé')
        self.assertEqual([(x.puesto, x.habitacion) for x in self.viaje.staff.all()], [('operador', None)])

    def test_staff_ocupa_lugar_para_las_reservaciones(self):
        from reservaciones.forms import ReservacionForm
        cupo = self.viaje.cupo_por_habitaciones
        self._guardar_staff(coordinador_hab=self.s1.pk, operador_hab=self.s1.pk)
        self.assertEqual(self.viaje.cupo_por_habitaciones, cupo - 2)
        form = ReservacionForm({'viaje': self.viaje.pk, 'habitacion': self.s1.pk, 'estado': 'pendiente'},
                               viaje_id=self.viaje.pk)
        self.assertFalse(form.is_valid())
        self.assertIn('ya está llena', str(form.errors['habitacion']))
        d = self.client.get(reverse('reservaciones:opciones_viaje'), {'viaje': self.viaje.pk}).json()
        self.assertNotIn(self.s1.pk, [h['id'] for h in d['habitaciones']])

    def test_staff_no_cabe_en_habitacion_con_viajeros(self):
        self._reservar(self.viaje, self.s1, 'Ana')
        r = self._guardar_staff(coordinador_hab=self.s1.pk, operador_hab=self.s1.pk)
        self.assertContains(r, 'solo tiene 1 lugar(es) libre(s)')
        self.assertFalse(self.viaje.staff.exists())

    def test_quitar_habitacion_deja_al_staff_sin_habitacion(self):
        self._guardar_staff(coordinador_hab=self.s2.pk, coordinador='Daniel')
        vh = self.viaje.viaje_habitaciones.get(habitacion=self.s2)
        r = self.client.post(reverse('viajes:habitacion_quitar', args=[self.viaje.pk, vh.pk]), follow=True)
        self.assertContains(r, 'Se quedó sin habitación: Coordinador(a): Daniel')
        self.assertIsNone(self.viaje.staff.get().habitacion)

    def test_cambiar_habitacion_del_viaje_mueve_al_staff(self):
        self._guardar_staff(coordinador_hab=self.s2.pk)
        nueva = Habitacion.objects.create(nombre_hotel='Hotel', tipo=self.sencilla, numero='9')
        vh = self.viaje.viaje_habitaciones.get(habitacion=self.s2)
        self.client.post(reverse('viajes:habitacion_editar', args=[self.viaje.pk, vh.pk]), {'habitacion': nueva.pk})
        self.assertEqual(self.viaje.staff.get().habitacion, nueva)
        # Una habitación que ya está en el viaje no se puede elegir dos veces
        r = self.client.post(reverse('viajes:habitacion_editar', args=[self.viaje.pk, vh.pk]), {'habitacion': self.d1.pk})
        self.assertEqual(r.status_code, 200)
        self.assertIn('habitacion', r.context['form'].errors)


class HospedajeTests(TestCase):
    """Viajes que salen de noche: menos noches de hotel que de viaje."""
    setUp = PreciosPorTipoTests.setUp
    _datos_viaje = PreciosPorTipoTests._datos_viaje

    def _crear(self, **extra):
        r = self.client.post(reverse('viajes:crear'), self._datos_viaje(**extra))
        return r, Viaje.objects.first()

    def test_sin_capturar_usa_las_fechas_del_viaje(self):
        _, viaje = self._crear()
        self.assertEqual(viaje.duracion_texto, '3 días / 2 noches')
        self.assertEqual((viaje.checkin, viaje.checkout), (viaje.fecha_salida, viaje.fecha_regreso))

    def test_salida_nocturna_descuenta_la_noche_en_carretera(self):
        _, viaje = self._crear(noches_hotel='1')
        self.assertEqual(viaje.duracion_texto, '3 días / 1 noche')
        self.assertEqual((str(viaje.checkin), str(viaje.checkout)), ('2027-03-02', '2027-03-03'))

    def test_todas_las_noches_se_guarda_vacio(self):
        _, viaje = self._crear(noches_hotel='2')
        self.assertIsNone(viaje.noches_hotel)

    def test_noches_fuera_de_rango(self):
        for noches in ('0', '3'):
            r, viaje = self._crear(noches_hotel=noches)
            self.assertEqual(r.status_code, 200, noches)
            self.assertContains(r, 'Debe ser de 1 a 2')
            self.assertIsNone(viaje)

    def test_corregir_el_viaje_actualiza_reservaciones_y_correo(self):
        from django.core import mail
        _, viaje = self._crear()
        hab = Habitacion.objects.create(nombre_hotel='Hotel', tipo=self.doble, numero='1')
        ViajeHabitacion.objects.create(viaje=viaje, habitacion=hab)
        ana = Cliente.objects.create(nombre='Ana', apellido='P', email='a@x.com', telefono='1')
        self.client.post(reverse('reservaciones:crear'), {
            'viaje': viaje.pk, 'habitacion': hab.pk, 'estado': 'confirmada', 'clientes': ana.pk, 'titular': ana.pk})
        res = Reservacion.objects.get()
        self.assertEqual(res.noches, 2)
        self.client.post(reverse('viajes:editar', args=[viaje.pk]), self._datos_viaje(noches_hotel='1'))
        res.refresh_from_db()
        self.assertEqual((str(res.fecha_checkin), res.noches), ('2027-03-02', 1))
        self.client.post(reverse('reservaciones:enviar_email', args=[res.pk]))
        cuerpo = mail.outbox[-1].body
        self.assertIn('Check-in</td><td>02/03/2027', cuerpo)
        self.assertIn('Noches</td><td>1</td>', cuerpo)
        self.assertContains(self.client.get(reverse('viajes:detalle', args=[viaje.pk])), '02/03/2027 al 03/03/2027')


class CamionetasTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.viaje = Viaje.objects.create(nombre='Atlixco', destino='Atlixco',
                                          fecha_salida=datetime.date(2027, 3, 6), fecha_regreso=datetime.date(2027, 3, 6))
        self.c1 = self.viaje.camionetas.get()
        self.url = reverse('viajes:camionetas_accion', args=[self.viaje.pk])

    def _reservar(self, *nombres, estado='confirmada', viaje=None):
        viaje = viaje or self.viaje
        res = Reservacion.objects.create(viaje=viaje, estado=estado,
                                         fecha_checkin=viaje.fecha_salida, fecha_checkout=viaje.fecha_regreso)
        for i, n in enumerate(nombres):
            c = Cliente.objects.create(nombre=n, apellido='X')
            ClienteReservacion.objects.create(reservacion=res, cliente=c, es_titular=i == 0)
        return res

    def _otra(self, **datos):
        from .models import Camioneta
        return Camioneta.objects.create(viaje=self.viaje, nombre=datos.pop('nombre', 'Camioneta 2'), orden=2, **datos)

    def _accion(self, **datos):
        r = self.client.post(self.url, datos)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def _camioneta_de(self, nombre):
        return ClienteReservacion.objects.get(cliente__nombre=nombre).camioneta

    def test_todo_viaje_nace_con_camioneta_1_y_los_viajeros_entran_solos(self):
        self.assertEqual((self.c1.nombre, self.c1.asientos), ('Camioneta 1', 0))
        self._reservar('Ana', 'Beto')
        self.assertEqual((self._camioneta_de('Ana'), self._camioneta_de('Beto')), (self.c1, self.c1))

    def test_si_se_llena_pasa_a_la_siguiente_sin_separar_familias(self):
        from .camionetas import sin_asignar
        self.c1.asientos = 2
        self.c1.save()
        c2 = self._otra()
        self._reservar('Ana', 'Beto')
        self._reservar('Caro', 'Dani')   # la 1 ya está llena
        self.assertEqual([self._camioneta_de(n) for n in ('Ana', 'Beto', 'Caro', 'Dani')], [self.c1, self.c1, c2, c2])
        self._reservar('Eva', estado='cancelada')
        c2.asientos = 2
        c2.save()
        self._reservar('Fer')            # ya no cabe en ninguna
        self.assertIsNone(self._camioneta_de('Fer'))
        self.assertEqual(sin_asignar(self.viaje), 1)
        detalle = self.client.get(reverse('viajes:detalle', args=[self.viaje.pk]))
        self.assertContains(detalle, 'title="Viajeros sin camioneta asignada">1</span>')
        self._accion(accion='repartir')
        self.assertIsNotNone(self._camioneta_de('Fer'))

    def test_agregar_editar_y_eliminar_camionetas(self):
        datos = self._accion(accion='agregar', nombre='', asientos='19', coordinador='Rosa', operador='Luis')
        c2 = self.viaje.camionetas.last()
        self.assertEqual(datos['camionetas'][1], {'id': c2.pk, 'nombre': 'Camioneta 2', 'asientos': 19,
                                                  'coordinador': 'Rosa', 'operador': 'Luis'})
        self._accion(accion='editar', camioneta=c2.pk, nombre='Sprinter', asientos='', coordinador='', operador='Juan')
        c2.refresh_from_db()
        self.assertEqual((c2.nombre, c2.asientos, c2.coordinador, c2.operador), ('Sprinter', 0, '', 'Juan'))
        self._reservar('Ana')
        self._accion(accion='mover', camioneta=c2.pk, viajeros=[ClienteReservacion.objects.get().pk])
        datos = self._accion(accion='eliminar', camioneta=c2.pk)
        self.assertEqual([c['nombre'] for c in datos['camionetas']], ['Camioneta 1'])
        self.assertEqual(self._camioneta_de('Ana'), self.c1)  # regresa a la que queda
        # La última no se puede eliminar
        r = self.client.post(self.url, {'accion': 'eliminar', 'camioneta': self.c1.pk})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(self.viaje.camionetas.exists())

    def test_mover_una_persona_o_toda_la_reservacion(self):
        c2 = self._otra()
        res = self._reservar('Ana', 'Beto')
        ids = list(res.clientes_reservacion.values_list('pk', flat=True))
        self._accion(accion='mover', camioneta=c2.pk, viajeros=ids)
        self.assertEqual((self._camioneta_de('Ana'), self._camioneta_de('Beto')), (c2, c2))
        datos = self._accion(accion='mover', camioneta=self.c1.pk, viajeros=[ids[1]])
        self.assertEqual((self._camioneta_de('Ana'), self._camioneta_de('Beto')), (c2, self.c1))
        self.assertEqual({v['nombre']: v['camioneta'] for v in datos['viajeros']}, {'Ana X': c2.pk, 'Beto X': self.c1.pk})

    def test_no_mueve_viajeros_de_otro_viaje_ni_a_camionetas_ajenas(self):
        otro = Viaje.objects.create(nombre='Otro', destino='Otro',
                                    fecha_salida=datetime.date(2027, 4, 1), fecha_regreso=datetime.date(2027, 4, 1))
        ajena = otro.camionetas.get()
        self._reservar('Zoe', viaje=otro)
        self._accion(accion='mover', camioneta=self.c1.pk, viajeros=[ClienteReservacion.objects.get().pk])
        self.assertEqual(self._camioneta_de('Zoe'), ajena)
        r = self.client.post(self.url, {'accion': 'mover', 'camioneta': ajena.pk, 'viajeros': []})
        self.assertEqual(r.status_code, 400)

    def test_pagina_de_camionetas(self):
        self._reservar('Ana', 'Beto')
        detalle = self.client.get(reverse('viajes:detalle', args=[self.viaje.pk]))
        self.assertContains(detalle, reverse('viajes:camionetas', args=[self.viaje.pk]))
        self.assertNotContains(detalle, 'title="Viajeros sin camioneta asignada"')  # todos van en la 1
        r = self.client.get(reverse('viajes:camionetas', args=[self.viaje.pk]))
        self.assertContains(r, 'Sortable.min.js')
        self.assertEqual([v['camioneta'] for v in r.context['tablero']['viajeros']], [self.c1.pk, self.c1.pk])
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {'accion': 'repartir'}).status_code, 302)

    def test_lista_de_viajeros_por_camioneta(self):
        from .lista_viajeros import grupos_de_viajeros
        detalle = reverse('viajes:detalle', args=[self.viaje.pk])
        # Con una sola camioneta se imprime la lista de todo el viaje, sin elegir
        self.assertNotContains(self.client.get(detalle), 'id="lv-camioneta"')
        self.c1.operador, self.c1.coordinador = 'Luis', 'Paty'
        self.c1.save()
        c2 = self._otra()
        self._reservar('Ana')
        self._reservar('Beto')
        StaffViaje.objects.create(viaje=self.viaje, puesto='coordinador', nombre='Rosa')
        ClienteReservacion.objects.filter(cliente__nombre='Beto').update(camioneta=c2)
        nombres = lambda grupos: [f['nombre'] for g in grupos for f in g['filas']]
        # Cada camioneta cierra con su coordinador y operador; el staff general va en la de todo el viaje
        self.assertEqual(nombres(grupos_de_viajeros(self.viaje, self.c1)), ['Ana X', 'COORDINADOR(A): Paty', 'OPERADOR: Luis'])
        self.assertEqual(nombres(grupos_de_viajeros(self.viaje, c2)), ['Beto X'])
        self.assertEqual(nombres(grupos_de_viajeros(self.viaje)), ['Ana X', 'Beto X', 'COORDINADOR(A): Rosa'])
        r = self.client.get(reverse('viajes:lista_viajeros', args=[self.viaje.pk]), {'camioneta': self.c1.pk})
        self.assertTrue(r.content.startswith(b'%PDF'))
        html = self.client.get(detalle).content.decode()
        # Con dos, la camioneta 1 es la opción que sale primero; "Todo el viaje" va al final
        self.assertLess(html.index('>Camioneta 1 (Luis)</option>'), html.index('>Todo el viaje</option>'))

    def test_cambiar_de_viaje_pasa_a_la_camioneta_del_nuevo(self):
        res = self._reservar('Ana')
        res.save()
        self.assertEqual(self._camioneta_de('Ana'), self.c1)
        otro = Viaje.objects.create(nombre='Otro', destino='Otro', fecha_salida=datetime.date(2027, 4, 1),
                                    fecha_regreso=datetime.date(2027, 4, 1))
        res.viaje = otro
        res.save()
        self.assertEqual(self._camioneta_de('Ana'), otro.camionetas.get())
