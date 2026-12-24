"""Límite de intentos de inicio de sesión (panel en /login/ y admin en /admin/).

Tras LIMITE_USUARIO contraseñas equivocadas para un mismo usuario, o
LIMITE_IP desde una misma conexión, el acceso se bloquea BLOQUEO_MINUTOS
(contados desde el último intento fallido), aunque después pongan la contraseña
correcta. Los contadores viven en la caché 'login' (archivos en disco, para
que todos los procesos del servidor compartan la cuenta).
"""
import hashlib
import logging

from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import caches
from django.core.exceptions import ValidationError

LIMITE_USUARIO = 5
LIMITE_IP = 20
BLOQUEO_MINUTOS = 15

MENSAJE_BLOQUEO = (f'Demasiados intentos fallidos. Por seguridad el acceso queda bloqueado '
                   f'{BLOQUEO_MINUTOS} minutos; espera y vuelve a intentarlo.')

logger = logging.getLogger('seguridad')


def ip_cliente(request):
    """IP real del visitante: en PythonAnywhere llega en X-Real-IP (lo pone su proxy)."""
    if request is None:
        return ''
    meta = request.META
    ip = meta.get('HTTP_X_REAL_IP', '').strip()
    if not ip:
        reenviada = meta.get('HTTP_X_FORWARDED_FOR', '')
        # El último de la lista lo agregó el proxy; los anteriores los pudo inventar el cliente
        ip = reenviada.split(',')[-1].strip() if reenviada else ''
    return ip or meta.get('REMOTE_ADDR', '')


def _claves(usuario, ip):
    usuario = (usuario or '').strip().lower()
    claves = []
    if usuario:
        claves.append(('usuario', 'login:u:' + hashlib.sha256(usuario.encode()).hexdigest(), LIMITE_USUARIO))
    if ip:
        claves.append(('ip', 'login:ip:' + hashlib.sha256(ip.encode()).hexdigest(), LIMITE_IP))
    return claves


def bloqueado(usuario, ip):
    cache = caches['login']
    return any(cache.get(clave, 0) >= limite for _, clave, limite in _claves(usuario, ip))


def registrar_fallo(usuario, ip):
    cache = caches['login']
    for tipo, clave, limite in _claves(usuario, ip):
        n = cache.get(clave, 0) + 1
        cache.set(clave, n, BLOQUEO_MINUTOS * 60)
        if n == limite:
            logger.warning('Inicio de sesión bloqueado %s min (%s): usuario=%r ip=%s',
                           BLOQUEO_MINUTOS, tipo, usuario, ip)


def limpiar(usuario, ip):
    caches['login'].delete_many([clave for _, clave, _ in _claves(usuario, ip)])


class LimiteIntentosMixin:
    """Agrega el límite de intentos a un formulario de inicio de sesión de Django."""
    bloqueado = False

    def clean(self):
        usuario = self.cleaned_data.get('username')
        ip = ip_cliente(self.request)
        if bloqueado(usuario, ip):
            self.bloqueado = True
            raise ValidationError(MENSAJE_BLOQUEO, code='bloqueado')
        try:
            datos = super().clean()
        except ValidationError:
            if usuario and self.cleaned_data.get('password'):
                registrar_fallo(usuario, ip)
            raise
        limpiar(usuario, ip)
        return datos


class LoginForm(LimiteIntentosMixin, AuthenticationForm):
    pass


class AdminLoginForm(LimiteIntentosMixin, AdminAuthenticationForm):
    pass
