from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy, reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from django.db.models.deletion import ProtectedError
from .models import Camioneta, StaffViaje, Viaje, ViajeHabitacion
from .forms import ViajeForm, ViajeHabitacionForm, PuntoAbordajeFormSet, PreciosTipoForm
from .lista_viajeros import codigo_sugerido, generar_lista_viajeros
from .camionetas import estado_tablero, repartir, sin_asignar, viajeros_del_viaje


class ViajeListView(LoginRequiredMixin, ListView):
    model = Viaje
    template_name = 'viajes/lista.html'
    context_object_name = 'viajes'

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get('q', '').strip()
        if q:
            qs = qs.filter(nombre__icontains=q) | qs.filter(destino__icontains=q)
        activo = self.request.GET.get('activo')
        if activo in ('1', '0'):
            qs = qs.filter(activo=(activo == '1'))
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['q'] = self.request.GET.get('q', '')
        ctx['activo'] = self.request.GET.get('activo', '')
        return ctx


def _habitaciones_para_staff(viaje):
    """[(habitación, lugares que no ocupan los viajeros)]"""
    ocupados = viaje.ocupados_por_habitacion(con_staff=False)
    return [
        (vh.habitacion, max(vh.habitacion.tipo.capacidad - ocupados[vh.habitacion_id], 0))
        for vh in (viaje.viaje_habitaciones.select_related('habitacion__tipo')
                   .order_by('habitacion__tipo__capacidad', 'habitacion__tipo__nombre', 'habitacion__numero'))
    ]


def _puestos_staff(viaje):
    """[(puesto, nombre del puesto, StaffViaje o None)]"""
    actuales = {s.puesto: s for s in viaje.staff.all()}
    return [(clave, texto, actuales.get(clave)) for clave, texto in StaffViaje.PUESTOS]


class ViajeDetailView(LoginRequiredMixin, DetailView):
    model = Viaje
    template_name = 'viajes/detalle.html'
    context_object_name = 'viaje'

    def get_context_data(self, **kwargs):
        from reservaciones.models import ClienteReservacion
        from collections import defaultdict
        ctx = super().get_context_data(**kwargs)

        from django.db.models import Prefetch
        from reservaciones.resumen import anotar_finanzas
        ctx['reservaciones'] = anotar_finanzas(list(
            self.object.reservaciones.select_related('habitacion__tipo')
            .prefetch_related(Prefetch(
                'clientes_reservacion',
                queryset=ClienteReservacion.objects.select_related('cliente').order_by('-es_titular', 'pk')))
            .order_by('-creado')
        ))

        from collections import OrderedDict
        viajeros_qs = (
            ClienteReservacion.objects
            .filter(reservacion__viaje=self.object)
            .exclude(reservacion__estado='cancelada')
            .select_related('cliente', 'reservacion', 'reservacion__habitacion__tipo')
            .order_by('reservacion__codigo', '-es_titular', 'cliente__apellido')
        )
        grupos_viajeros = OrderedDict()
        for cr in viajeros_qs:
            rid = cr.reservacion_id
            if rid not in grupos_viajeros:
                grupos_viajeros[rid] = {'reservacion': cr.reservacion, 'viajeros': []}
            grupos_viajeros[rid]['viajeros'].append(cr)
        ctx['grupos_viajeros'] = list(grupos_viajeros.values())

        ctx['puntos_abordaje'] = self.object.puntos_abordaje.all()
        ctx['lista_codigo'] = codigo_sugerido(self.object)
        ctx['sin_camioneta'] = sin_asignar(self.object)
        ctx['staff_puestos'] = _puestos_staff(self.object)
        ctx['staff_habitaciones'] = _habitaciones_para_staff(self.object)
        from hoteles.models import TipoHabitacion, Habitacion
        ctx['tipos_habitacion'] = TipoHabitacion.objects.all()
        ya_asignadas = self.object.viaje_habitaciones.values_list('habitacion_id', flat=True)
        ctx['habitaciones_disponibles'] = Habitacion.objects.select_related('tipo').exclude(pk__in=ya_asignadas).order_by('nombre_hotel', 'numero')

        habitaciones_reservadas = set(
            self.object.reservaciones
            .exclude(estado='cancelada')
            .values_list('habitacion_id', flat=True)
        ) | set(self.object.staff.values_list('habitacion_id', flat=True))
        grupos = defaultdict(lambda: {
            'tipo': None, 'habitaciones': [], 'total': 0, 'reservadas': 0, 'disponibles': 0
        })
        viaje_habs = (
            self.object.viaje_habitaciones
            .select_related('habitacion__tipo')
            .order_by('habitacion__tipo__nombre')
        )
        for vh in viaje_habs:
            tipo_nombre = vh.habitacion.tipo.nombre
            g = grupos[tipo_nombre]
            g['tipo'] = vh.habitacion.tipo
            g['habitaciones'].append(vh)
            g['total'] += 1
            if vh.habitacion_id in habitaciones_reservadas:
                g['reservadas'] += 1
            else:
                g['disponibles'] += 1
        ctx['grupos_habitacion'] = dict(grupos)
        precios = {p.tipo_habitacion_id: p for p in self.object.precios.select_related('tipo_habitacion')}
        for g in grupos.values():
            g['precio'] = precios.get(g['tipo'].pk)
        ctx['precios_tipo'] = sorted(precios.values(), key=lambda p: (p.tipo_habitacion.capacidad, p.tipo_habitacion.nombre))
        ctx['total_viajeros'] = viajeros_qs.count()
        ctx['cupo'] = self.object.capacidad_maxima if self.object.capacidad_maxima > 0 else self.object.cupo_por_habitaciones
        ctx['disponibles'] = ctx['cupo'] - ctx['total_viajeros'] if ctx['cupo'] else None
        return ctx


