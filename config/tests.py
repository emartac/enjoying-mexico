import datetime
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from clientes.models import Cliente
from hoteles.models import Habitacion, TipoHabitacion
from reservaciones.models import ClienteReservacion, Pago, Reservacion
from viajes.models import Viaje, ViajeHabitacion

from .seguridad import LIMITE_USUARIO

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


CACHES_PRUEBA = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'default'},
    'login': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'login'},
}


@override_settings(CACHES=CACHES_PRUEBA)
class LimiteIntentosLoginTests(TestCase):
    def setUp(self):
        from django.core.cache import caches
        caches['login'].clear()
        self.user = User.objects.create_user('ana', password='clave-correcta-123', is_staff=True,
                                             is_superuser=True)

    def _entrar(self, url, password):
        return self.client.post(url, {'username': 'ana', 'password': password})

    def test_se_bloquea_tras_varios_fallos_aunque_luego_pongan_la_correcta(self):
        for _ in range(LIMITE_USUARIO):
            r = self._entrar('/login/', 'mala')
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'Usuario o contraseña incorrectos')
        r = self._entrar('/login/', 'clave-correcta-123')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Demasiados intentos fallidos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_entrar_bien_reinicia_la_cuenta(self):
        for _ in range(LIMITE_USUARIO - 1):
            self._entrar('/login/', 'mala')
        r = self._entrar('/login/', 'clave-correcta-123')
        self.assertRedirects(r, '/panel/', fetch_redirect_response=False)
        self.client.logout()
        for _ in range(LIMITE_USUARIO - 1):
            self._entrar('/login/', 'mala')
        r = self._entrar('/login/', 'clave-correcta-123')
        self.assertEqual(r.status_code, 302)

    def test_el_admin_tambien_tiene_limite(self):
        for _ in range(LIMITE_USUARIO):
            self._entrar('/admin/login/', 'mala')
        r = self._entrar('/admin/login/', 'clave-correcta-123')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Demasiados intentos fallidos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_el_bloqueo_tambien_cuenta_entre_panel_y_admin(self):
        for _ in range(LIMITE_USUARIO):
            self._entrar('/admin/login/', 'mala')
        r = self._entrar('/login/', 'clave-correcta-123')
        self.assertContains(r, 'Demasiados intentos fallidos')


class SitioPublicoRutasTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        base = Path(self.tmp.name)
        (base / 'sitio').mkdir()
        (base / 'sitio' / 'hola.txt').write_text('hola')
        (base / 'sitio' / '.secreto').write_text('no')
        (base / 'sitio_hermano').mkdir()
        (base / 'sitio_hermano' / 'privado.txt').write_text('privado')
        self.ajuste = override_settings(STATIC_SITE_ROOT=str(base / 'sitio'))
        self.ajuste.enable()

    def tearDown(self):
        self.ajuste.disable()
        self.tmp.cleanup()

    def test_sirve_archivos_de_la_carpeta(self):
        r = self.client.get('/hola.txt')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), b'hola')
        r.close()

    def test_el_navegador_guarda_los_archivos(self):
        r = self.client.get('/hola.txt')
        r.close()  # suelta el archivo para poder borrar la carpeta temporal
        self.assertEqual(r['Cache-Control'], 'public, max-age=86400')
        # Si no cambió desde la última vez, no se vuelve a mandar
        r2 = self.client.get('/hola.txt', HTTP_IF_MODIFIED_SINCE=r['Last-Modified'])
        self.assertEqual(r2.status_code, 304)

    def test_no_sirve_archivos_ocultos_ni_fuera_de_la_carpeta(self):
        for ruta in ['/.secreto', '/../sitio_hermano/privado.txt', '/%2e%2e/sitio_hermano/privado.txt']:
            with self.subTest(ruta=ruta):
                self.assertEqual(self.client.get(ruta).status_code, 404)


class PaginaErrorTests(TestCase):
    def test_pagina_404_con_estilo_del_sitio(self):
        r = self.client.get('/no-existe-esta-imagen.png')
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, 'No encontramos esta página', status_code=404)
        self.assertContains(r, 'Ver nuestros tours', status_code=404)
