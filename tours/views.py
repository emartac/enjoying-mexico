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
from .models import (DURACIONES, MESES_ES, Tour, FechaSalida, ImagenCarrusel, DiaItinerario, PrecioHabitacion,
                     clave_duracion, dias_del_itinerario, regreso_del_tour, renglones)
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
                .prefetch_related('fechas', 'itinerario')  # el itinerario entra en el buscador
                .distinct()
                .order_by('proxima_fecha'))

    CHIPS_POR_TARJETA = 4

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        hoy = datetime.date.today()
        meses = OrderedDict()   # '2027-01' → 'Enero 2027', en orden de salida
        duraciones = set()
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
            tour.salidas = [p['lugar'] for p in tour.puntos_salida]  # "Sale de ..." en la tarjeta
            tour.clave_duracion = clave_duracion(tour.duracion)
            if tour.clave_duracion:
                duraciones.add(tour.clave_duracion)
        from .resenas import obtener_resenas
        ctx['resenas'] = obtener_resenas()
        ctx['filtro_meses'] = list(meses.items())
        # Solo las duraciones que hay; con una sola, el filtro no sirve
        opciones = [(c, n) for c, n in DURACIONES if c in duraciones]
        ctx['filtro_duraciones'] = opciones if len(opciones) > 1 else []
        return ctx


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
        ctx['regreso'] = regreso_del_tour(tour, ctx['proximas'])  # fecha(s) con texto y hora aprox.
        ctx['habitaciones'] = list(tour.precios_habitacion.all())
        # Calificación de la agencia en Google (la misma de la portada, ya guardada en caché)
        from .resenas import obtener_resenas
        resenas = obtener_resenas()
        ctx['google'] = resenas if resenas and resenas.get('calificacion') else None
        # Mensaje de WhatsApp para apartar: con una sola salida ya lleva la fecha; con varias,
        # la persona la elige en el recuadro de precios y la página la agrega al mensaje
        from django.utils import dateformat
        ctx['mensaje_apartar_base'] = f'Hola, quiero apartar en el tour {tour.titulo}'
        ctx['mensaje_apartar'] = ctx['mensaje_apartar_base']
        if len(ctx['proximas']) == 1:
            ctx['mensaje_apartar'] += f' para el {dateformat.format(ctx["proximas"][0], r"l j \d\e F")}'
        return ctx


# Imagen de vista previa al compartir el enlace (WhatsApp, Facebook...) de cada página informativa,
# relativa a la carpeta del sitio público
IMAGENES_COMPARTIR = {
    'portada': 'img/descubre6.jpg',
    'nosotros': 'img/nosotros/5.jpg',
    'reserva': 'img/reservaportada.jpeg',
    'terminos': 'img/terminos.jpg',
}
COMPARTIR_TAMANO = (1200, 630)


def _jpg_compartir(archivo):
    """La imagen recortada a 1200×630 y ligera: WhatsApp no pone miniatura si la imagen pesa mucho."""
    from io import BytesIO
    from PIL import Image, ImageOps
    with Image.open(archivo) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P'):
            img = img.convert('RGBA')
            fondo = Image.new('RGB', img.size, (255, 255, 255))
            fondo.paste(img, mask=img.getchannel('A'))
            img = fondo
        img = ImageOps.fit(img.convert('RGB'), COMPARTIR_TAMANO, Image.LANCZOS)
    salida = BytesIO()
    img.save(salida, 'JPEG', quality=80, optimize=True, progressive=True)
    return salida.getvalue()


def imagen_compartir(request, pagina='portada', slug=None):
    """Miniatura para compartir: la portada del tour o la imagen de la página; si falla, la del inicio."""
    from pathlib import Path
    from django.conf import settings
    from django.core.cache import cache
    from django.http import Http404, HttpResponse

    sitio = Path(settings.STATIC_SITE_ROOT)
    portada = sitio / IMAGENES_COMPARTIR['portada']
    if slug:
        tour = get_object_or_404(Tour, slug=slug, activo=True)
        origen, clave = tour.imagen_principal, f'compartir:tour:{tour.imagen_principal.name}'
    elif pagina in IMAGENES_COMPARTIR:
        origen = sitio / IMAGENES_COMPARTIR[pagina]
        clave = f'compartir:{pagina}'
    else:
        raise Http404

    datos = cache.get(clave)
    if datos is None:
        try:
            if slug:
                with origen.open('rb') as archivo:
                    datos = _jpg_compartir(archivo)
            else:
                datos = _jpg_compartir(origen)
            cache.set(clave, datos, 60 * 60 * 24)
        except Exception:  # imagen que falta o no se puede leer: la del inicio, sin guardarla
            try:
                datos = _jpg_compartir(portada)
            except Exception:
                raise Http404
    respuesta = HttpResponse(datos, content_type='image/jpeg')
    respuesta['Cache-Control'] = 'public, max-age=86400'
    return respuesta


def tour_pdf(request, slug):
    """PDF con la información del tour, generado con sus datos (portada, itinerario, precios...)."""
    from django.http import HttpResponse
    from .pdf import generar_pdf_tour
    tour = get_object_or_404(
        Tour.objects.prefetch_related('fechas', 'carrusel', 'itinerario', 'precios_habitacion'), slug=slug, activo=True)
    url_tour = request.build_absolute_uri(reverse('tours:detalle', args=[tour.slug]))
    respuesta = HttpResponse(generar_pdf_tour(tour, url_tour), content_type='application/pdf')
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
