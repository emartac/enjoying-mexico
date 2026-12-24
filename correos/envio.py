"""Armado y envío de los correos masivos."""
import re

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse

from clientes.models import Cliente
from tours import empresa

LOTE = 10  # correos por cada vuelta del envío (cada vuelta es una petición corta del navegador)
_SAL_BAJA = 'correos.baja'


def destinatarios(solo_frecuentes=False, grupo='todos', quitar_no_deseados=True):
    """Clientes con correo que no se han dado de baja, según los filtros elegidos.

    grupo: 'todos', 'enjoying' (los que no son de Tingo) o 'tingo'.
    """
    qs = (Cliente.objects.filter(recibe_publicidad=True)
          .exclude(email__isnull=True).exclude(email=''))
    if quitar_no_deseados:
        qs = qs.exclude(no_deseado=True)
    if solo_frecuentes:
        qs = qs.filter(viajero_frecuente=True)
    if grupo == 'tingo':
        qs = qs.filter(es_tingo=True)
    elif grupo == 'enjoying':
        qs = qs.filter(es_tingo=False)
    return qs.order_by('apellido', 'nombre')


def personalizar(texto, nombre):
    """Cambia {nombre} por el nombre del cliente (sin usar format, por si el texto trae llaves)."""
    return (texto or '').replace('{nombre}', nombre or '').replace('{ nombre }', nombre or '')


def parrafos(texto):
    """Párrafos separados por una línea en blanco."""
    return [p.strip() for p in re.split(r'\n\s*\n', (texto or '').replace('\r\n', '\n')) if p.strip()]


def token_baja(cliente_pk):
    return signing.dumps(cliente_pk, salt=_SAL_BAJA)


def cliente_de_token(token):
    try:
        return Cliente.objects.filter(pk=signing.loads(token, salt=_SAL_BAJA)).first()
    except signing.BadSignature:
        return None


def url_base(request):
    """https://dominio (en el servidor siempre https, para que las imágenes se vean en el correo)."""
    esquema = request.scheme if settings.DEBUG else 'https'
    return f'{esquema}://{request.get_host()}'


def contexto_correo(campania, nombre, base, url_baja=''):
    return {
        'campania': campania,
        'titulo': personalizar(campania.titulo, nombre),
        'parrafos': parrafos(personalizar(campania.mensaje, nombre)),
        'imagen_url': f'{base}{campania.imagen.url}' if campania.imagen else '',
        'logo_url': f'{base}/img/logo-web.png',
        'sitio_url': base,
        'url_baja': url_baja,
        'whatsapp': empresa.WHATSAPP,
        'telefono': empresa.TELEFONO,
        'sitio': empresa.SITIO,
        'facebook': empresa.FACEBOOK,
        'instagram': empresa.INSTAGRAM,
    }


def html_correo(campania, nombre, base, url_baja=''):
    return render_to_string('correos/email.html', contexto_correo(campania, nombre, base, url_baja))


def armar_correo(campania, nombre, email, base, cliente_pk=None, connection=None):
    """El correo listo para enviar: HTML con su versión en texto y el enlace para darse de baja."""
    url_baja = f'{base}{reverse("correos:baja", args=[token_baja(cliente_pk)])}' if cliente_pk else ''
    ctx = contexto_correo(campania, nombre, base, url_baja)
    encabezados = {}
    if url_baja:
        # Gmail y otros muestran "Cancelar suscripción" junto al remitente
        encabezados = {'List-Unsubscribe': f'<{url_baja}>', 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'}
    correo = EmailMultiAlternatives(
        subject=personalizar(campania.asunto, nombre),
        body=render_to_string('correos/email.txt', ctx),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
        headers=encabezados,
        connection=connection,
    )
    correo.attach_alternative(render_to_string('correos/email.html', ctx), 'text/html')
    return correo
