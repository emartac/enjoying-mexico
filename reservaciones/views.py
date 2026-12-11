from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy, reverse
from django.shortcuts import get_object_or_404, redirect
from django.http import HttpResponse, JsonResponse, FileResponse, Http404
from django.template.loader import render_to_string
from django.contrib import messages
from django.utils import timezone
from django.db.models.deletion import ProtectedError

from django.db import transaction
from django.db.models import Prefetch
from clientes.models import Cliente
from .models import Reservacion, ClienteReservacion, Pago
from .forms import ReservacionForm, AgregarClienteForm, PagoForm
from .utils import generar_pdf_reservacion, enviar_email_reservacion, enviar_pases_abordaje


class ReservacionListView(LoginRequiredMixin, ListView):
    model = Reservacion
    template_name = 'reservaciones/lista.html'
    context_object_name = 'reservaciones'

    PERIODOS = [('proximos', 'Próximos y en curso'), ('pasados', 'Pasados'), ('todos', 'Todos')]

    def _params(self):
        g = self.request.GET
        return {
            'q': g.get('q', '').strip(),
            'estado': g.get('estado', ''),
            'viaje': g.get('viaje', ''),
            'saldo': g.get('saldo', '') == '1',
            'periodo': g.get('periodo', 'proximos') if g.get('periodo') in dict(self.PERIODOS) else 'proximos',
            'orden': 'saldo' if g.get('orden') == 'saldo' else 'fecha',
        }

    def get_queryset(self):
        import datetime
        from django.db.models import Q
        p = self._params()
        qs = super().get_queryset().select_related('viaje', 'habitacion__tipo').prefetch_related(
            Prefetch(
                'clientes_reservacion',
                queryset=ClienteReservacion.objects.filter(es_titular=True).select_related('cliente'),
                to_attr='titulares',
            )
        ).order_by('viaje__fecha_salida', 'viaje__nombre', '-creado')

        hoy = datetime.date.today()
        if p['periodo'] == 'proximos':
            qs = qs.filter(viaje__fecha_regreso__gte=hoy)
        elif p['periodo'] == 'pasados':
            qs = qs.filter(viaje__fecha_regreso__lt=hoy).order_by('-viaje__fecha_salida', 'viaje__nombre', '-creado')
        if p['estado']:
            qs = qs.filter(estado=p['estado'])
        if p['viaje'].isdigit():
            qs = qs.filter(viaje_id=int(p['viaje']))
        # Cada palabra debe coincidir con el código, el viaje o algún cliente de la reservación
        for palabra in p['q'].split():
            qs = qs.filter(
                Q(codigo__icontains=palabra) | Q(viaje__nombre__icontains=palabra) |
                Q(viaje__destino__icontains=palabra) |
                Q(clientes__nombre__icontains=palabra) | Q(clientes__apellido__icontains=palabra) |
                Q(clientes__telefono__icontains=palabra) | Q(clientes__email__icontains=palabra)
            )
        return qs.distinct()

    def get_context_data(self, **kwargs):
        from collections import OrderedDict
        from viajes.models import Viaje
        from .resumen import anotar_finanzas, sumar
        ctx = super().get_context_data(**kwargs)
        p = self._params()

        reservaciones = anotar_finanzas(list(ctx['reservaciones']))
        if p['saldo']:
            reservaciones = [r for r in reservaciones if r.fin_saldo > 0]

        grupos = OrderedDict()
        for res in reservaciones:
            grupos.setdefault(res.viaje_id, {'viaje': res.viaje, 'reservaciones': []})['reservaciones'].append(res)
        for g in grupos.values():
            if p['orden'] == 'saldo':
                g['reservaciones'].sort(key=lambda r: r.fin_saldo, reverse=True)
            g['total'] = sumar(g['reservaciones'], 'fin_total')
            g['pagado'] = sumar(g['reservaciones'], 'fin_pagado')
            g['saldo'] = sumar(g['reservaciones'], 'fin_saldo')
            g['personas'] = sum(len(r.clientes_reservacion.all()) for r in g['reservaciones'] if r.estado != 'cancelada')

        ctx['grupos'] = list(grupos.values())
        ctx['num_resultados'] = len(reservaciones)
        ctx['gran_saldo'] = sumar(reservaciones, 'fin_saldo')
        ctx['gran_pagado'] = sumar(reservaciones, 'fin_pagado')
        ctx['estados'] = Reservacion.ESTADOS
        ctx['periodos'] = self.PERIODOS
        ctx['viajes_filtro'] = Viaje.objects.filter(reservaciones__isnull=False).distinct().order_by('-fecha_salida')
        ctx['p'] = p
        ctx['hay_filtros'] = any([p['q'], p['estado'], p['viaje'], p['saldo'], p['orden'] == 'saldo', p['periodo'] != 'proximos'])
        return ctx


