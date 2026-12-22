import io

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from .models import Cliente

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class CargaMasivaTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('admin', password='x'))
        self.url = reverse('clientes:carga_masiva')

    def _excel(self, filas, nombre='clientes.xlsx'):
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Clientes'
        for fila in filas:
            hoja.append(fila)
        datos = io.BytesIO()
        libro.save(datos)
        return SimpleUploadedFile(nombre, datos.getvalue(), content_type=XLSX)

    def _subir(self, archivo):
        return self.client.post(self.url, {'archivo': archivo})

    def test_descarga_plantilla(self):
        resp = self.client.get(reverse('clientes:plantilla_clientes'))
        self.assertEqual(resp['Content-Type'], XLSX)
        libro = load_workbook(io.BytesIO(resp.content))
        self.assertEqual(libro.sheetnames, ['Clientes', 'Instrucciones'])
        encabezados = [c.value for c in libro['Clientes'][1]]
        self.assertEqual(encabezados, ['Nombre', 'Apellido', 'Correo', 'Teléfono', 'Viajero frecuente',
                                       'No deseado', 'Motivo no deseado'])

    def test_la_plantilla_llena_se_importa(self):
        # Se llena la plantilla tal cual se descarga, como lo haría un cliente
        resp = self.client.get(reverse('clientes:plantilla_clientes'))
        libro = load_workbook(io.BytesIO(resp.content))
        libro['Clientes'].append(['Juan', 'García', 'juan@x.com', '55 1234 5678', 'Sí'])
        datos = io.BytesIO()
        libro.save(datos)
        resp = self._subir(SimpleUploadedFile('llena.xlsx', datos.getvalue(), content_type=XLSX))
        self.assertEqual(resp.context['creados'], 1)
        juan = Cliente.objects.get()
        self.assertEqual((juan.nombre, juan.apellido, juan.telefono), ('Juan', 'García', '55 1234 5678'))
        self.assertTrue(juan.viajero_frecuente)

    def test_excel_con_numeros_y_filas_vacias(self):
        archivo = self._excel([
            ['Nombre', 'Apellido', 'Correo', 'Teléfono', 'Viajero frecuente'],
            ['María López', None, 'maria@x.com', 5512345678, 'No'],
            [None, None, None, None, None],
            ['Pedro', 'Ruiz', None, None, None],
        ])
        resp = self._subir(archivo)
        self.assertEqual(resp.context['creados'], 2)
        self.assertEqual(resp.context['errores'], 0)
        maria = Cliente.objects.get(email='maria@x.com')
        self.assertEqual((maria.nombre, maria.apellido), ('María', 'López'))
        self.assertEqual(maria.telefono, '5512345678')
        self.assertFalse(maria.viajero_frecuente)

    def test_no_deseados(self):
        archivo = self._excel([
            ['Nombre', 'Apellido', 'No deseado', 'Motivo no deseado'],
            ['Luis', 'Mora', 'Sí', 'No pagó su último viaje'],
            ['Eva', 'Sol', 'No', 'Este motivo se ignora'],
            ['Iván', 'Paz', None, None],
        ])
        resp = self._subir(archivo)
        self.assertEqual(resp.context['creados'], 3)
        luis, eva, ivan = (Cliente.objects.get(nombre=n) for n in ('Luis', 'Eva', 'Iván'))
        self.assertTrue(luis.no_deseado)
        self.assertEqual(luis.motivo_no_deseado, 'No pagó su último viaje')
        self.assertFalse(eva.no_deseado)
        self.assertEqual(eva.motivo_no_deseado, '')
        self.assertFalse(ivan.no_deseado)
        self.assertContains(resp, 'Marcado como no deseado')

    def test_correo_repetido_se_omite(self):
        Cliente.objects.create(nombre='Ana', apellido='Pérez', email='ana@x.com', telefono='1')
        resp = self._subir(self._excel([['Nombre', 'Correo', 'Teléfono'], ['Otra Ana', 'ANA@x.com', '2']]))
        self.assertEqual(resp.context['omitidos'], 1)
        self.assertEqual(Cliente.objects.get().telefono, '1')

    def test_sin_columna_nombre(self):
        resp = self._subir(self._excel([['Correo'], ['a@x.com']]))
        self.assertIsNone(resp.context.get('resultados'))
        self.assertFalse(Cliente.objects.exists())

    def test_archivo_que_no_es_excel(self):
        resp = self._subir(SimpleUploadedFile('roto.xlsx', b'esto no es excel', content_type=XLSX))
        self.assertIsNone(resp.context.get('resultados'))
        self.assertContains(resp, 'No se pudo leer el archivo de Excel')

    def test_csv_sigue_funcionando(self):
        csv = 'nombre,apellido,correo,telefono,viajero_frecuente\nJuan,García,juan@x.com,555,si\n'
        resp = self._subir(SimpleUploadedFile('c.csv', csv.encode('utf-8'), content_type='text/csv'))
        self.assertEqual(resp.context['creados'], 1)
        self.assertTrue(Cliente.objects.get().viajero_frecuente)
