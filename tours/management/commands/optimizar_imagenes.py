"""Reduce y comprime las fotos de los tours que ya están subidas.

    python manage.py optimizar_imagenes            # muestra cuánto se ahorraría, sin cambiar nada
    python manage.py optimizar_imagenes --aplicar  # las optimiza

Las fotos nuevas ya se optimizan solas al subirlas desde el panel; esto es para
las que se subieron antes. Cada foto optimizada queda con un nombre nuevo y la
original se borra.
"""
from django.core.management.base import BaseCommand

from tours.imagenes import MAX_LADO, optimizar_bytes, optimizar_guardada
from tours.models import ImagenCarrusel, Tour

CAMPOS = [
    (Tour, ('imagen_principal', 'imagen_index', 'imagen_incluye', 'imagen_itinerario')),
    (ImagenCarrusel, ('imagen',)),
]


class Command(BaseCommand):
    help = 'Reduce y comprime las fotos de los tours ya subidas (sin --aplicar solo muestra el ahorro).'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Optimiza las fotos (si no, solo calcula).')

    def handle(self, *args, aplicar=False, **opciones):
        antes_total = despues_total = cambiadas = 0
        vistas = set()
        for modelo, campos in CAMPOS:
            for obj in modelo.objects.all():
                for campo in campos:
                    archivo = getattr(obj, campo)
                    if not archivo or archivo.name in vistas:
                        continue
                    vistas.add(archivo.name)
                    nombre = archivo.name
                    try:
                        if aplicar:
                            resultado = optimizar_guardada(obj, campo, MAX_LADO[campo])
                        else:
                            resultado = self._calcular(archivo, MAX_LADO[campo])
                    except Exception as e:
                        self.stderr.write(f'  ✗ {nombre}: {e}')
                        continue
                    if resultado is None:
                        continue
                    antes, despues = resultado
                    antes_total += antes
                    despues_total += despues
                    cambiadas += 1
                    self.stdout.write(f'  {nombre}: {antes:,} KB → {despues:,} KB')

        if not cambiadas:
            self.stdout.write(self.style.SUCCESS('Todas las fotos ya están optimizadas.'))
            return
        resumen = (f'{cambiadas} foto(s): {antes_total / 1024:,.1f} MB → {despues_total / 1024:,.1f} MB '
                   f'(ahorro de {(antes_total - despues_total) / 1024:,.1f} MB)')
        if aplicar:
            self.stdout.write(self.style.SUCCESS(f'Listo. {resumen}'))
        else:
            self.stdout.write(self.style.WARNING(
                f'{resumen}. No se cambió nada: corre otra vez con --aplicar para optimizarlas.'))

    @staticmethod
    def _calcular(archivo, max_lado):
        if not archivo.storage.exists(archivo.name):
            return None
        with archivo.open('rb') as f:
            datos = f.read()
        resultado = optimizar_bytes(datos, max_lado)
        if resultado is None:
            return None
        return len(datos) // 1024, len(resultado[0]) // 1024
