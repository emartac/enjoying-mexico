import csv
import io
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy
from django.contrib import messages
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from .models import Cliente
from .forms import ClienteForm


class ClienteListView(LoginRequiredMixin, ListView):
    model = Cliente
    template_name = 'clientes/lista.html'
    context_object_name = 'clientes'
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get('q', '').strip()
        for palabra in q.split():
            qs = qs.filter(
                Q(nombre__icontains=palabra) | Q(apellido__icontains=palabra) |
                Q(telefono__icontains=palabra) | Q(email__icontains=palabra) |
                Q(numero_documento__icontains=palabra)
            )
        marca = self.request.GET.get('marca', '')
        if marca == 'tingo':
            qs = qs.filter(es_tingo=True)
        elif marca == 'no_deseado':
            qs = qs.filter(no_deseado=True)
        elif marca == 'frecuente':
            qs = qs.filter(viajero_frecuente=True)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['q'] = self.request.GET.get('q', '')
        ctx['marca'] = self.request.GET.get('marca', '')
        return ctx


class ClienteDetailView(LoginRequiredMixin, DetailView):
    model = Cliente
    template_name = 'clientes/detalle.html'
    context_object_name = 'cliente'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['reservaciones'] = self.object.reservacion_set.select_related('viaje', 'habitacion__tipo').order_by('-creado')
        # Para la ventana "Nueva reservación" de este cliente
        import datetime
        from viajes.models import Viaje
        ctx['viajes_para_reservar'] = (Viaje.objects.filter(activo=True, fecha_regreso__gte=datetime.date.today())
                                       .order_by('fecha_salida'))
        return ctx


class ClienteCreateView(LoginRequiredMixin, CreateView):
    model = Cliente
    form_class = ClienteForm
    template_name = 'clientes/formulario.html'
    success_url = reverse_lazy('clientes:lista')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = 'Nuevo cliente'
        return ctx

    def form_valid(self, form):
        messages.success(self.request, 'Cliente creado exitosamente.')
        return super().form_valid(form)


class ClienteUpdateView(LoginRequiredMixin, UpdateView):
    model = Cliente
    form_class = ClienteForm
    template_name = 'clientes/formulario.html'

    def get_success_url(self):
        return self.object.get_absolute_url() if hasattr(self.object, 'get_absolute_url') else reverse_lazy('clientes:lista')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Editar cliente: {self.object}'
        return ctx

    def form_valid(self, form):
        messages.success(self.request, 'Cliente actualizado exitosamente.')
        return super().form_valid(form)

    def get_success_url(self):
        from django.urls import reverse
        return reverse('clientes:detalle', kwargs={'pk': self.object.pk})


class ClienteDeleteView(LoginRequiredMixin, DeleteView):
    model = Cliente
    template_name = 'clientes/confirmar_eliminar.html'
    success_url = reverse_lazy('clientes:lista')
    context_object_name = 'objeto'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Eliminar cliente: {self.object}'
        ctx['back_url'] = self.object.pk
        return ctx

    def form_valid(self, form):
        try:
            messages.success(self.request, f'Cliente {self.object} eliminado.')
            return super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, f'No se puede eliminar a {self.object}: tiene reservaciones asociadas.')
            return redirect('clientes:detalle', pk=self.object.pk)


# ── Carga masiva (Excel o CSV) ──────────────────────────────────────────────

# Columnas de la plantilla: (encabezado visible, ancho)
COLUMNAS_PLANTILLA = [
    ('Nombre', 22),
    ('Apellido', 22),
    ('Correo', 30),
    ('Teléfono', 16),
    ('Viajero frecuente', 18),
    ('No deseado', 14),
    ('Motivo no deseado', 40),
]


class ArchivoInvalido(Exception):
    pass


def _parse_bool_csv(val):
    return val.strip().lower() in ('si', 'sí', '1', 'true', 'yes', 's', 'verdadero')


