from django.db import migrations


class Migration(migrations.Migration):
    """El PDF del tour lo genera el sitio: ya no se sube uno a mano."""

    dependencies = [
        ('tours', '0007_tour_anticipo'),
    ]

    operations = [
        migrations.RemoveField(model_name='tour', name='pdf_info'),
    ]
