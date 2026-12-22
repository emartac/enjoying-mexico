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

from . import empresa
from .models import MESES_ES, Tour, FechaSalida, ImagenCarrusel, DiaItinerario, renglones
from .forms import TourForm, DiaItinerarioForm


# ── Formsets ────────────────────────────────────────────────────────────────
from django import forms as dj_forms

FechaSalidaFormSet = inlineformset_factory(
    Tour, FechaSalida,
    fields=['fecha'],
    widgets={'fecha': dj_forms.DateInput(attrs={'type': 'date', 'class': 'form-control form-control-sm'}, format='%Y-%m-%d')},
    extra=1, can_delete=True,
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


class TourDetailView(DetailView):
    model = Tour
    template_name = 'tours/public/detalle.html'
    context_object_name = 'tour'

    def get_queryset(self):
        return Tour.objects.filter(activo=True).prefetch_related(
            'fechas', 'carrusel', 'itinerario'
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        tour = self.object
        ctx['incluye_items'] = renglones(tour.incluye)
        ctx['no_incluye_items'] = renglones(tour.no_incluye)
        ctx['lugares_salida'] = tour.puntos_salida  # [{'lugar', 'hora'}]
        # Carrusel de arriba: la portada y luego las fotos del carrusel del tour
        ctx['fotos'] = [tour.imagen_principal.url] + [img.imagen.url for img in tour.carrusel.all()]
        hoy = datetime.date.today()
        ctx['proximas'] = sorted({f.fecha for f in tour.fechas.all() if f.fecha >= hoy})
        ctx['meses'] = empresa.pagos_a_meses(tour.costo)  # ya con comisión bancaria
        return ctx


def tour_pdf(request, slug):
    """PDF con la información del tour, generado con sus datos (portada, itinerario, precios...)."""
    from django.http import HttpResponse
    from .pdf import generar_pdf_tour
    tour = get_object_or_404(
        Tour.objects.prefetch_related('fechas', 'carrusel', 'itinerario'), slug=slug, activo=True)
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


def _guardar_carrusel(request, tour, nuevas):
    """Quita las fotos marcadas y agrega las nuevas al final del carrusel."""
    quitar = [pk for pk in request.POST.getlist('carrusel_quitar') if pk.isdigit()]
    if quitar:
        ImagenCarrusel.objects.filter(tour=tour, pk__in=quitar).delete()
    orden = (tour.carrusel.aggregate(m=Max('orden'))['m'] or 0) + 1
    for n, foto in enumerate(nuevas):
        ImagenCarrusel.objects.create(tour=tour, imagen=foto, orden=orden + n)


@login_required
def tour_crear(request):
    errores_carrusel = []
    if request.method == 'POST':
        form = TourForm(request.POST, request.FILES)
        formset = FechaSalidaFormSet(request.POST, prefix='fechas')
        nuevas, errores_carrusel = _fotos_nuevas_carrusel(request)
        if form.is_valid() and formset.is_valid() and not errores_carrusel:
            tour = form.save()
            formset.instance = tour
            formset.save()
            _guardar_carrusel(request, tour, nuevas)
            messages.success(request, f'Tour "{tour.titulo}" creado.')
            return redirect('tours:panel_lista')
    else:
        form = TourForm()
        formset = FechaSalidaFormSet(prefix='fechas')
    return render(request, 'tours/panel/formulario.html', {
        'titulo': 'Nuevo tour',
        'form': form,
        'formset': formset,
        'errores_carrusel': errores_carrusel,
    })


@login_required
def tour_editar(request, slug):
    tour = get_object_or_404(Tour, slug=slug)
    errores_carrusel = []
    if request.method == 'POST':
        form = TourForm(request.POST, request.FILES, instance=tour)
        formset = FechaSalidaFormSet(request.POST, instance=tour, prefix='fechas')
        nuevas, errores_carrusel = _fotos_nuevas_carrusel(request)
        if form.is_valid() and formset.is_valid() and not errores_carrusel:
            form.save()
            formset.save()
            _guardar_carrusel(request, tour, nuevas)
            messages.success(request, 'Tour actualizado.')
            return redirect('tours:panel_lista')
    else:
        form = TourForm(instance=tour)
        formset = FechaSalidaFormSet(instance=tour, prefix='fechas')
    return render(request, 'tours/panel/formulario.html', {
        'titulo': f'Editar — {tour.titulo}',
        'form': form,
        'formset': formset,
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
    tour = get_object_or_404(Tour, slug=slug)
    return render(request, 'tours/panel/itinerario.html', {'tour': tour})


@login_required
def dia_crear(request, slug):
    tour = get_object_or_404(Tour, slug=slug)
    siguiente_dia = (tour.itinerario.order_by('dia').last().dia + 1) if tour.itinerario.exists() else 1
    if request.method == 'POST':
        form = DiaItinerarioForm(request.POST)
        if form.is_valid():
            dia = form.save(commit=False)
            dia.tour = tour
            dia.save()
            messages.success(request, f'Día {dia.dia} agregado.')
            return redirect('tours:itinerario', slug=slug)
    else:
        form = DiaItinerarioForm(initial={'dia': siguiente_dia})
    return render(request, 'tours/panel/dia_formulario.html', {
        'titulo': 'Agregar día',
        'form': form, 'tour': tour,
    })


@login_required
def dia_editar(request, slug, dia_pk):
    tour = get_object_or_404(Tour, slug=slug)
    dia = get_object_or_404(DiaItinerario, pk=dia_pk, tour=tour)
    if request.method == 'POST':
        form = DiaItinerarioForm(request.POST, instance=dia)
        if form.is_valid():
            form.save()
            messages.success(request, f'Día {dia.dia} actualizado.')
            return redirect('tours:itinerario', slug=slug)
    else:
        form = DiaItinerarioForm(instance=dia)
    return render(request, 'tours/panel/dia_formulario.html', {
        'titulo': f'Editar día {dia.dia}',
        'form': form, 'tour': tour,
    })


@login_required
def dia_eliminar(request, slug, dia_pk):
    tour = get_object_or_404(Tour, slug=slug)
    dia = get_object_or_404(DiaItinerario, pk=dia_pk, tour=tour)
    if request.method == 'POST':
        dia.delete()
        messages.success(request, 'Día eliminado.')
        return redirect('tours:itinerario', slug=slug)
    return render(request, 'tours/panel/dia_formulario.html', {
        'titulo': f'Eliminar día {dia.dia}',
        'confirmar_eliminar': True, 'form': None, 'tour': tour, 'dia': dia,
    })