def _es_de_varios_dias(form):
    salida = form.cleaned_data.get('fecha_salida')
    regreso = form.cleaned_data.get('fecha_regreso')
    return bool(salida and regreso and regreso > salida)


class ViajeCreateView(LoginRequiredMixin, CreateView):
    model = Viaje
    form_class = ViajeForm
    template_name = 'viajes/formulario.html'
    success_url = reverse_lazy('viajes:lista')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = 'Nuevo viaje'
        ctx['abordaje_formset'] = PuntoAbordajeFormSet(self.request.POST or None, prefix='abordaje')
        ctx['precios_form'] = PreciosTipoForm(self.request.POST or None, prefix='precios')
        return ctx

    def form_valid(self, form):
        ctx = self.get_context_data()
        abordaje_formset = ctx['abordaje_formset']
        precios_form = ctx['precios_form']
        varios_dias = _es_de_varios_dias(form)
        if abordaje_formset.is_valid() and (not varios_dias or precios_form.is_valid()):
            with transaction.atomic():
                self.object = form.save()
                abordaje_formset.instance = self.object
                abordaje_formset.save()
                if varios_dias:
                    precios_form.save(self.object)
            messages.success(self.request, 'Viaje creado exitosamente.')
            return redirect(self.get_success_url())
        return self.render_to_response(self.get_context_data(form=form))


class ViajeUpdateView(LoginRequiredMixin, UpdateView):
    model = Viaje
    form_class = ViajeForm
    template_name = 'viajes/formulario.html'

    def get_success_url(self):
        return reverse('viajes:detalle', kwargs={'pk': self.object.pk})

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Editar viaje: {self.object.nombre}'
        ctx['abordaje_formset'] = PuntoAbordajeFormSet(self.request.POST or None, instance=self.object, prefix='abordaje')
        ctx['precios_form'] = PreciosTipoForm(self.request.POST or None, viaje=self.object, prefix='precios')
        return ctx

    def form_valid(self, form):
        ctx = self.get_context_data()
        abordaje_formset = ctx['abordaje_formset']
        precios_form = ctx['precios_form']
        varios_dias = _es_de_varios_dias(form)
        if abordaje_formset.is_valid() and (not varios_dias or precios_form.is_valid()):
            with transaction.atomic():
                self.object = form.save()
                abordaje_formset.instance = self.object
                abordaje_formset.save()
                if varios_dias:
                    precios_form.save(self.object)
            messages.success(self.request, 'Viaje actualizado.')
            return redirect(self.get_success_url())
        return self.render_to_response(self.get_context_data(form=form))


