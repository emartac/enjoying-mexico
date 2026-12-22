"""Busca el Place ID de Google del negocio, para configurar GOOGLE_PLACE_ID.

Uso: python manage.py buscar_place_id "Enjoying México Valladolid 50 Roma Norte"
"""
import json
import urllib.error

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from tours.resenas import buscar_lugares


class Command(BaseCommand):
    help = 'Busca el Place ID de Google Maps de un negocio (para las reseñas del sitio).'

    def add_arguments(self, parser):
        parser.add_argument('texto', help='Nombre y dirección del negocio, entre comillas.')

    def handle(self, *args, **opciones):
        if not settings.GOOGLE_PLACES_API_KEY:
            raise CommandError('Falta GOOGLE_PLACES_API_KEY en el archivo .env.')
        try:
            lugares = buscar_lugares(opciones['texto'])
        except urllib.error.HTTPError as e:
            # Google explica el motivo en el cuerpo (API no activada, clave restringida, sin facturación...)
            try:
                detalle = json.loads(e.read().decode()).get('error', {}).get('message', '')
            except Exception:
                detalle = ''
            raise CommandError(f'Google respondió con un error {e.code}: {detalle or e.reason}')
        except Exception as e:
            raise CommandError(f'No se pudo consultar a Google: {e}')
        if not lugares:
            self.stdout.write('No se encontró ningún lugar. Prueba con otro texto.')
            return
        for place_id, nombre, direccion in lugares:
            self.stdout.write(f'{nombre} — {direccion}\n  GOOGLE_PLACE_ID={place_id}\n')
        self.stdout.write('Copia la línea GOOGLE_PLACE_ID=... del lugar correcto a tu archivo .env.')