class ReservacionDetailView(LoginRequiredMixin, DetailView):
    model = Reservacion
    template_name = 'reservaciones/detalle.html'
    context_object_name = 'reservacion'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['clientes_res'] = self.object.clientes_reservacion.select_related('cliente').order_by('-es_titular', 'cliente__apellido')
        clientes = [cr.cliente for cr in ctx['clientes_res']]
        titular = next((cr.cliente for cr in ctx['clientes_res'] if cr.es_titular), None)
        ctx['titular'] = titular
        if titular is None:
            ctx['aviso_titular'] = 'Esta reservación no tiene titular.'
        elif not titular.datos_contacto_completos:
            ctx['aviso_titular'] = f'Al titular {titular} le falta {" y ".join(titular.datos_faltantes)}.'
        ctx['con_correo'] = [c for c in clientes if c.email]
        ctx['sin_correo'] = [c for c in clientes if not c.email]
        ctx['ayuda_estado'] = Reservacion.AYUDA_ESTADOS.get(self.object.estado, '')
        ctx['desglose_clientes'] = self.object.desglose_por_cliente()
        ctx['vencidos'] = {f['cliente'].pk for f in ctx['desglose_clientes'] if f['frecuente_vencido']}
        ctx['camas_extra'], ctx['costo_cama'] = self.object.precio_cama_extra()
        ctx['subtotal_camas'] = ctx['camas_extra'] * ctx['costo_cama']
        ctx['pagos'] = self.object.pagos.order_by('-fecha')
        ctx['agregar_form'] = AgregarClienteForm(self.object)
        ctx['pago_form'] = PagoForm()
        if self.object.habitacion:
            ocupados = self.object.viaje.ocupados_por_habitacion()[self.object.habitacion_id]
            ctx['hab_ocupados'] = ocupados
            ctx['hab_llena'] = ocupados >= self.object.habitacion.tipo.capacidad
        else:
            ctx['hab_ocupados'] = 0
            ctx['hab_llena'] = False
        return ctx