class ViajeHabitacionesView(LoginRequiredMixin, DetailView):
    """Una tarjeta por habitación del viaje. Si varias reservaciones comparten la
    habitación (viajeros que viajan solos en habitación compartida), sus viajeros
    aparecen juntos en la misma tarjeta."""
    model = Viaje
    template_name = 'viajes/habitaciones.html'
    context_object_name = 'viaje'

    def get_context_data(self, **kwargs):
        from collections import OrderedDict
        from reservaciones.models import ClienteReservacion
        ctx = super().get_context_data(**kwargs)
        habitaciones = OrderedDict()
        for vh in (self.object.viaje_habitaciones.select_related('habitacion__tipo')
                   .order_by('habitacion__nombre_hotel', 'habitacion__numero')):
            habitaciones[vh.habitacion_id] = {'habitacion': vh.habitacion, 'ocupantes': [], 'reservaciones': [], 'staff': []}
        ocupantes = (ClienteReservacion.objects
                     .filter(reservacion__viaje=self.object, reservacion__habitacion__isnull=False)
                     .exclude(reservacion__estado='cancelada')
                     .select_related('cliente', 'reservacion__habitacion__tipo')
                     .order_by('reservacion__creado', '-es_titular', 'pk'))
        for cr in ocupantes:
            h = cr.reservacion.habitacion
            g = habitaciones.setdefault(h.pk, {'habitacion': h, 'ocupantes': [], 'reservaciones': [], 'staff': []})
            g['ocupantes'].append(cr)
            if cr.reservacion not in g['reservaciones']:
                g['reservaciones'].append(cr.reservacion)
        for s in self.object.staff.select_related('habitacion__tipo'):
            if s.habitacion_id in habitaciones:
                habitaciones[s.habitacion_id]['staff'].append(s)
        for g in habitaciones.values():
            g['capacidad'] = g['habitacion'].tipo.capacidad
            g['num_ocupantes'] = len(g['ocupantes']) + len(g['staff'])
            g['lugares_libres'] = max(g['capacidad'] - g['num_ocupantes'], 0)
            g['llena'] = g['num_ocupantes'] >= g['capacidad']
            g['compartida'] = len(g['reservaciones']) > 1
        ctx['habitaciones'] = list(habitaciones.values())
        return ctx


class ViajeHabitacionAgregarView(LoginRequiredMixin, CreateView):
    model = ViajeHabitacion
    form_class = ViajeHabitacionForm
    template_name = 'viajes/habitacion_form.html'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.viaje = get_object_or_404(Viaje, pk=kwargs['pk'])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['viaje'] = self.viaje
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['viaje'] = self.viaje
        ctx['titulo'] = f'Agregar habitación — {self.viaje.nombre}'
        return ctx

    def form_valid(self, form):
        form.instance.viaje = self.viaje
        messages.success(self.request, 'Habitación agregada al viaje.')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('viajes:detalle', kwargs={'pk': self.viaje.pk})


@login_required
def viaje_habitacion_editar(request, pk, vh_pk):
    viaje = get_object_or_404(Viaje, pk=pk)
    vh = get_object_or_404(ViajeHabitacion, pk=vh_pk, viaje=viaje)
    if request.method == 'POST':
        habitacion_anterior = vh.habitacion_id
        form = ViajeHabitacionForm(viaje=viaje, data=request.POST, instance=vh)
        if form.is_valid():
            vh = form.save()
            viaje.staff.filter(habitacion_id=habitacion_anterior).update(habitacion=vh.habitacion)
            messages.success(request, 'Habitación actualizada.')
            return redirect('viajes:detalle', pk=viaje.pk)
    else:
        form = ViajeHabitacionForm(viaje=viaje, instance=vh)
    return render(request, 'viajes/habitacion_form.html', {
        'form': form, 'viaje': viaje, 'titulo': f'Editar habitación — {vh.habitacion}'
    })


@login_required
def viaje_habitacion_quitar(request, pk, vh_pk):
    viaje = get_object_or_404(Viaje, pk=pk)
    vh = get_object_or_404(ViajeHabitacion, pk=vh_pk, viaje=viaje)
    if request.method == 'POST':
        nombre = str(vh.habitacion)
        sin_lugar = list(viaje.staff.filter(habitacion=vh.habitacion))
        viaje.staff.filter(habitacion=vh.habitacion).update(habitacion=None)
        vh.delete()
        messages.success(request, f'Habitación {nombre} quitada del viaje.')
        if sin_lugar:
            messages.warning(request, 'Se quedó sin habitación: ' + ', '.join(str(s) for s in sin_lugar)
                             + '. Asígnale otra en Habitación Staff.')
    return redirect('viajes:detalle', pk=viaje.pk)


