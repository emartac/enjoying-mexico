import os
import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import redirect


def serve_sitio_publico(request, path=''):
    """Sirve los archivos del sitio HTML estático público."""
    raiz = getattr(settings, 'STATIC_SITE_ROOT', '')
    if not raiz or not Path(raiz).is_dir():
        raise Http404
    site_root = Path(raiz).resolve()

    # Página raíz → index.html
    if not path:
        path = 'index.html'

    # Seguridad: nada de archivos ocultos (.git, .env…) ni rutas con "..", y la
    # ruta final (ya resueltos los enlaces) tiene que quedar dentro de la carpeta
    partes = path.replace('\\', '/').split('/')
    if any(p.startswith('.') for p in partes):
        raise Http404
    full_path = (site_root / path).resolve()
    if not full_path.is_relative_to(site_root):
        raise Http404

    # Si es directorio, intentar index.html dentro
    if full_path.is_dir():
        full_path = full_path / 'index.html'

    if not full_path.is_file():
        # Las páginas de viajes viejos se borraron; sus enlaces (compartidos en
        # redes o indexados en Google) llevan al índice de viajes
        if path.endswith('.html'):
            return redirect('/')
        raise Http404

    content_type, _ = mimetypes.guess_type(str(full_path))
    content_type = content_type or 'application/octet-stream'

    # Imágenes, estilos, etc.: el navegador las guarda un día y después solo
    # pregunta si cambiaron (responde 304 sin volver a mandar el archivo)
    from django.http import HttpResponseNotModified
    from django.utils.http import http_date
    from django.views.static import was_modified_since
    modificado = full_path.stat().st_mtime
    if not content_type.startswith('text/html'):
        if not was_modified_since(request.META.get('HTTP_IF_MODIFIED_SINCE'), modificado):
            return HttpResponseNotModified()
    respuesta = FileResponse(open(full_path, 'rb'), content_type=content_type)
    if not content_type.startswith('text/html'):
        respuesta['Last-Modified'] = http_date(modificado)
        respuesta['Cache-Control'] = 'public, max-age=86400'
    return respuesta


# ── Tablero de inicio del panel ─────────────────────────────────────────────

from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def tablero(request):
    import datetime
    from decimal import Decimal
    from django.db.models import Prefetch, Sum
    from reservaciones.models import Reservacion, ClienteReservacion, Pago
    from reservaciones.resumen import anotar_finanzas, ocupacion_viaje
    from viajes.models import Viaje

    hoy = datetime.date.today()

    # Próximas salidas (incluye viajes en curso)
    proximos = list(Viaje.objects.filter(activo=True, fecha_regreso__gte=hoy).order_by('fecha_salida')[:6])
    for v in proximos:
        v.viajeros, v.cupo = ocupacion_viaje(v)
        v.dias_faltan = (v.fecha_salida - hoy).days
        v.saldo_pendiente = sum((r.fin_saldo for r in anotar_finanzas(list(v.reservaciones.exclude(estado='cancelada')))),
                                Decimal(0))
        # Precio normal y de viajero frecuente (por persona)
        if v.es_viaje_dia:
            v.lista_precios = [('Por persona', v.precio_por_persona, v.precio_frecuente)] if v.precio_por_persona else []
        else:
            v.lista_precios = [
                (p.tipo_habitacion.nombre, p.precio_por_persona, p.precio_frecuente)
                for p in sorted(v.precios.select_related('tipo_habitacion'),
                                key=lambda p: (p.tipo_habitacion.capacidad, p.tipo_habitacion.nombre))
            ]

    # Saldos por cobrar en viajes que aún no terminan, del más cercano al más lejano
    activas = anotar_finanzas(list(
        Reservacion.objects
        .filter(viaje__fecha_regreso__gte=hoy)
        .exclude(estado='cancelada')
        .select_related('viaje')
        .prefetch_related(Prefetch(
            'clientes_reservacion',
            queryset=ClienteReservacion.objects.filter(es_titular=True).select_related('cliente'),
            to_attr='titulares'))
        .order_by('viaje__fecha_salida', 'creado')
    ))
    con_saldo = [r for r in activas if r.fin_saldo > 0]

    inicio_mes = hoy.replace(day=1)
    cobrado_mes = (Pago.objects.filter(estado='completado', fecha__gte=inicio_mes, fecha__lte=hoy)
                   .aggregate(t=Sum('monto'))['t'] or Decimal(0))

    contexto = {
        'hoy': hoy,
        'proximos': proximos,
        'con_saldo': con_saldo[:10],
        'num_con_saldo': len(con_saldo),
        'total_por_cobrar': sum((r.fin_saldo for r in con_saldo), Decimal(0)),
        'cobrado_mes': cobrado_mes,
        'reservaciones_activas': len(activas),
        'pendientes_confirmar': sum(1 for r in activas if r.estado == 'pendiente'),
        'ultimos_pagos': (Pago.objects.select_related('reservacion__viaje')
                          .order_by('-fecha', '-creado')[:8]),
        'ultimas_reservaciones': (Reservacion.objects.select_related('viaje')
                                  .prefetch_related(Prefetch(
                                      'clientes_reservacion',
                                      queryset=ClienteReservacion.objects.filter(es_titular=True).select_related('cliente'),
                                      to_attr='titulares'))
                                  .order_by('-creado')[:6]),
    }
    return render(request, 'tablero.html', contexto)