class ClientesReservacionMixin:
    """Clientes elegidos en la misma pantalla de crear/editar reservación."""

    def _viaje_id(self):
        valor = self.request.GET.get('viaje') or self.request.POST.get('viaje')
        if valor and str(valor).isdigit():
            return int(valor)
        return getattr(self.object, 'viaje_id', None) if getattr(self, 'object', None) else None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        viaje_id = self._viaje_id()
        if viaje_id:
            kwargs['viaje_id'] = viaje_id
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        viaje_id = self.request.GET.get('viaje')
        if viaje_id:
            initial['viaje'] = viaje_id
        return initial

    def _clientes_seleccionados(self):
        """[{id, nombre, email, telefono, frecuente, titular}] según POST, la URL
        (al cambiar de viaje) o, al editar, los clientes que ya tiene la reservación."""
        data = self.request.POST if self.request.method == 'POST' else self.request.GET
        obj = getattr(self, 'object', None)
        if self.request.method != 'POST' and 'clientes' not in data and obj and obj.pk:
            existentes = obj.clientes_reservacion.select_related('cliente').order_by('-es_titular', 'pk')
            ids = [cr.cliente_id for cr in existentes]
            titular = next((str(cr.cliente_id) for cr in existentes if cr.es_titular), '')
        else:
            ids = []
            for v in data.getlist('clientes'):
                if v.isdigit() and int(v) not in ids:
                    ids.append(int(v))
            titular = data.get('titular', '')
        encontrados = Cliente.objects.in_bulk(ids)
        salida = self._fecha_salida()
        seleccion = [
            {'id': c.pk, 'nombre': str(c), 'email': c.email or '', 'telefono': c.telefono or '',
             'frecuente': c.frecuente_vigente(salida),
             'frecuente_vencido': c.viajero_frecuente and not c.frecuente_vigente(salida), 'tingo': c.es_tingo, 'no_deseado': c.no_deseado,
             'motivo_no_deseado': c.motivo_no_deseado, 'titular': str(c.pk) == titular}
            for c in (encontrados.get(i) for i in ids) if c
        ]
        if seleccion and not any(s['titular'] for s in seleccion):
            seleccion[0]['titular'] = True
        return seleccion

    def _fecha_salida(self):
        """Salida del viaje elegido: la condición de frecuente se evalúa a esa fecha."""
        from viajes.models import Viaje
        viaje_id = self._viaje_id()
        viaje = Viaje.objects.filter(pk=viaje_id).only('fecha_salida').first() if viaje_id else None
        return viaje.fecha_salida if viaje else None

    def _precios_para_js(self):
        """Precios por persona para calcular el total en vivo en el formulario."""
        from viajes.models import Viaje, ViajeHabitacion
        viaje_id = self._viaje_id()
        if not viaje_id:
            return {}
        viaje = Viaje.objects.filter(pk=viaje_id).first()
        if not viaje:
            return {}
        num = lambda d: float(d) if d is not None else None
        # Precio por tipo de habitación; si el tipo no tiene, el precio antiguo de la habitación
        por_tipo = {p.tipo_habitacion_id: p for p in viaje.precios.all()}
        habitaciones = {}
        for vh in ViajeHabitacion.objects.filter(viaje=viaje).select_related('habitacion'):
            p = por_tipo.get(vh.habitacion.tipo_id)
            if p:
                habitaciones[str(vh.habitacion_id)] = [num(p.precio_por_persona), num(p.precio_frecuente)]
            else:
                habitaciones[str(vh.habitacion_id)] = [num(vh.precio_total or 0), num(vh.precio_frecuente)]
        return {
            'viaje': [num(viaje.precio_por_persona or 0), num(viaje.precio_frecuente)],
            'habitaciones': habitaciones,
        }

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['clientes_seleccionados'] = self._clientes_seleccionados()
        ctx['precios'] = self._precios_para_js()
        ctx.update(self._datos_nueva_habitacion())
        return ctx

    def _datos_nueva_habitacion(self):
        """Para la ventana 'Registrar habitación' (solo viajes de varios días)."""
        from viajes.models import Viaje
        from hoteles.models import Habitacion, TipoHabitacion
        viaje_id = self._viaje_id()
        viaje = Viaje.objects.filter(pk=viaje_id).first() if viaje_id else None
        if not viaje or viaje.es_viaje_dia:
            return {'viaje_varios_dias': None}
        asignadas = viaje.viaje_habitaciones.values_list('habitacion_id', flat=True)
        return {
            'viaje_varios_dias': viaje,
            'nh_tipos': TipoHabitacion.objects.all(),
            'nh_habitaciones': (Habitacion.objects.select_related('tipo')
                                .exclude(pk__in=asignadas).order_by('nombre_hotel', 'numero')),
            'nh_tipos_con_precio': list(viaje.precios.values_list('tipo_habitacion_id', flat=True)),
        }

    def _validar_clientes(self, form, seleccion):
        """Devuelve True si los clientes son válidos; si no, agrega el error al formulario."""
        if not seleccion:
            form.add_error(None, 'Agrega al menos un cliente: la reservación necesita un titular.')
            return False
        titular = next(s for s in seleccion if s['titular'])
        faltan = [n for n, v in (('correo', titular['email']), ('teléfono', titular['telefono'])) if not v]
        if faltan:
            form.add_error(None,
                f'El titular {titular["nombre"]} no tiene {" ni ".join(faltan)}. '
                'Completa sus datos o elige como titular a otro cliente que los tenga.')
            return False

        habitacion = form.cleaned_data.get('habitacion')
        viaje = form.cleaned_data['viaje']
        if habitacion:
            actual = getattr(self, 'object', None)
            ocupados = viaje.ocupados_por_habitacion(sin_reservacion=actual.pk if actual else None)
            libres = habitacion.tipo.capacidad - ocupados[habitacion.pk]
            if len(seleccion) > libres:
                form.add_error('habitacion',
                    f'La habitación {habitacion.numero} solo tiene {max(libres, 0)} lugar(es) libre(s) '
                    f'y seleccionaste {len(seleccion)} cliente(s). Elige una más grande o agrégala con «Registrar habitación».')
                return False
        return True

    def _guardar_clientes(self, reservacion, seleccion):
        """Deja en la reservación exactamente los clientes elegidos, con su titular."""
        ids = [s['id'] for s in seleccion]
        titular_id = next(s['id'] for s in seleccion if s['titular'])
        reservacion.clientes_reservacion.exclude(cliente_id__in=ids).delete()
        existentes = {cr.cliente_id: cr for cr in reservacion.clientes_reservacion.all()}
        for cid in ids:
            es_titular = cid == titular_id
            cr = existentes.get(cid)
            if cr is None:
                ClienteReservacion.objects.create(reservacion=reservacion, cliente_id=cid, es_titular=es_titular)
            elif cr.es_titular != es_titular:
                cr.es_titular = es_titular
                cr.save(update_fields=['es_titular'])

    def form_valid(self, form):
        seleccion = self._clientes_seleccionados()
        if not self._validar_clientes(form, seleccion):
            return self.form_invalid(form)
        viaje = form.cleaned_data['viaje']
        form.instance.fecha_checkin = viaje.fecha_salida
        form.instance.fecha_checkout = viaje.fecha_regreso
        with transaction.atomic():
            response = super().form_valid(form)
            self._guardar_clientes(self.object, seleccion)
        messages.success(self.request, self.mensaje_exito(len(seleccion)))
        return response

    def get_success_url(self):
        return reverse('reservaciones:detalle', kwargs={'pk': self.object.pk})


