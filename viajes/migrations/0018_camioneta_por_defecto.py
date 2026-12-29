from django.db import migrations


def crear_camioneta_por_defecto(apps, schema_editor):
    """A los viajes sin camioneta les crea "Camioneta 1" con todos sus viajeros adentro."""
    Viaje = apps.get_model('viajes', 'Viaje')
    Camioneta = apps.get_model('viajes', 'Camioneta')
    ClienteReservacion = apps.get_model('reservaciones', 'ClienteReservacion')
    for viaje in Viaje.objects.filter(camionetas__isnull=True):
        camioneta = Camioneta.objects.create(viaje=viaje, nombre='Camioneta 1', orden=1)
        ClienteReservacion.objects.filter(reservacion__viaje=viaje, camioneta__isnull=True).update(camioneta=camioneta)


class Migration(migrations.Migration):

    dependencies = [
        ('viajes', '0017_camioneta_coordinador'),
        ('reservaciones', '0008_clientereservacion_camioneta'),
    ]

    operations = [
        migrations.RunPython(crear_camioneta_por_defecto, migrations.RunPython.noop),
    ]