def _normalizar_encabezado(h):
    """'Teléfono' → 'telefono', 'Viajero frecuente (Sí/No)' → 'viajero_frecuente'."""
    import unicodedata
    h = str(h or '').split('(')[0].strip().lower()
    h = ''.join(c for c in unicodedata.normalize('NFD', h) if unicodedata.category(c) != 'Mn')
    return '_'.join(h.split())


def _texto_celda(v):
    """Valor de una celda de Excel como texto (teléfonos numéricos sin '.0')."""
    import datetime
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'si' if v else 'no'
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.strftime('%d/%m/%Y')
    return str(v).strip()


def _filas_excel(archivo):
    from zipfile import BadZipFile
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        libro = load_workbook(archivo, read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, KeyError, OSError, ValueError):
        raise ArchivoInvalido('No se pudo leer el archivo de Excel. Guárdalo como .xlsx e inténtalo de nuevo.')
    hoja = libro['Clientes'] if 'Clientes' in libro.sheetnames else libro.worksheets[0]
    filas = hoja.iter_rows(values_only=True)
    encabezados = [_normalizar_encabezado(h) for h in next(filas, ())]
    resultado = []
    for i, valores in enumerate(filas, start=2):
        fila = {h: _texto_celda(v) for h, v in zip(encabezados, valores) if h}
        if any(fila.values()):  # las filas vacías de la plantilla se ignoran
            resultado.append((i, fila))
    libro.close()
    return encabezados, resultado


def _filas_csv(archivo):
    datos = archivo.read()
    try:
        contenido = datos.decode('utf-8-sig')
    except UnicodeDecodeError:
        contenido = datos.decode('latin-1')
    reader = csv.reader(io.StringIO(contenido))
    encabezados = [_normalizar_encabezado(h) for h in next(reader, [])]
    resultado = []
    for i, valores in enumerate(reader, start=2):
        fila = {h: v.strip() for h, v in zip(encabezados, valores) if h}
        if any(fila.values()):
            resultado.append((i, fila))
    return encabezados, resultado


@login_required
def plantilla_clientes(request):
    """Plantilla de Excel para que los clientes llenen sus datos."""
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Clientes'
    encabezado_fill = PatternFill('solid', fgColor='C94488')
    for col, (titulo, ancho) in enumerate(COLUMNAS_PLANTILLA, start=1):
        celda = hoja.cell(row=1, column=col, value=titulo)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = encabezado_fill
        celda.alignment = Alignment(horizontal='center')
        hoja.column_dimensions[celda.column_letter].width = ancho
    hoja.freeze_panes = 'A2'
    # Teléfono como texto: conserva ceros, espacios y guiones
    for fila in range(2, 1001):
        hoja.cell(row=fila, column=4).number_format = '@'
    sino = DataValidation(type='list', formula1='"Sí,No"', allow_blank=True,
                          error='Elige Sí o No.', errorTitle='Sí o No')
    hoja.add_data_validation(sino)
    sino.add('E2:F1000')  # Viajero frecuente y No deseado

    ayuda = libro.create_sheet('Instrucciones')
    ayuda.column_dimensions['A'].width = 95
    lineas = [
        ('Cómo llenar la plantilla', True),
        ('', False),
        ('• Escribe un cliente por fila en la hoja "Clientes", a partir de la fila 2.', False),
        ('• Solo el Nombre es obligatorio. Apellido, correo y teléfono son opcionales.', False),
        ('• Si dejas el Apellido vacío, se toma la última palabra del Nombre como apellido.', False),
        ('• Viajero frecuente: elige Sí o No de la lista. Si lo dejas vacío, se toma como No.', False),
        ('• No deseado: elige Sí para marcar al cliente como no deseado y escribe el motivo en la siguiente columna.', False),
        ('  Si No deseado está vacío o en No, el motivo se ignora.', False),
        ('• Si un correo ya está registrado, esa fila se omite y no se modifica al cliente existente.', False),
        ('• No cambies los encabezados de la fila 1.', False),
        ('', False),
        ('Ejemplo', True),
        ('Juan | García | juan@ejemplo.com | 55 1234 5678 | Sí | No | (vacío)', False),
        ('María López | (vacío) | maria@ejemplo.com | 55 8765 4321 | No | Sí | No pagó su último viaje', False),
    ]
    for fila, (texto, negrita) in enumerate(lineas, start=1):
        ayuda.cell(row=fila, column=1, value=texto).font = Font(bold=negrita, size=13 if negrita else 11)

    respuesta = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition'] = 'attachment; filename="plantilla_clientes.xlsx"'
    libro.save(respuesta)
    return respuesta