class ReservacionCreateView(LoginRequiredMixin, ClientesReservacionMixin, CreateView):
    model = Reservacion
    form_class = ReservacionForm
    template_name = 'reservaciones/formulario.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = 'Nueva reservación'
        return ctx

    def mensaje_exito(self, num):
        return f'Reservación {self.object.codigo} creada con {num} cliente(s).'

    # Desde la ventana emergente (ficha del cliente) se envía sin recargar la página
    def _es_ajax(self):
        return self.request.headers.get('x-requested-with') == 'XMLHttpRequest'

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        if self._es_ajax() and getattr(self, 'object', None) and self.object.pk:
            return JsonResponse({'ok': True, 'redirect': self.get_success_url()})
        return respuesta

    def form_invalid(self, form):
        if self._es_ajax():
            errores = [str(e) for e in form.non_field_errors()]
            for campo, lista in form.errors.items():
                if campo != '__all__':
                    errores += [f'{form.fields[campo].label}: {e}' for e in lista]
            return JsonResponse({'ok': False, 'errores': errores}, status=400)
        return super().form_invalid(form)


@login_required
def opciones_viaje(request):
    """Habitaciones con lugar y precios de un viaje, para reservar desde la ficha del cliente."""
    from viajes.models import Viaje, ViajeHabitacion
    viaje = get_object_or_404(Viaje, pk=request.GET.get('viaje') or 0)
    cliente = Cliente.objects.filter(pk=request.GET.get('cliente') or 0).first()
    frecuente = bool(cliente and cliente.frecuente_vigente(viaje.fecha_salida))
    precios = {p.tipo_habitacion_id: p for p in viaje.precios.all()}

    def tarifa(normal, frec):
        if normal is None:
            return None
        usa_frec = frecuente and frec is not None
        return {'precio': float(frec if usa_frec else normal), 'tarifa': 'Frecuente' if usa_frec else 'Regular'}

    habitaciones = []
    ocupados = viaje.ocupados_por_habitacion()
    for vh in (ViajeHabitacion.objects.filter(viaje=viaje)
               .select_related('habitacion__tipo').order_by('habitacion__nombre_hotel', 'habitacion__numero')):
        h = vh.habitacion
        libres = h.tipo.capacidad - ocupados[h.pk]
        if libres <= 0:
            continue
        p = precios.get(h.tipo_id)
        habitaciones.append({
            'id': h.pk, 'etiqueta': str(h), 'libres': libres,
            'tarifa': tarifa(p.precio_por_persona, p.precio_frecuente) if p else None,
        })
    return JsonResponse({
        'es_viaje_dia': viaje.es_viaje_dia,
        'duracion': viaje.duracion_texto,
        'tarifa_dia': tarifa(viaje.precio_por_persona, viaje.precio_frecuente) if viaje.es_viaje_dia else None,
        'habitaciones': habitaciones,
        'costo_cama_extra': float(viaje.costo_cama_extra) if viaje.costo_cama_extra is not None else None,
        'url_viaje': reverse('viajes:detalle', args=[viaje.pk]),
    })


