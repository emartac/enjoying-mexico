import datetime
from collections import OrderedDict
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Max, Min
from django.forms import inlineformset_factory
from django.shortcuts import render, get_object_or_404, redirect
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.urls import reverse_lazy, reverse
from django.utils.text import capfirst

from . import empresa
from .models import MESES_ES, Tour, FechaSalida, ImagenCarrusel, DiaItinerario, PrecioHabitacion, renglones
from .forms import TourForm


# ── Formsets ────────────────────────────────────────────────────────────────
from django import forms as dj_forms

FechaSalidaFormSet = inlineformset_factory(
    Tour, FechaSalida,
    fields=['fecha'],
    widgets={'fecha': dj_forms.DateInput(attrs={'type': 'date', 'class': 'form-control form-control-sm'}, format='%Y-%m-%d')},
    extra=1, can_delete=True,
)

DiaItinerarioFormSet = inlineformset_factory(
    Tour, DiaItinerario,
    fields=['dia', 'titulo', 'actividades'],
    widgets={
        'dia': dj_forms.NumberInput(attrs={'class': 'form-control form-control-sm', 'min': 1}),
        'titulo': dj_forms.TextInput(attrs={'class': 'form-control form-control-sm',
                                           'placeholder': 'Opcional, ej.: Pátzcuaro y Janitzio'}),
        'actividades': dj_forms.Textarea(attrs={'class': 'form-control form-control-sm', 'rows': 4,
                                               'placeholder': 'Una actividad por renglón'}),
    },
    extra=0, can_delete=True,
)

_sm = {'class': 'form-control form-control-sm'}
PrecioHabitacionFormSet = inlineformset_factory(
    Tour, PrecioHabitacion,
    fields=['nombre', 'personas', 'camas', 'costo', 'costo_frecuente'],
    widgets={
        'nombre': dj_forms.TextInput(attrs={**_sm, 'placeholder': 'Doble'}),
        'personas': dj_forms.NumberInput(attrs={**_sm, 'min': 1, 'max': 8}),
        'camas': dj_forms.NumberInput(attrs={**_sm, 'min': 1, 'max': 6}),
        'costo': dj_forms.NumberInput(attrs={**_sm, 'step': '0.01', 'min': 0}),
        'costo_frecuente': dj_forms.NumberInput(attrs={**_sm, 'step': '0.01', 'min': 0}),
    },
    extra=0, can_delete=True,
)


# ── Vistas públicas ─────────────────────────────────────────────────────────

class IndexView(ListView):
    model = Tour
    template_name = 'tours/public/index.html'
    context_object_name = 'tours'

    def get_queryset(self):
        hoy = datetime.date.today()
        return (Tour.objects
                .filter(activo=True, fechas__fecha__gte=hoy)
                .annotate(proxima_fecha=Min('fechas__fecha'))
                .prefetch_related('fechas')
                .distinct()
                .order_by('proxima_fecha'))

    # Más puntos de salida distintos que esto y el filtro estorba más de lo que ayuda
    MAX_FILTRO_SALIDAS = 8
    CHIPS_POR_TARJETA = 4

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        hoy = datetime.date.today()
        meses = OrderedDict()   # '2027-01' → 'Enero 2027', en orden de salida
        salidas = OrderedDict()  # texto en minúsculas → texto como se escribió
        for tour in ctx['tours']:
            fechas = sorted({f.fecha for f in tour.fechas.all() if f.fecha >= hoy})
            tour.chips_fechas = fechas[:self.CHIPS_POR_TARJETA]
            tour.fechas_extra = max(len(fechas) - self.CHIPS_POR_TARJETA, 0)
            tour.claves_mes = []
            for f in fechas:
                clave = f'{f.year}-{f.month:02d}'
                meses.setdefault(clave, f'{MESES_ES[f.month - 1].capitalize()} {f.year}')
                if clave not in tour.claves_mes:
                    tour.claves_mes.append(clave)
            tour.salidas = [p['lugar'] for p in tour.puntos_salida]
            for s in tour.salidas:
                salidas.setdefault(s.lower(), s)
            tour.claves_salida = '|'.join(s.lower() for s in tour.salidas)
        from .resenas import obtener_resenas
        ctx['resenas'] = obtener_resenas()
        ctx['filtro_meses'] = list(meses.items())
        ctx['filtro_salidas'] = (list(salidas.items())
                                 if 1 < len(salidas) <= self.MAX_FILTRO_SALIDAS else [])
        return ctx


DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']


def dias_del_itinerario(tour, proximas):
    """[{'dia', 'semana', 'titulo', 'actividades'}] para el itinerario de la página.

    El día de la semana sale de las próximas salidas (o de todas, si ya pasaron) y solo
    se pone si todas caen en el mismo día: si una sale viernes y otra sábado, no se sabe."""
    fechas = proximas or [f.fecha for f in tour.fechas.all()]
    inicio = {f.weekday() for f in fechas}
    inicio = inicio.pop() if len(inicio) == 1 else None
    return [{
        'dia': d.dia,
        'semana': DIAS_SEMANA[(inicio + d.dia - 1) % 7] if inicio is not None else '',
        'titulo': capfirst(d.titulo),
        'actividades': renglones(d.actividades),
    } for d in tour.itinerario.all()]

class TourDetailView(DetailView):
    model = Tour
    template_name = 'tours/public/detalle.html'
    context_object_name = 'tour'

    def get_queryset(self):
        return Tour.objects.filter(activo=True).prefetch_related(
            'fechas', 'carrusel', 'itinerario', 'precios_habitacion'
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        tour = self.object
        ctx['incluye_items'] = renglones(tour.incluye)
        ctx['no_incluye_items'] = renglones(tour.no_incluye)
        ctx['lugares_salida'] = tour.puntos_salida  # [{'lugar', 'hora'}]
        # Carrusel de "Experiencias", debajo del itinerario: fotos con su texto
        ctx['fotos'] = [{'url': img.imagen.url, 'texto': img.texto} for img in tour.carrusel.all()]
        hoy = datetime.date.today()
        ctx['proximas'] = sorted({f.fecha for f in tour.fechas.all() if f.fecha >= hoy})
        ctx['meses'] = empresa.pagos_a_meses(tour.costo)  # ya con comisión bancaria
        ctx['dias_itinerario'] = dias_del_itinerario(tour, ctx['proximas'])
        ctx['habitaciones'] = list(tour.precios_habitacion.all())
        return ctx


def tour_pdf(request, slug):
    """PDF con la información del tour, generado con sus datos (portada, itinerario, precios...)."""
    from django.http import HttpResponse
    from .pdf import generar_pdf_tour
    tour = get_object_or_404(
        Tour.objects.prefetch_related('fechas', 'carrusel', 'itinerario', 'precios_habitacion'), slug=slug, activo=True)
    respuesta = HttpResponse(generar_pdf_tour(tour), content_type='application/pdf')
    respuesta['Content-Disposition'] = f'inline; filename="{tour.slug}.pdf"'
    return respuesta


# ── Panel de administración (tours) ─────────────────────────────────────────

class TourPanelListView(LoginRequiredMixin, ListView):
    model = Tour
    template_name = 'tours/panel/lista.html'
    context_object_name = 'tours'
    queryset = Tour.objects.prefetch_related('fechas').order_by('-creado')


# ── Carrusel (se edita dentro del formulario del tour) ──────────────────────

def _fotos_nuevas_carrusel(request):
    """(fotos válidas, errores) de las fotos del carrusel que se están subiendo."""
    campo = dj_forms.ImageField()
    validas, errores = [], []
    for archivo in request.FILES.getlist('carrusel_nuevas'):
        try:
            validas.append(campo.clean(archivo))
        except ValidationError:
            errores.append(f'"{archivo.name}" no es una imagen válida (usa JPG o PNG).')
    return validas, errores


def _texto_foto(valor):
    return ' '.join((valor or '').split())[:120]


def _guardar_carrusel(request, tour, nuevas):
    """Quita las fotos marcadas, actualiza los textos y agrega las nuevas al final.

    Los textos de las fotos nuevas llegan en el mismo orden en que se eligieron."""
    quitar = [pk for pk in request.POST.getlist('carrusel_quitar') if pk.isdigit()]
    if quitar:
        ImagenCarrusel.objects.filter(tour=tour, pk__in=quitar).delete()
    for foto in tour.carrusel.all():
        clave = f'carrusel_texto_{foto.pk}'
        if clave in request.POST and _texto_foto(request.POST[clave]) != foto.texto:
            foto.texto = _texto_foto(request.POST[clave])
            foto.save(update_fields=['texto'])
    textos = request.POST.getlist('carrusel_nuevas_texto')
    orden = (tour.carrusel.aggregate(m=Max('orden'))['m'] or 0) + 1
    for n, foto in enumerate(nuevas):
        texto = _texto_foto(textos[n]) if n < len(textos) else ''
        ImagenCarrusel.objects.create(tour=tour, imagen=foto, texto=texto, orden=orden + n)


@login_required
def tour_crear(request):
    errores_carrusel = []
    if request.method == 'POST':
        form = TourForm(request.POST, request.FILES)
        formset = FechaSalidaFormSet(request.POST, prefix='fechas')
        dias = DiaItinerarioFormSet(request.POST, prefix='dias')
        habitaciones = PrecioHabitacionFormSet(request.POST, prefix='habitaciones')
        nuevas, errores_carrusel = _fotos_nuevas_carrusel(request)
        if form.is_valid() and formset.is_valid() and dias.is_valid() and habitaciones.is_valid() and not errores_carrusel:
            tour = form.save()
            for conjunto in (formset, dias, habitaciones):
                conjunto.instance = tour
                conjunto.save()
            _guardar_carrusel(request, tour, nuevas)
            messages.success(request, f'Tour "{tour.titulo}" creado.')
            return redirect('tours:panel_lista')
    else:
        form = TourForm()
        formset = FechaSalidaFormSet(prefix='fechas')
        dias = DiaItinerarioFormSet(prefix='dias')
        habitaciones = PrecioHabitacionFormSet(prefix='habitaciones')
    return render(request, 'tours/panel/formulario.html', {
        'titulo': 'Nuevo tour',
        'form': form,
        'formset': formset,
        'dias': dias,
        'habitaciones': habitaciones,
        'errores_carrusel': errores_carrusel,
    })


@login_required
def tour_editar(request, slug):
    tour = get_object_or_404(Tour, slug=slug)
    errores_carrusel = []
    if request.method == 'POST':
        form = TourForm(request.POST, request.FILES, instance=tour)
        formset = FechaSalidaFormSet(request.POST, instance=tour, prefix='fechas')
        dias = DiaItinerarioFormSet(request.POST, instance=tour, prefix='dias')
        habitaciones = PrecioHabitacionFormSet(request.POST, instance=tour, prefix='habitaciones')
        nuevas, errores_carrusel = _fotos_nuevas_carrusel(request)
        if form.is_valid() and formset.is_valid() and dias.is_valid() and habitaciones.is_valid() and not errores_carrusel:
            form.save()
            formset.save()
            dias.save()
            habitaciones.save()
            _guardar_carrusel(request, tour, nuevas)
            messages.success(request, 'Tour actualizado.')
            return redirect('tours:panel_lista')
    else:
        form = TourForm(instance=tour)
        formset = FechaSalidaFormSet(instance=tour, prefix='fechas')
        dias = DiaItinerarioFormSet(instance=tour, prefix='dias')
        habitaciones = PrecioHabitacionFormSet(instance=tour, prefix='habitaciones')
    return render(request, 'tours/panel/formulario.html', {
        'titulo': f'Editar — {tour.titulo}',
        'form': form,
        'formset': formset,
        'dias': dias,
        'habitaciones': habitaciones,
        'tour': tour,
        'errores_carrusel': errores_carrusel,
    })


@login_required
def tour_eliminar(request, slug):
    tour = get_object_or_404(Tour, slug=slug)
    if request.method == 'POST':
        nombre = tour.titulo
        tour.delete()
        messages.success(request, f'Tour "{nombre}" eliminado.')
        return redirect('tours:panel_lista')
    return render(request, 'tours/panel/confirmar_eliminar.html', {'tour': tour})


@login_required
def carrusel_manage(request, slug):
    """Dirección anterior: el carrusel ahora se edita en el formulario del tour."""
    return redirect(reverse('tours:editar', args=[slug]) + '#carrusel')


# ── Itinerario ───────────────────────────────────────────────────────────────

@login_required
def itinerario_manage(request, slug):
    """Dirección anterior: el itinerario ahora se edita en el formulario del tour."""
    return redirect(reverse('tours:editar', args=[slug]) + '#itinerario')
