import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import get_connection
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .envio import LOTE, armar_correo, cliente_de_token, destinatarios, html_correo, url_base
from .forms import CampaniaForm, PruebaForm
from .models import Campania, Envio


@login_required
def lista(request):
    campanias = Campania.objects.select_related('creada_por').annotate(
        total=Count('envios'),
        enviados=Count('envios', filter=Q(envios__estado=Envio.ENVIADO)),
        errores=Count('envios', filter=Q(envios__estado=Envio.ERROR)),
    )
    return render(request, 'correos/lista.html', {'campanias': campanias})


def _formulario(request, campania=None):
    if campania and campania.estado != Campania.BORRADOR:
        messages.warning(request, 'Este correo ya se envió; para reutilizarlo, duplícalo.')
        return redirect('correos:detalle', pk=campania.pk)
    form = CampaniaForm(request.POST or None, request.FILES or None, instance=campania)
    if request.method == 'POST' and form.is_valid():
        nueva = form.save(commit=False)
        if not nueva.pk:
            nueva.creada_por = request.user
        nueva.save()
        messages.success(request, 'Correo guardado. Revisa la vista previa y envía una prueba antes de mandarlo.')
        return redirect('correos:detalle', pk=nueva.pk)
    return render(request, 'correos/formulario.html', {'form': form, 'campania': campania})


@login_required
def nueva(request):
    return _formulario(request)


@login_required
def editar(request, pk):
    return _formulario(request, get_object_or_404(Campania, pk=pk))


@login_required
def contar(request):
    """Cuántos clientes recibirían el correo con los filtros marcados (para el formulario)."""
    si = lambda campo: request.GET.get(campo) in ('1', 'true', 'on')
    qs = destinatarios(si('solo_frecuentes'), request.GET.get('grupo', 'todos'), si('quitar_no_deseados'))
    muestra = [f'{c.nombre} {c.apellido}' for c in qs[:6]]
    return JsonResponse({'total': qs.count(), 'muestra': muestra})


@login_required
def detalle(request, pk):
    campania = get_object_or_404(Campania, pk=pk)
    ctx = {
        'campania': campania,
        'contadores': campania.contadores(),
        'prueba_form': PruebaForm(initial={'correo': request.user.email}),
    }
    if campania.estado == Campania.BORRADOR:
        qs = campania.destinatarios()
        ctx['por_enviar'] = qs.count()
        ctx['muestra'] = qs[:8]
    else:
        ctx['errores'] = campania.envios.filter(estado=Envio.ERROR)[:50]
    return render(request, 'correos/detalle.html', ctx)


@login_required
@xframe_options_sameorigin
def vista_previa(request, pk):
    """El correo tal como lo verá el cliente (dentro de la página de detalle)."""
    campania = get_object_or_404(Campania, pk=pk)
    nombre = request.user.first_name or 'Ana'
    return HttpResponse(html_correo(campania, nombre, url_base(request), url_baja='#'))


@login_required
@require_POST
def prueba(request, pk):
    campania = get_object_or_404(Campania, pk=pk)
    form = PruebaForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Escribe un correo válido para la prueba.')
        return redirect('correos:detalle', pk=pk)
    correo = form.cleaned_data['correo']
    try:
        armar_correo(campania, request.user.first_name or 'Ana', correo, url_base(request)).send()
    except Exception as e:
        messages.error(request, f'No se pudo enviar la prueba: {e}')
    else:
        messages.success(request, f'Prueba enviada a {correo}. Revisa también la carpeta de spam.')
    return redirect('correos:detalle', pk=pk)


@login_required
@require_POST
def iniciar(request, pk):
    """Congela la lista de destinatarios y deja el correo listo para enviarse por lotes."""
    campania = get_object_or_404(Campania, pk=pk)
    if campania.estado != Campania.BORRADOR:
        return redirect('correos:detalle', pk=pk)
    vistos, envios = set(), []
    for c in campania.destinatarios():
        email = c.email.strip()
        if email.lower() in vistos:
            continue
        vistos.add(email.lower())
        envios.append(Envio(campania=campania, cliente=c, nombre=f'{c.nombre} {c.apellido}'.strip(), email=email))
    if not envios:
        messages.error(request, 'Ningún cliente cumple con los filtros elegidos.')
        return redirect('correos:detalle', pk=pk)
    try:
        with transaction.atomic():
            Envio.objects.bulk_create(envios)
            campania.estado = Campania.ENVIANDO
            campania.save(update_fields=['estado'])
    except IntegrityError:  # doble clic: la lista ya se había creado
        pass
    # ?enviar=1: la página de detalle empieza a mandar los lotes en cuanto abre
    return redirect(f'{reverse("correos:detalle", args=[pk])}?enviar=1')