class ReservacionUpdateView(LoginRequiredMixin, ClientesReservacionMixin, UpdateView):
    model = Reservacion
    form_class = ReservacionForm
    template_name = 'reservaciones/formulario.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Editar reservación {self.object.codigo}'
        return ctx

    def mensaje_exito(self, num):
        return f'Reservación actualizada ({num} cliente(s)).'

    def form_valid(self, form):
        # Estado guardado antes del cambio (form.instance ya trae los datos nuevos)
        def resumen():
            res = Reservacion.objects.get(pk=self.object.pk)
            return res.viaje_id, res.habitacion_id, set(res.clientes_reservacion.values_list('cliente_id', flat=True))
        antes = resumen()
        respuesta = super().form_valid(form)
        if respuesta.status_code == 302 and resumen() != antes:
            enviados = [texto for texto, fecha in (('la confirmación', self.object.confirmacion_enviada_en),
                                                   ('los pases', self.object.pases_enviados_en)) if fecha]
            if enviados:
                messages.warning(self.request, f'Cambió la habitación o los viajeros y ya habías enviado '
                                               f'{" y ".join(enviados)}. Vuelve a enviar para que reciban los datos nuevos.')
        return respuesta


class ReservacionDeleteView(LoginRequiredMixin, DeleteView):
    model = Reservacion
    template_name = 'reservaciones/confirmar_eliminar.html'
    success_url = reverse_lazy('reservaciones:lista')
    context_object_name = 'objeto'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = f'Eliminar reservación {self.object.codigo}'
        return ctx

    def form_valid(self, form):
        try:
            messages.success(self.request, f'Reservación {self.object.codigo} eliminada.')
            return super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, f'No se puede eliminar {self.object.codigo}: tiene pagos u otros registros asociados.')
            return redirect('reservaciones:detalle', pk=self.object.pk)


@login_required
def cambiar_estado(request, pk, nuevo_estado):
    reservacion = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'POST':
        reservacion.estado = nuevo_estado
        reservacion.save()
        etiquetas = dict(Reservacion.ESTADOS)
        messages.success(request, f'Reservación {reservacion.codigo} marcada como {etiquetas[nuevo_estado]}.')
    return redirect('reservaciones:detalle', pk=pk)


@login_required
def agregar_cliente(request, pk):
    reservacion = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'POST':
        if reservacion.habitacion:
            ocupados = reservacion.viaje.ocupados_por_habitacion()[reservacion.habitacion_id]
            if ocupados >= reservacion.habitacion.tipo.capacidad:
                messages.error(request,
                    f'La habitación {reservacion.habitacion.numero} ya está llena '
                    f'({ocupados}/{reservacion.habitacion.tipo.capacidad} lugar(es)).')
                return redirect('reservaciones:detalle', pk=pk)
        form = AgregarClienteForm(reservacion, request.POST)
        if form.is_valid():
            cliente = form.cleaned_data['cliente']
            es_titular = form.cleaned_data['es_titular']
            if es_titular:
                reservacion.clientes_reservacion.filter(es_titular=True).update(es_titular=False)
            ClienteReservacion.objects.create(
                reservacion=reservacion,
                cliente=cliente,
                es_titular=es_titular,
            )
            messages.success(request, f'{cliente} agregado a la reservación.')
        else:
            messages.error(request, 'Por favor selecciona un cliente válido.')
    return redirect('reservaciones:detalle', pk=pk)


@login_required
def remover_cliente(request, pk, cr_pk):
    cr = get_object_or_404(ClienteReservacion, pk=cr_pk, reservacion_id=pk)
    if request.method == 'POST':
        nombre = str(cr.cliente)
        cr.delete()
        messages.success(request, f'{nombre} removido de la reservación.')
    return redirect('reservaciones:detalle', pk=pk)


@login_required
def marcar_titular(request, pk, cr_pk):
    cr = get_object_or_404(ClienteReservacion, pk=cr_pk, reservacion_id=pk)
    if request.method == 'POST':
        ClienteReservacion.objects.filter(reservacion_id=pk, es_titular=True).update(es_titular=False)
        cr.es_titular = True
        cr.save()
        messages.success(request, f'{cr.cliente} marcado como titular.')
    return redirect('reservaciones:detalle', pk=pk)


