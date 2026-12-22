"""Busca el Place ID de Google del negocio, para configurar GOOGLE_PLACE_ID.

Uso: python manage.py buscar_place_id "Enjoying México Valladolid 50 Roma Norte"
"""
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
        except Exception as e:
            raise CommandError(f'Google respondió con un error: {e}')
        if not lugares:
            self.stdout.write('No se encontró ningún lugar. Prueba con otro texto.')
            return
        for place_id, nombre, direccion in lugares:
            self.stdout.write(f'{nombre} — {direccion}\n  GOOGLE_PLACE_ID={place_id}\n')
        self.stdout.write('Copia la línea GOOGLE_PLACE_ID=... del lugar correcto a tu archivo .env.')
