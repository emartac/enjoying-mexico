"""Reduce y comprime las fotos de los tours para que el sitio cargue rápido.

Una foto de celular pesa 3–5 MB y mide 4000 px; en el sitio se ve, como mucho,
a lo ancho de la pantalla. Al subirla desde el panel se gira según la cámara
(EXIF), se reduce a MAX_LADO y se guarda como JPEG de buena calidad (las que
tienen transparencia se quedan en PNG).
"""
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile

# Lado más largo, en píxeles, según dónde se muestra la imagen
MAX_LADO = {
    'imagen_principal': 1920,   # portada del tour, a todo lo ancho
    'imagen_index': 1000,       # tarjeta del índice
    'imagen_incluye': 1400,
    'imagen_itinerario': 1400,
    'imagen': 1600,             # fotos del carrusel
}
CALIDAD_JPEG = 80
# Un JPEG que ya mide y pesa menos que esto se deja tal cual (recomprimir solo le quita calidad)
PESO_JPEG_OK = 350 * 1024


def _tiene_transparencia(img):
    if img.mode in ('RGBA', 'LA'):
        return img.getchannel('A').getextrema()[0] < 255
    return img.mode == 'P' and 'transparency' in img.info


def optimizar_bytes(datos, max_lado):
    """(bytes, extensión) de la imagen optimizada, o None si conviene dejarla como está."""
    from PIL import Image, ImageOps

    with Image.open(BytesIO(datos)) as img:
        if getattr(img, 'is_animated', False):
            return None
        formato = img.format
        girar = img.getexif().get(0x0112, 1) not in (1, None)  # orientación de la cámara
        grande = max(img.size) > max_lado
        if formato == 'JPEG' and not grande and not girar and len(datos) <= PESO_JPEG_OK:
            return None
        girada = ImageOps.exif_transpose(img) if girar else img.copy()
        if grande:
            girada.thumbnail((max_lado, max_lado), Image.LANCZOS)
        salida = BytesIO()
        if _tiene_transparencia(girada):
            girada.convert('RGBA').save(salida, 'PNG', optimize=True)
            ext = '.png'
        else:
            girada.convert('RGB').save(salida, 'JPEG', quality=CALIDAD_JPEG, optimize=True, progressive=True)
            ext = '.jpg'
    nuevo = salida.getvalue()
    # Si no se redujo ni se giró y no quedó más ligera, mejor la original
    if not grande and not girar and len(nuevo) >= len(datos):
        return None
    return nuevo, ext


def optimizar_subida(archivo, max_lado):
    """Optimiza un archivo recién subido (FieldFile aún sin guardar) antes de que se guarde."""
    if not archivo or getattr(archivo, '_committed', True):
        return
    try:
        archivo.seek(0)
        datos = archivo.read()
        resultado = optimizar_bytes(datos, max_lado)
    except Exception:  # si Pillow no puede con ella, se guarda como llegó
        archivo.seek(0)
        return
    if resultado is None:
        archivo.seek(0)
        return
    nuevo, ext = resultado
    nombre = Path(archivo.name).stem + ext
    # Guarda en el almacenamiento con el nombre que dicta upload_to (no guarda el modelo)
    archivo.save(nombre, ContentFile(nuevo), save=False)


def optimizar_guardada(instancia, campo, max_lado):
    """Optimiza una imagen que ya está guardada. Devuelve (KB antes, KB después) o None."""
    archivo = getattr(instancia, campo)
    if not archivo or not archivo.storage.exists(archivo.name):
        return None
    with archivo.open('rb') as f:
        datos = f.read()
    resultado = optimizar_bytes(datos, max_lado)
    if resultado is None:
        return None
    nuevo, ext = resultado
    viejo = archivo.name
    archivo.save(Path(viejo).stem + ext, ContentFile(nuevo), save=False)
    # Las copias de prueba de un tour (duplicar_tour) comparten archivos: se cambian todas
    type(instancia).objects.filter(**{campo: viejo}).update(**{campo: archivo.name})
    if archivo.name != viejo:
        archivo.storage.delete(viejo)
    return len(datos) // 1024, len(nuevo) // 1024