class PagoCreateView(LoginRequiredMixin, CreateView):
    model = Pago
    form_class = PagoForm
    template_name = 'reservaciones/pago_formulario.html'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.reservacion = get_object_or_404(Reservacion, pk=kwargs['pk'])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['reservacion'] = self.reservacion
        ctx['titulo'] = 'Registrar pago'
        return ctx

    def _es_ajax(self):
        return self.request.headers.get('x-requested-with') == 'XMLHttpRequest'

    def form_valid(self, form):
        form.instance.reservacion = self.reservacion
        messages.success(self.request, 'Pago registrado exitosamente.')
        respuesta = super().form_valid(form)
        if self._es_ajax():
            return JsonResponse({'ok': True, 'redirect': self.get_success_url()})
        return respuesta

    def form_invalid(self, form):
        if self._es_ajax():
            html = render_to_string(
                'reservaciones/partials/pago_form_campos.html',
                {'form': form}, request=self.request,
            )
            return JsonResponse({'ok': False, 'html': html}, status=400)
        return super().form_invalid(form)

    def get_success_url(self):
        return reverse('reservaciones:detalle', kwargs={'pk': self.reservacion.pk})


class PagoUpdateView(LoginRequiredMixin, UpdateView):
    model = Pago
    form_class = PagoForm
    template_name = 'reservaciones/pago_formulario.html'
    pk_url_kwarg = 'pago_pk'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.reservacion = get_object_or_404(Reservacion, pk=kwargs['pk'])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['reservacion'] = self.reservacion
        ctx['titulo'] = 'Editar pago'
        return ctx

    def get_success_url(self):
        return reverse('reservaciones:detalle', kwargs={'pk': self.reservacion.pk})

    def form_valid(self, form):
        messages.success(self.request, 'Pago actualizado.')
        return super().form_valid(form)


@login_required
def pago_eliminar(request, pk, pago_pk):
    pago = get_object_or_404(Pago, pk=pago_pk, reservacion_id=pk)
    if request.method == 'POST':
        if pago.comprobante:
            try:
                pago.comprobante.delete(save=False)
            except OSError:
                pass
        pago.delete()
        messages.success(request, 'Pago eliminado.')
    return redirect('reservaciones:detalle', pk=pk)


@login_required
def pago_comprobante(request, pk, pago_pk):
    """Muestra el comprobante solo a usuarios con sesión (no es un archivo público)."""
    pago = get_object_or_404(Pago, pk=pago_pk, reservacion_id=pk)
    if not pago.comprobante:
        raise Http404
    try:
        archivo = pago.comprobante.open('rb')
    except FileNotFoundError:
        raise Http404
    respuesta = FileResponse(archivo, content_type='image/jpeg')
    respuesta['Cache-Control'] = 'private, max-age=3600'
    return respuesta


@login_required
def generar_pdf(request, pk):
    reservacion = get_object_or_404(Reservacion, pk=pk)
    pdf_bytes = generar_pdf_reservacion(request, reservacion)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="reservacion_{reservacion.codigo}.pdf"'
    return response


def _lista(titulo, renglones):
    """Texto de aviso con un renglón por elemento (el aviso respeta los saltos de línea)."""
    return titulo + ''.join(f'\n• {r}' for r in renglones)


@login_required
def enviar_pases(request, pk):
    reservacion = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'POST':
        try:
            enviados, fallidos, viajeros = enviar_pases_abordaje(request, reservacion)
            if enviados:
                reservacion.pases_enviados_en = timezone.now()
                reservacion.save(update_fields=['pases_enviados_en'])
                messages.success(request,
                                 _lista(f'Pases enviados ({len(viajeros)}):', [str(c) for c in viajeros])
                                 + _lista('\nA estos correos:', [f'{n} — {correo}' for n, correo in enviados]),
                                 extra_tags='fijo')
            if fallidos:
                messages.error(request, _lista('No se pudieron enviar los pases a:',
                                               [f'{n} ({correo}): {err}' for n, correo, err in fallidos]))
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'Error al enviar los pases: {e}')
    return redirect('reservaciones:detalle', pk=pk)


@login_required
def enviar_email_confirmacion(request, pk):
    reservacion = get_object_or_404(Reservacion, pk=pk)
    if request.method == 'POST':
        try:
            destinatarios = enviar_email_reservacion(request, reservacion)
            reservacion.confirmacion_enviada_en = timezone.now()
            reservacion.save(update_fields=['confirmacion_enviada_en'])
            messages.success(request, _lista('Correo de confirmación enviado a:', destinatarios), extra_tags='fijo')
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'Error al enviar el email: {e}')
    return redirect('reservaciones:detalle', pk=pk)