@login_required
def carga_masiva(request):
    titulo = 'Carga masiva de clientes'
    if request.method != 'POST':
        return render(request, 'clientes/carga_masiva.html', {'titulo': titulo})

    archivo = request.FILES.get('archivo')
    if not archivo:
        messages.error(request, 'Selecciona un archivo de Excel (.xlsx) o CSV.')
        return render(request, 'clientes/carga_masiva.html', {'titulo': titulo})

    nombre_archivo = archivo.name.lower()
    try:
        if nombre_archivo.endswith('.xlsx'):
            headers, filas = _filas_excel(archivo)
        elif nombre_archivo.endswith('.csv'):
            headers, filas = _filas_csv(archivo)
        elif nombre_archivo.endswith('.xls'):
            raise ArchivoInvalido('Ese es el formato viejo de Excel (.xls). Ábrelo y guárdalo como .xlsx.')
        else:
            raise ArchivoInvalido('El archivo debe ser de Excel (.xlsx) o CSV.')
    except ArchivoInvalido as e:
        messages.error(request, str(e))
        return render(request, 'clientes/carga_masiva.html', {'titulo': titulo})

    if 'nombre' not in headers:
        messages.error(request, 'El archivo no tiene la columna requerida "Nombre". Usa la plantilla de Excel.')
        return render(request, 'clientes/carga_masiva.html', {'titulo': titulo})

    def col(row, *nombres):
        for n in nombres:
            val = row.get(n, '').strip()
            if val:
                return val
        return ''

    resultados = []
    creados = omitidos = errores = 0

    for i, row in filas:
        nombre_raw = col(row, 'nombre')
        apellido = col(row, 'apellido', 'apellidos')
        if not apellido and ' ' in nombre_raw:
            partes = nombre_raw.rsplit(' ', 1)
            nombre_raw, apellido = partes[0].strip(), partes[1].strip()

        email = col(row, 'correo', 'email', 'correo_electronico')
        telefono = col(row, 'telefono', 'celular')
        frecuente = _parse_bool_csv(col(row, 'viajero_frecuente', 'frecuente'))
        no_deseado = _parse_bool_csv(col(row, 'no_deseado', 'cliente_no_deseado'))
        # Igual que en el formulario: el motivo solo se guarda si es no deseado
        motivo = col(row, 'motivo_no_deseado', 'motivo')[:255] if no_deseado else ''

        fila = {'fila': i, 'nombre': f'{nombre_raw} {apellido}'.strip(), 'email': email}

        if not nombre_raw:
            fila['estado'] = 'error'
            fila['detalle'] = 'El nombre es obligatorio.'
            errores += 1
        elif email and Cliente.objects.filter(email__iexact=email).exists():
            fila['estado'] = 'omitido'
            fila['detalle'] = 'El correo ya existe.'
            omitidos += 1
        else:
            try:
                Cliente.objects.create(
                    nombre=nombre_raw,
                    apellido=apellido,
                    email=email or None,
                    telefono=telefono,
                    viajero_frecuente=frecuente,
                    no_deseado=no_deseado,
                    motivo_no_deseado=motivo,
                )
                fila['estado'] = 'creado'
                fila['detalle'] = 'Marcado como no deseado.' if no_deseado else ''
                creados += 1
            except Exception as e:
                fila['estado'] = 'error'
                fila['detalle'] = str(e)
                errores += 1

        resultados.append(fila)

    return render(request, 'clientes/carga_masiva.html', {
        'titulo': titulo,
        'resultados': resultados,
        'creados': creados,
        'omitidos': omitidos,
        'errores': errores,
    })


