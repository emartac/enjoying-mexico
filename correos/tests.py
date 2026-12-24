from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from clientes.models import Cliente

from .envio import destinatarios, token_baja
from .models import Campania, Envio


def cliente(nombre, email, **marcas):
    return Cliente.objects.create(nombre=nombre, apellido='Prueba', email=email, **marcas)


class DestinatariosTests(TestCase):
    def setUp(self):
        self.ana = cliente('Ana', 'ana@x.com')
        self.beto = cliente('Beto', 'beto@x.com', viajero_frecuente=True)
        self.caro = cliente('Caro', 'caro@x.com', es_tingo=True)
        self.dani = cliente('Dani', 'dani@x.com', no_deseado=True)
        self.eva = cliente('Eva', None)  # sin correo
        self.fer = cliente('Fer', 'fer@x.com', recibe_publicidad=False)  # se dio de baja
        self.gabi = cliente('Gabi', 'gabi@x.com', viajero_frecuente=True, es_tingo=True)

    def nombres(self, **filtros):
        return sorted(c.nombre for c in destinatarios(**filtros))

    def test_todos_sin_no_deseados_ni_sin_correo_ni_dados_de_baja(self):
        self.assertEqual(self.nombres(), ['Ana', 'Beto', 'Caro', 'Gabi'])
        self.assertEqual(self.nombres(quitar_no_deseados=False), ['Ana', 'Beto', 'Caro', 'Dani', 'Gabi'])

    def test_solo_frecuentes_y_grupos(self):
        self.assertEqual(self.nombres(solo_frecuentes=True), ['Beto', 'Gabi'])
        self.assertEqual(self.nombres(grupo='tingo'), ['Caro', 'Gabi'])
        self.assertEqual(self.nombres(solo_frecuentes=True, grupo='tingo'), ['Gabi'])

    def test_solo_enjoying_quita_a_los_de_tingo(self):
        self.assertEqual(self.nombres(grupo='enjoying'), ['Ana', 'Beto'])
        self.assertEqual(self.nombres(grupo='enjoying', solo_frecuentes=True), ['Beto'])
        self.assertEqual(self.nombres(grupo='enjoying', quitar_no_deseados=False), ['Ana', 'Beto', 'Dani'])


class CorreosMasivosTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user('admin', email='yo@agencia.com', password='x', first_name='Edgar')
        self.client.force_login(self.usuario)
        self.ana = cliente('Ana', 'ana@x.com')
        self.beto = cliente('Beto', 'beto@x.com', viajero_frecuente=True)
        self.dani = cliente('Dani', 'dani@x.com', no_deseado=True)

    def crear(self, **extra):
        datos = {'asunto': 'Promo para {nombre}', 'titulo': 'Hola {nombre}', 'mensaje': 'Hola {nombre}:\n\nNuevas salidas.',
                 'boton_texto': 'Ver tours', 'boton_url': 'https://ejemplo.com/', 'quitar_no_deseados': 'on'}
        datos.update(extra)
        resp = self.client.post(reverse('correos:nueva'), datos)
        campania = Campania.objects.latest('pk')
        self.assertRedirects(resp, reverse('correos:detalle', args=[campania.pk]))
        return campania

    def test_menu_y_pantallas_piden_sesion(self):
        resp = self.client.get(reverse('correos:lista'))
        self.assertContains(resp, 'Nuevo correo masivo')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('correos:lista')).status_code, 302)
        self.assertEqual(self.client.get(reverse('correos:nueva')).status_code, 302)

    def test_contar_destinatarios_con_filtros(self):
        url = reverse('correos:contar')
        self.assertEqual(self.client.get(url, {'quitar_no_deseados': '1'}).json()['total'], 2)
        self.assertEqual(self.client.get(url, {'quitar_no_deseados': '0'}).json()['total'], 3)
        self.assertEqual(self.client.get(url, {'solo_frecuentes': '1', 'quitar_no_deseados': '1'}).json()['total'], 1)
        cliente('Caro', 'caro@x.com', es_tingo=True)
        self.assertEqual(self.client.get(url, {'grupo': 'enjoying', 'quitar_no_deseados': '1'}).json()['total'], 2)
        self.assertEqual(self.client.get(url, {'grupo': 'tingo', 'quitar_no_deseados': '1'}).json()['total'], 1)

    def test_formulario_por_defecto_todos_y_sin_no_deseados(self):
        resp = self.client.get(reverse('correos:nueva'))
        self.assertContains(resp, 'Solo Enjoying (sin Tingo)')
        form = resp.context['form']
        self.assertEqual(form['grupo'].value(), 'todos')
        self.assertTrue(form['quitar_no_deseados'].value())
        campania = self.crear(grupo='enjoying')
        self.assertEqual(campania.grupo, 'enjoying')
        self.assertEqual(campania.filtros_texto, 'Clientes Enjoying (sin Tingo), sin no deseados')

    def test_boton_necesita_texto_y_enlace(self):
        resp = self.client.post(reverse('correos:nueva'), {'asunto': 'A', 'mensaje': 'B', 'boton_texto': 'Ver'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'escribe su texto y su enlace')

    def test_vista_previa_y_prueba(self):
        campania = self.crear()
        resp = self.client.get(reverse('correos:detalle', args=[campania.pk]))
        self.assertContains(resp, '<strong>2</strong> clientes lo recibirán', html=False)
        previa = self.client.get(reverse('correos:vista_previa', args=[campania.pk]))
        self.assertContains(previa, 'Hola Edgar')
        self.assertEqual(previa['X-Frame-Options'], 'SAMEORIGIN')

        self.client.post(reverse('correos:prueba', args=[campania.pk]), {'correo': 'yo@agencia.com'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['yo@agencia.com'])
        self.assertEqual(mail.outbox[0].subject, 'Promo para Edgar')
        Campania.objects.get(pk=campania.pk)  # la prueba no cambia el estado
        self.assertEqual(Campania.objects.get(pk=campania.pk).estado, Campania.BORRADOR)

    def test_envio_por_lotes_personalizado_y_con_baja(self):
        campania = self.crear()
        resp = self.client.post(reverse('correos:iniciar', args=[campania.pk]))
        self.assertRedirects(resp, reverse('correos:detalle', args=[campania.pk]) + '?enviar=1')
        campania.refresh_from_db()
        self.assertEqual(campania.estado, Campania.ENVIANDO)
        self.assertEqual(sorted(campania.envios.values_list('email', flat=True)), ['ana@x.com', 'beto@x.com'])
        # Ya no se puede editar
        self.assertRedirects(self.client.get(reverse('correos:editar', args=[campania.pk])),
                             reverse('correos:detalle', args=[campania.pk]))

        datos = self.client.post(reverse('correos:lote', args=[campania.pk])).json()
        self.assertTrue(datos['terminado'])
        self.assertEqual((datos['enviados'], datos['errores'], datos['pendientes']), (2, 0, 0))
        campania.refresh_from_db()
        self.assertEqual(campania.estado, Campania.TERMINADA)

        self.assertEqual(len(mail.outbox), 2)
        correo_ana = next(m for m in mail.outbox if m.to == ['ana@x.com'])
        self.assertEqual(correo_ana.subject, 'Promo para Ana')
        html = correo_ana.alternatives[0][0]
        self.assertIn('Hola Ana', html)
        self.assertIn('https://ejemplo.com/', html)
        self.assertIn('/correos/baja/', html)
        self.assertIn('/correos/baja/', correo_ana.extra_headers['List-Unsubscribe'])
        self.assertIn('Hola Ana', correo_ana.body)

    def test_un_correo_que_falla_no_detiene_a_los_demas(self):
        from unittest import mock
        campania = self.crear()
        self.client.post(reverse('correos:iniciar', args=[campania.pk]))
        original = mail.EmailMultiAlternatives.send

        def falla_con_ana(correo, *a, **k):
            if correo.to == ['ana@x.com']:
                raise Exception('Buzón lleno')
            return original(correo, *a, **k)

        with mock.patch.object(mail.EmailMultiAlternatives, 'send', falla_con_ana):
            datos = self.client.post(reverse('correos:lote', args=[campania.pk])).json()
        self.assertEqual((datos['enviados'], datos['errores']), (1, 1))
        self.assertEqual(Envio.objects.get(email='ana@x.com').error, 'Buzón lleno')
        self.assertContains(self.client.get(reverse('correos:detalle', args=[campania.pk])), 'Buzón lleno')

    def test_duplicar_y_eliminar(self):
        campania = self.crear()
        self.client.post(reverse('correos:duplicar', args=[campania.pk]))
        copia = Campania.objects.latest('pk')
        self.assertNotEqual(copia.pk, campania.pk)
        self.assertEqual((copia.asunto, copia.estado), (campania.asunto, Campania.BORRADOR))
        self.client.post(reverse('correos:eliminar', args=[copia.pk]))
        self.assertFalse(Campania.objects.filter(pk=copia.pk).exists())


class BajaTests(TestCase):
    def test_el_cliente_se_da_de_baja_con_su_enlace(self):
        ana = cliente('Ana', 'ana@x.com')
        url = reverse('correos:baja', args=[token_baja(ana.pk)])
        self.assertContains(self.client.get(url), '¿Ya no quieres recibir nuestros correos?')
        ana.refresh_from_db()
        self.assertTrue(ana.recibe_publicidad)  # solo con abrir el enlace no se da de baja
        self.assertContains(self.client.post(url), 'Listo, Ana')
        ana.refresh_from_db()
        self.assertFalse(ana.recibe_publicidad)
        self.assertNotIn(ana, destinatarios())

    def test_enlace_alterado_no_sirve(self):
        resp = self.client.get(reverse('correos:baja', args=['no-es-valido']))
        self.assertEqual(resp.status_code, 404)
        self.assertContains(resp, 'Enlace no válido', status_code=404)

    def test_desde_el_panel_se_puede_volver_a_activar(self):
        from django.contrib.auth.models import User
        ana = cliente('Ana', 'ana@x.com', recibe_publicidad=False)
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.assertContains(self.client.get(reverse('clientes:detalle', args=[ana.pk])), 'Volver a enviarle correos masivos')
        self.client.post(reverse('clientes:marcas', args=[ana.pk]), {'marca': 'recibe_publicidad', 'valor': '1'})
        ana.refresh_from_db()
        self.assertTrue(ana.recibe_publicidad)
