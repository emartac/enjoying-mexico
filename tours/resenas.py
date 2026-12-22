"""Reseñas de Google Maps para el sitio público (Places API New).

Se consultan a Google como máximo una vez al día por proceso y se muestran solo las
de 5 estrellas con texto. Google entrega a lo más 5 reseñas (las que él considera
más relevantes). Si no hay clave o Google falla, se devuelve None y la sección no aparece.
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

from . import empresa

log = logging.getLogger(__name__)

URL_LUGAR = 'https://places.googleapis.com/v1/places/{}'
URL_BUSQUEDA = 'https://places.googleapis.com/v1/places:searchText'
CLAVE_CACHE = 'resenas_google'
DURACION_CACHE = 60 * 60 * 24       # un día
DURACION_CACHE_ERROR = 60 * 60      # si Google falla, se reintenta en una hora
TIEMPO_ESPERA = 6                   # segundos; la portada no debe quedarse esperando


def _pedir(url, cuerpo=None, campos=''):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    peticion = urllib.request.Request(url, data=datos, headers={
        'X-Goog-Api-Key': settings.GOOGLE_PLACES_API_KEY,
        'X-Goog-FieldMask': campos,
        'Content-Type': 'application/json',
    })
    with urllib.request.urlopen(peticion, timeout=TIEMPO_ESPERA) as respuesta:
        return json.loads(respuesta.read().decode())


def _limpiar(lugar):
    resenas = []
    for r in lugar.get('reviews', []):
        texto = ((r.get('text') or r.get('originalText') or {}).get('text') or '').strip()
        if r.get('rating') != 5 or not texto:
            continue
        autor = r.get('authorAttribution') or {}
        resenas.append({
            'autor': autor.get('displayName') or 'Viajero de Google',
            'autor_url': autor.get('uri', ''),
            'foto': autor.get('photoUri', ''),
            'texto': texto,
            'cuando': r.get('relativePublishTimeDescription', ''),
            'url': r.get('googleMapsUri') or autor.get('uri', ''),
        })
    return {
        'calificacion': lugar.get('rating'),
        'total': lugar.get('userRatingCount'),
        'url': empresa.GOOGLE_MAPS,
        'resenas': resenas,
    }


def obtener_resenas():
    """{'calificacion', 'total', 'url', 'resenas': [...]} o None si no hay qué mostrar."""
    if not (settings.GOOGLE_PLACES_API_KEY and settings.GOOGLE_PLACE_ID):
        return None
    datos = cache.get(CLAVE_CACHE)
    if datos is None:
        try:
            lugar = _pedir(URL_LUGAR.format(urllib.parse.quote(settings.GOOGLE_PLACE_ID)) + '?languageCode=es',
                           campos='rating,userRatingCount,reviews')
            datos = _limpiar(lugar)
            cache.set(CLAVE_CACHE, datos, DURACION_CACHE)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning('No se pudieron obtener las reseñas de Google: %s', e)
            datos = {}
            cache.set(CLAVE_CACHE, datos, DURACION_CACHE_ERROR)
    return datos if datos and datos['resenas'] else None


def buscar_lugares(texto):
    """Lugares de Google que coinciden con el texto: [(place_id, nombre, dirección)]."""
    respuesta = _pedir(URL_BUSQUEDA, {'textQuery': texto, 'languageCode': 'es'},
                       campos='places.id,places.displayName,places.formattedAddress')
    return [(p['id'], (p.get('displayName') or {}).get('text', ''), p.get('formattedAddress', ''))
            for p in respuesta.get('places', [])]
