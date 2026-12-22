"""Copias de prueba de un tour, para ver cómo se ve el sitio con varios.

    python manage.py duplicar_tour                      # lista los tours y su slug
    python manage.py duplicar_tour <slug> --copias 5    # crea 5 copias "(prueba N)"
    python manage.py duplicar_tour --borrar             # borra todas las copias de prueba

Cada copia lleva fotos, fechas, itinerario y precios por habitación del original.
Las fechas se recorren (por defecto 14 días por copia) para que los filtros de mes
de la portada tengan variedad. Las fotos no se duplican: las copias usan los mismos
archivos, así que borrar las copias no afecta al tour original.
"""
import datetime
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from tours.models import DiaItinerario, FechaSalida, ImagenCarrusel, PrecioHabitacion, Tour

MARCA = re.compile(r' \(prueba \d+\)$')


class Command(BaseCommand):
    help = 'Crea (o borra) copias de prueba de un tour para ver varios en el sitio.'

    def add_arguments(self, parser):
        parser.add_argument('slug', nargs='?', help='Slug del tour a copiar (corre sin nada para verlos).')
        parser.add_argument('--copias', type=int, default=3, help='Cuántas copias crear (1 a 30). Por defecto 3.')
        parser.add_argument('--dias-entre', type=int, default=14,
                            help='Días que se recorren las fechas de cada copia. Por defecto 14.')
        parser.add_argument('--borrar', action='store_true', help='Borra todas las copias de prueba.')

    def handle(self, *args, **opciones):
        if opciones['borrar']:
            return self.borrar()
        if not opciones['slug']:
            return self.listar()
        if not 1 <= opciones['copias'] <= 30:
            raise CommandError('--copias debe estar entre 1 y 30.')
        try:
            original = Tour.objects.get(slug=opciones['slug'])
        except Tour.DoesNotExist:
            raise CommandError(f'No hay un tour con slug "{opciones["slug"]}". Corre el comando sin nada para ver la lista.')
        if MARCA.search(original.titulo):
            raise CommandError('Ese tour ya es una copia de prueba; copia el original.')

        siguiente = self.siguiente_numero(original.titulo)
        with transaction.atomic():
            for n in range(siguiente, siguiente + opciones['copias']):
                copia = self.copiar(original, n, datetime.timedelta(days=opciones['dias_entre'] * n))
                self.stdout.write(f'  {copia.titulo}  →  /tour/{copia.slug}/')
        self.stdout.write(self.style.SUCCESS(
            f'Listo: {opciones["copias"]} copia(s). Para quitarlas: python manage.py duplicar_tour --borrar'))

    def listar(self):
        tours = Tour.objects.order_by('titulo')
        if not tours:
            self.stdout.write('No hay tours todavía.')
            return
        self.stdout.write('Tours (usa el slug de la derecha):')
        for t in tours:
            prueba = '  [copia de prueba]' if MARCA.search(t.titulo) else ''
            self.stdout.write(f'  {t.titulo}  →  {t.slug}{prueba}')

    def borrar(self):
        copias = [t for t in Tour.objects.filter(titulo__contains='(prueba ') if MARCA.search(t.titulo)]
        for t in copias:
            t.delete()  # borra también sus fechas, fotos del carrusel, días y precios (no los archivos)
        self.stdout.write(self.style.SUCCESS(f'Se borraron {len(copias)} copia(s) de prueba.'))

    def siguiente_numero(self, titulo):
        usados = [int(m.group(1)) for t in Tour.objects.filter(titulo__startswith=titulo)
                  if (m := re.search(r' \(prueba (\d+)\)$', t.titulo))]
        return max(usados, default=0) + 1

    def copiar(self, original, n, desfase):
        copia = Tour.objects.get(pk=original.pk)
        copia.pk = None
        copia.id = None
        copia._state.adding = True
        copia.slug = ''  # se genera uno nuevo al guardar
        copia.titulo = f'{original.titulo} (prueba {n})'
        copia.save()
        FechaSalida.objects.bulk_create(
            FechaSalida(tour=copia, fecha=f.fecha + desfase) for f in original.fechas.all())
        ImagenCarrusel.objects.bulk_create(
            ImagenCarrusel(tour=copia, imagen=f.imagen.name, texto=f.texto, orden=f.orden)
            for f in original.carrusel.all())
        DiaItinerario.objects.bulk_create(
            DiaItinerario(tour=copia, dia=d.dia, titulo=d.titulo, actividades=d.actividades)
            for d in original.itinerario.all())
        PrecioHabitacion.objects.bulk_create(
            PrecioHabitacion(tour=copia, nombre=h.nombre, personas=h.personas, camas=h.camas,
                             costo=h.costo, costo_frecuente=h.costo_frecuente)
            for h in original.precios_habitacion.all())
        return copia