@login_required
def viaje_habitacion_agregar_ajax(request, pk):
    """Agrega una habitación (existente o nueva) al viaje.

    Opcionalmente guarda el precio por persona de su tipo en este viaje
    (precio_tipo / frecuente_tipo). Con exigir_precio=1 no deja agregar una
    habitación cuyo tipo no tenga precio (se usa desde la reservación)."""
    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    viaje = get_object_or_404(Viaje, pk=pk)
    from decimal import Decimal, InvalidOperation
    from hoteles.models import Habitacion, TipoHabitacion
    from .models import ViajeHabitacionPrecio

    modo = request.POST.get('modo', 'nueva')
    errors = {}

    # 1. Qué habitación y de qué tipo
    if modo == 'existente':
        hab_id = request.POST.get('habitacion_id', '').strip()
        hab = Habitacion.objects.select_related('tipo').filter(pk=hab_id).first() if hab_id.isdigit() else None
        if not hab:
            return JsonResponse({'ok': False, 'errors': {'habitacion_id': 'Selecciona una habitación.'}}, status=400)
        if ViajeHabitacion.objects.filter(viaje=viaje, habitacion=hab).exists():
            return JsonResponse({'ok': False, 'errors': {'habitacion_id': 'Esa habitación ya está en este viaje.'}}, status=400)
        tipo = hab.tipo
    else:
        hab = None
        nombre_hotel = request.POST.get('nombre_hotel', '').strip()
        tipo_id      = request.POST.get('tipo', '').strip()
        numero       = request.POST.get('numero', '').strip()
        num_camas    = request.POST.get('num_camas', '1').strip()
        tamano_cama  = request.POST.get('tamano_cama', '').strip()
        if tamano_cama not in dict(Habitacion.TAMANOS_CAMA):
            tamano_cama = ''
        if not nombre_hotel: errors['nombre_hotel'] = 'Escribe el nombre del hotel.'
        if not tipo_id:      errors['tipo']         = 'Elige el tipo de habitación.'
        if not numero:       errors['numero']       = 'Escribe el número de habitación.'
        tipo = TipoHabitacion.objects.filter(pk=tipo_id).first() if tipo_id.isdigit() else None
        if tipo_id and not tipo:
            errors['tipo'] = 'Elige el tipo de habitación.'

    # 2. Precio del tipo en este viaje
    def decimal_o_none(nombre, etiqueta):
        valor = request.POST.get(nombre, '').strip()
        if not valor:
            return None
        try:
            d = Decimal(valor)
        except InvalidOperation:
            errors[nombre] = f'{etiqueta}: escribe solo números.'
            return None
        if d < 0:
            errors[nombre] = f'{etiqueta}: no puede ser negativo.'
            return None
        return d

    precio_tipo = decimal_o_none('precio_tipo', 'Precio por persona')
    frecuente_tipo = decimal_o_none('frecuente_tipo', 'Precio frecuente')
    precio_existente = ViajeHabitacionPrecio.objects.filter(viaje=viaje, tipo_habitacion=tipo).first() if tipo else None
    if tipo and not precio_existente and precio_tipo is None and request.POST.get('exigir_precio') == '1':
        errors['precio_tipo'] = f'Este viaje aún no tiene precio para {tipo.nombre}. Escribe el precio por persona.'
    if frecuente_tipo is not None and precio_tipo is None and not precio_existente:
        errors['precio_tipo'] = 'Escribe también el precio normal por persona.'

    if errors:
        return JsonResponse({'ok': False, 'errors': errors}, status=400)

    # 3. Guardar todo junto
    with transaction.atomic():
        if hab is None:
            hab = Habitacion.objects.create(
                nombre_hotel=nombre_hotel, tipo=tipo, numero=numero,
                num_camas=int(num_camas) if num_camas.isdigit() else 1,
                tamano_cama=tamano_cama,
            )
        ViajeHabitacion.objects.create(viaje=viaje, habitacion=hab)
        if not precio_existente and precio_tipo is not None:
            precio_existente = ViajeHabitacionPrecio.objects.create(
                viaje=viaje, tipo_habitacion=tipo,
                precio_por_persona=precio_tipo, precio_frecuente=frecuente_tipo)

    num = lambda d: float(d) if d is not None else None
    return JsonResponse({
        'ok': True,
        'habitacion': {'id': hab.pk, 'etiqueta': str(hab), 'tipo_id': tipo.pk},
        'precio': ([num(precio_existente.precio_por_persona), num(precio_existente.precio_frecuente)]
                   if precio_existente else None),
    })


@login_required
def staff_guardar(request, pk):
    """Guarda dónde se hospedan el coordinador y el operador del viaje."""
    viaje = get_object_or_404(Viaje, pk=pk)
    if request.method != 'POST':
        return redirect('viajes:detalle', pk=viaje.pk)
    opciones = {str(h.pk): (h, libres) for h, libres in _habitaciones_para_staff(viaje)}
    elegidos, por_habitacion = {}, {}
    for puesto, _ in StaffViaje.PUESTOS:
        lugar = request.POST.get(f'{puesto}_hab', '')
        if lugar != 'sin' and lugar not in opciones:
            continue  # "No asignado"
        habitacion = opciones[lugar][0] if lugar in opciones else None
        elegidos[puesto] = {'nombre': request.POST.get(puesto, '').strip()[:80], 'habitacion': habitacion}
        if habitacion:
            por_habitacion[lugar] = por_habitacion.get(lugar, 0) + 1
    for lugar, personas in por_habitacion.items():
        habitacion, libres = opciones[lugar]
        if personas > libres:
            messages.error(request, f'No se guardó el staff: {habitacion} solo tiene {libres} lugar(es) libre(s).')
            return redirect('viajes:detalle', pk=viaje.pk)
    with transaction.atomic():
        viaje.staff.exclude(puesto__in=elegidos).delete()
        for puesto, datos in elegidos.items():
            StaffViaje.objects.update_or_create(viaje=viaje, puesto=puesto, defaults=datos)
    messages.success(request, 'Staff del viaje guardado.')
    return redirect('viajes:detalle', pk=viaje.pk)