# ── Borrar datos de operación y reiniciar IDs (solo superusuarios) ──────────

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test

PALABRA_CONFIRMACION = 'BORRAR'


def _modelos_a_limpiar():
    """En orden de borrado: primero lo que depende de lo demás (hay PROTECT)."""
    from reservaciones.models import Reservacion, ClienteReservacion, Pago
    from viajes.models import (Viaje, ViajeHabitacion, StaffViaje, PuntoAbordaje,
                               ViajeHabitacionPrecio)
    from clientes.models import Cliente
    from hoteles.models import Habitacion
    return [
        ('Reservaciones', Reservacion, [ClienteReservacion, Pago]),
        ('Viajes', Viaje, [ViajeHabitacion, StaffViaje, PuntoAbordaje, ViajeHabitacionPrecio]),
        ('Clientes', Cliente, []),
        ('Habitaciones', Habitacion, []),
    ]


def _reiniciar_ids(modelos):
    """Hace que el siguiente registro de cada tabla tenga el ID 1 (SQLite o PostgreSQL)."""
    from django.core.management.color import no_style
    from django.db import connection
    with connection.cursor() as cursor:
        secuencias = []
        for m in modelos:
            secuencias += connection.introspection.get_sequences(
                cursor, m._meta.db_table, m._meta.local_fields)
        for sql in connection.ops.sequence_reset_by_name_sql(no_style(), secuencias):
            cursor.execute(sql)


@login_required
@user_passes_test(lambda u: u.is_superuser)
def limpiar_datos(request):
    from django.db import transaction
    grupos = _modelos_a_limpiar()

    if request.method == 'POST':
        if request.POST.get('confirmacion', '').strip() != PALABRA_CONFIRMACION:
            messages.error(request, f'No se borró nada: escribe {PALABRA_CONFIRMACION} para confirmar.')
            return redirect('limpiar_datos')
        with transaction.atomic():
            borrados = {nombre: modelo.objects.all().delete()[1].get(modelo._meta.label, 0)
                        for nombre, modelo, _ in grupos}
            _reiniciar_ids([m for _, modelo, dependientes in grupos for m in [modelo, *dependientes]])
        resumen = ', '.join(f'{n} {nombre.lower()}' for nombre, n in borrados.items())
        messages.success(request, f'Datos borrados: {resumen}. Los IDs vuelven a empezar en 1.')
        return redirect('home')

    conteos = [(nombre, modelo.objects.count()) for nombre, modelo, _ in grupos]
    return render(request, 'limpiar_datos.html', {
        'conteos': conteos,
        'total': sum(n for _, n in conteos),
        'palabra': PALABRA_CONFIRMACION,
    })