@login_required
@require_POST
def lote(request, pk):
    """Envía el siguiente lote de correos pendientes; la página lo llama una y otra vez hasta terminar."""
    campania = get_object_or_404(Campania, pk=pk)
    if campania.estado != Campania.ENVIANDO:
        return JsonResponse({'terminado': True, **campania.contadores()})

    # Si una vuelta anterior se cortó a medias, sus correos vuelven a la fila
    hace_rato = timezone.now() - datetime.timedelta(minutes=5)
    campania.envios.filter(estado=Envio.PROCESANDO, intento__lt=hace_rato).update(estado=Envio.PENDIENTE)

    conexion = get_connection()
    try:
        conexion.open()
    except Exception as e:
        return JsonResponse({'error': f'No se pudo conectar con el servidor de correo: {e}'}, status=502)

    base = url_base(request)
    try:
        for envio_pk in list(campania.envios.filter(estado=Envio.PENDIENTE).values_list('pk', flat=True)[:LOTE]):
            # Se "aparta" uno por uno para que dos pestañas abiertas no manden el mismo correo dos veces
            if not Envio.objects.filter(pk=envio_pk, estado=Envio.PENDIENTE).update(
                    estado=Envio.PROCESANDO, intento=timezone.now()):
                continue
            envio = Envio.objects.get(pk=envio_pk)
            nombre = envio.cliente.nombre if envio.cliente else envio.nombre.split(' ')[0]
            try:
                armar_correo(campania, nombre, envio.email, base, envio.cliente_id, connection=conexion).send()
            except Exception as e:  # un correo que falla no detiene a los demás
                envio.estado, envio.error = Envio.ERROR, str(e)[:255]
            else:
                envio.estado, envio.enviado, envio.error = Envio.ENVIADO, timezone.now(), ''
            envio.save(update_fields=['estado', 'enviado', 'error'])
    finally:
        conexion.close()

    contadores = campania.contadores()
    if not contadores['pendientes']:
        campania.estado, campania.terminada = Campania.TERMINADA, timezone.now()
        campania.save(update_fields=['estado', 'terminada'])
    return JsonResponse({'terminado': not contadores['pendientes'], **contadores})


@login_required
@require_POST
def duplicar(request, pk):
    original = get_object_or_404(Campania, pk=pk)
    copia = Campania.objects.create(
        asunto=original.asunto, titulo=original.titulo, mensaje=original.mensaje, imagen=original.imagen.name,
        boton_texto=original.boton_texto, boton_url=original.boton_url, solo_frecuentes=original.solo_frecuentes,
        grupo=original.grupo, quitar_no_deseados=original.quitar_no_deseados, creada_por=request.user)
    messages.success(request, 'Se creó una copia como borrador.')
    return redirect('correos:editar', pk=copia.pk)


@login_required
@require_POST
def eliminar(request, pk):
    campania = get_object_or_404(Campania, pk=pk)
    if campania.estado == Campania.ENVIANDO:
        messages.error(request, 'No se puede eliminar un correo mientras se está enviando.')
        return redirect('correos:detalle', pk=pk)
    campania.delete()
    messages.success(request, 'Correo eliminado.')
    return redirect('correos:lista')


@csrf_exempt  # el enlace lleva una firma; Gmail también la usa con "Cancelar suscripción"
def baja(request, token):
    """Página pública para que el cliente deje de recibir correos masivos."""
    cliente = cliente_de_token(token)
    if cliente is None:
        return render(request, 'correos/baja.html', {'invalido': True}, status=404)
    if request.method == 'POST':
        if cliente.recibe_publicidad:
            cliente.recibe_publicidad = False
            cliente.save(update_fields=['recibe_publicidad'])
        return render(request, 'correos/baja.html', {'hecho': True, 'cliente': cliente})
    return render(request, 'correos/baja.html', {'cliente': cliente})