def _texto_ultimo_viaje(cliente):
    v = cliente.ultimo_viaje()
    return f'{v.nombre} · {v.fecha_salida:%d/%m/%Y}' if v else ''


@login_required
def cliente_buscar(request):
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'clientes': []})
    qs = Cliente.objects.all()
    # Cada palabra debe coincidir con algún campo (permite "Juan Pérez")
    for palabra in q.split():
        qs = qs.filter(
            Q(nombre__icontains=palabra) | Q(apellido__icontains=palabra) |
            Q(telefono__icontains=palabra) | Q(email__icontains=palabra) |
            Q(numero_documento__icontains=palabra)
        )
    qs = qs.order_by('apellido', 'nombre')[:10]
    # La condición de frecuente se evalúa a la fecha de salida del viaje (si se indica)
    from viajes.models import Viaje
    viaje_id = request.GET.get('viaje', '')
    viaje = Viaje.objects.filter(pk=viaje_id).first() if viaje_id.isdigit() else None
    salida = viaje.fecha_salida if viaje else None
    return JsonResponse({'clientes': [
        {'id': c.pk, 'nombre': str(c), 'email': c.email or '', 'telefono': c.telefono or '',
         'frecuente': c.frecuente_vigente(salida),
         'frecuente_vencido': c.viajero_frecuente and not c.frecuente_vigente(salida),
         'ultimo_viaje': _texto_ultimo_viaje(c), 'tingo': c.es_tingo,
         'no_deseado': c.no_deseado, 'motivo_no_deseado': c.motivo_no_deseado}
        for c in qs
    ]})


@login_required
def cliente_crear_ajax(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    form = ClienteForm(request.POST)
    if form.is_valid():
        cliente = form.save()
        return JsonResponse({
            'ok': True, 'id': cliente.pk,
            'nombre': str(cliente), 'email': cliente.email or '',
            'telefono': cliente.telefono or '', 'frecuente': cliente.viajero_frecuente,
            'tingo': cliente.es_tingo, 'no_deseado': cliente.no_deseado, 'motivo_no_deseado': cliente.motivo_no_deseado,
        })
    return JsonResponse({
        'ok': False,
        'errors': {k: [str(e) for e in v] for k, v in form.errors.items()},
    }, status=400)


@login_required
def cliente_marcas(request, pk):
    """Activa o desactiva las marcas Tingo / No deseado / Recibe correos desde cualquier pantalla (AJAX o formulario)."""
    from django.shortcuts import get_object_or_404, redirect
    cliente = get_object_or_404(Cliente, pk=pk)
    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    marca = request.POST.get('marca')
    if marca not in ('es_tingo', 'no_deseado', 'recibe_publicidad'):
        return JsonResponse({'ok': False, 'error': 'Marca inválida.'}, status=400)
    valor = request.POST.get('valor') == '1'
    setattr(cliente, marca, valor)
    campos = [marca]
    if marca == 'no_deseado':
        cliente.motivo_no_deseado = request.POST.get('motivo', '').strip()[:255] if valor else ''
        campos.append('motivo_no_deseado')
    cliente.save(update_fields=campos)
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, 'tingo': cliente.es_tingo, 'no_deseado': cliente.no_deseado,
                             'motivo_no_deseado': cliente.motivo_no_deseado})
    siguiente = request.POST.get('next') or ''
    from django.utils.http import url_has_allowed_host_and_scheme
    if not url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}):
        siguiente = ''
    return redirect(siguiente or 'clientes:detalle', **({} if siguiente else {'pk': pk}))


@login_required
def renovar_frecuente(request, pk):
    """Vuelve a dar la condición de viajero frecuente a partir de hoy."""
    import datetime
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect
    cliente = get_object_or_404(Cliente, pk=pk)
    if request.method == 'POST':
        cliente.viajero_frecuente = True
        cliente.frecuente_desde = datetime.date.today()
        cliente.save(update_fields=['viajero_frecuente', 'frecuente_desde'])
        messages.success(request, f'{cliente} vuelve a ser viajero frecuente desde hoy.')
    return redirect('clientes:detalle', pk=pk)
