"""Acomodo de viajeros en las camionetas de un viaje (página de arrastrar y soltar)."""


def viajeros_del_viaje(viaje):
    """Viajeros de reservaciones no canceladas, en el orden en que se apartaron."""
    from reservaciones.models import ClienteReservacion
    return (ClienteReservacion.objects
            .filter(reservacion__viaje=viaje)
            .exclude(reservacion__estado='cancelada')
            .select_related('cliente', 'reservacion')
            .order_by('reservacion__creado', 'reservacion_id', '-es_titular', 'pk'))


def estado_tablero(viaje):
    """Lo que necesita la página: camionetas y viajeros con la camioneta de cada uno."""
    camionetas = list(viaje.camionetas.all())
    ids = {c.pk for c in camionetas}
    return {
        'camionetas': [{'id': c.pk, 'nombre': c.nombre, 'asientos': c.asientos,
                        'coordinador': c.coordinador, 'operador': c.operador}
                       for c in camionetas],
        'viajeros': [{
            'id': cr.pk,
            'nombre': str(cr.cliente),
            'telefono': cr.cliente.telefono or '',
            'titular': cr.es_titular,
            'reservacion': cr.reservacion_id,
            'codigo': cr.reservacion.codigo,
            'estado': cr.reservacion.estado,
            # Si la reservación se cambió de viaje, su camioneta anterior ya no cuenta
            'camioneta': cr.camioneta_id if cr.camioneta_id in ids else None,
        } for cr in viajeros_del_viaje(viaje)],
    }


def camioneta_para(reservacion):
    """Camioneta para un viajero nuevo de la reservación: la de sus acompañantes (las familias
    no se separan); si no, la primera con lugar. None si todas están llenas ("Sin asignar")."""
    from collections import Counter
    from reservaciones.models import ClienteReservacion
    from .models import Camioneta
    viaje_id = reservacion.viaje_id
    companero = (ClienteReservacion.objects
                 .filter(reservacion_id=reservacion.pk, camioneta__viaje_id=viaje_id)
                 .values_list('camioneta_id', flat=True).first())
    if companero:
        return Camioneta.objects.get(pk=companero)
    camionetas = list(Camioneta.objects.filter(viaje_id=viaje_id))
    ocupados = Counter(ClienteReservacion.objects
                       .filter(camioneta__in=camionetas).exclude(reservacion__estado='cancelada')
                       .values_list('camioneta_id', flat=True))
    return next((c for c in camionetas if not c.asientos or ocupados[c.pk] < c.asientos), None)


def sin_asignar(viaje):
    """Cuántos viajeros faltan por acomodar (0 si el viaje no tiene camionetas)."""
    camionetas = list(viaje.camionetas.values_list('pk', flat=True))
    if not camionetas:
        return 0
    return viajeros_del_viaje(viaje).exclude(camioneta_id__in=camionetas).count()


def repartir(viaje):
    """Acomoda a los que faltan sin separar reservaciones: cada una va a la primera
    camioneta donde cabe completa; si en ninguna cabe, a la que tenga más lugares."""
    from collections import Counter, OrderedDict
    camionetas = list(viaje.camionetas.all())
    if not camionetas:
        return 0
    ids = {c.pk for c in camionetas}
    viajeros = list(viajeros_del_viaje(viaje))
    ocupados = Counter(cr.camioneta_id for cr in viajeros if cr.camioneta_id in ids)
    pendientes = OrderedDict()
    for cr in viajeros:
        if cr.camioneta_id not in ids:
            pendientes.setdefault(cr.reservacion_id, []).append(cr)

    def libres(c):
        return float('inf') if not c.asientos else c.asientos - ocupados[c.pk]

    acomodados = 0
    for grupo in pendientes.values():
        destino = next((c for c in camionetas if libres(c) >= len(grupo)), None)
        destino = destino or max(camionetas, key=libres)
        for cr in grupo:
            cr.camioneta = destino
            cr.save(update_fields=['camioneta'])
        ocupados[destino.pk] += len(grupo)
        acomodados += len(grupo)
    return acomodados