@login_required
def camionetas(request, pk):
    """Página para acomodar a los viajeros en las camionetas arrastrándolos."""
    viaje = get_object_or_404(Viaje, pk=pk)
    return render(request, 'viajes/camionetas.html', {
        'viaje': viaje, 'tablero': estado_tablero(viaje), 'lista_codigo': codigo_sugerido(viaje),
    })


def _numero(valor, maximo=99):
    try:
        return min(max(int(valor), 0), maximo)
    except (TypeError, ValueError):
        return 0


@login_required
def camionetas_accion(request, pk):
    """Cambios desde la página de camionetas; responde con el tablero actualizado."""
    viaje = get_object_or_404(Viaje, pk=pk)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido.'}, status=405)
    accion = request.POST.get('accion')
    camioneta = None
    if request.POST.get('camioneta'):
        camioneta = viaje.camionetas.filter(pk=_numero(request.POST['camioneta'], 10**9)).first()
        if camioneta is None:
            return JsonResponse({'error': 'Esa camioneta ya no existe; recarga la página.'}, status=400)

    if accion == 'mover':
        ids = [_numero(i, 10**9) for i in request.POST.getlist('viajeros')]
        viajeros_del_viaje(viaje).filter(pk__in=ids).update(camioneta=camioneta)
    elif accion in ('agregar', 'editar'):
        nombre = request.POST.get('nombre', '').strip()[:60]
        datos = {'asientos': _numero(request.POST.get('asientos')),
                 'coordinador': request.POST.get('coordinador', '').strip()[:80],
                 'operador': request.POST.get('operador', '').strip()[:80]}
        if accion == 'agregar':
            total = viaje.camionetas.count()
            Camioneta.objects.create(viaje=viaje, nombre=nombre or f'Camioneta {total + 1}', orden=total + 1, **datos)
        elif camioneta:
            camioneta.nombre = nombre or camioneta.nombre
            for campo, valor in datos.items():
                setattr(camioneta, campo, valor)
            camioneta.save()
    elif accion == 'eliminar' and camioneta:
        otra = viaje.camionetas.exclude(pk=camioneta.pk).first()
        if otra is None:
            return JsonResponse({'error': 'El viaje necesita al menos una camioneta.'}, status=400)
        camioneta.viajeros.update(camioneta=otra)  # sus viajeros pasan a la primera que queda
        camioneta.delete()
    elif accion == 'repartir':
        repartir(viaje)
    else:
        return JsonResponse({'error': 'Acción no válida.'}, status=400)
    return JsonResponse(estado_tablero(viaje))


@login_required
def lista_viajeros_pdf(request, pk):
    """PDF de la lista de viajeros, con el staff guardado en el viaje."""
    viaje = get_object_or_404(Viaje, pk=pk)
    camioneta = None
    if request.GET.get('camioneta', '').isdigit():
        camioneta = viaje.camionetas.filter(pk=request.GET['camioneta']).first()
    pdf = generar_lista_viajeros(viaje, request.GET.get('codigo', '').strip()[:15], camioneta)
    respuesta = HttpResponse(pdf, content_type='application/pdf')
    respuesta['Content-Disposition'] = f'inline; filename="lista_viajeros_{viaje.pk}.pdf"'
    return respuesta


class ViajeDeleteView(LoginRequiredMixin, DeleteView):
    model = Viaje
    template_name = 'viajes/confirmar_eliminar.html'
    success_url = reverse_lazy('viajes:lista')
    context_object_name = 'objeto'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Eliminar viaje: {self.object.nombre}'
        return ctx

    def form_valid(self, form):
        try:
            messages.success(self.request, 'Viaje eliminado.')
            return super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, f'No se puede eliminar "{self.object.nombre}": tiene reservaciones asociadas.')
            return redirect('viajes:detalle', pk=self.object.pk)
