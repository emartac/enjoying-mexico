"""Datos de contacto y de pago de Enjoying México.

Los usan la página de formas de pago (/reserva.html) y el PDF de cada tour:
si cambia una cuenta o un teléfono, se cambia solo aquí.
"""

from decimal import Decimal, ROUND_HALF_UP

SITIO = 'www.enjoyingmexico.org'
WHATSAPP = '525544652641'
TELEFONO = '55 4465 2641'
CORREO = 'info@enjoyingmexico.org'
OFICINA = 'Calle Valladolid #50, Roma Norte, Cuauhtémoc, CDMX'
HORARIO = 'Lunes a viernes de 10:00 a 18:00 h'
FACEBOOK = 'enjoyingmx'
INSTAGRAM = 'enjoying.mexico'
PAYPAL = 'paypal.me/enjoyingmx'
GOOGLE_MAPS = 'https://maps.app.goo.gl/m7bMQa9fnG3hkeBWA'  # perfil con las reseñas

TITULAR_CUENTAS = 'Adhara Jalpa Flores'

# logo: archivo dentro de /img/iconospagos/ del sitio público; color: el del texto en el PDF (RGB).
# En cada dato, 'copiar' es el valor sin espacios ni guiones (para el botón Copiar).
CUENTAS = [
    {'banco': 'BBVA', 'logo': 'bancomerlogo.png', 'color': (31, 96, 168), 'datos': [
        {'etiqueta': 'Cuenta', 'valor': '0470820490'},
        {'etiqueta': 'CLABE', 'valor': '012180004708204902'},
    ]},
    {'banco': 'Depósito en OXXO', 'logo': 'oxxo.png', 'color': (232, 140, 30), 'datos': [
        {'etiqueta': 'Tarjeta BBVA', 'valor': '4152 3142 9895 6692'},
    ]},
    {'banco': 'Santander', 'logo': 'santanderlogo.png', 'color': (204, 0, 0), 'datos': [
        {'etiqueta': 'Cuenta', 'valor': '23-00035585-9'},
        {'etiqueta': 'CLABE', 'valor': '014180230003558594'},
    ]},
]
for _cuenta in CUENTAS:
    for _dato in _cuenta['datos']:
        _dato['copiar'] = _dato['valor'].replace(' ', '').replace('-', '')

# Pago a meses con tarjeta: comisión bancaria (%) que se suma al precio según los meses.
COMISION_MESES = (
    (3, Decimal('11')),
    (6, Decimal('15.5')),
    (9, Decimal('19.5')),
    (12, Decimal('22')),
)


def pagos_a_meses(costo):
    """[{'n', 'comision', 'cuota', 'total'}]: el precio más la comisión, dividido entre los
    meses y redondeado al peso más cercano (480.63 → 481, 250.06 → 250)."""
    costo = Decimal(costo or 0)
    pagos = []
    for n, comision in COMISION_MESES:
        cuota = (costo * (100 + comision) / 100 / n).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        pagos.append({'n': n, 'comision': comision, 'cuota': cuota, 'total': cuota * n})
    return pagos
