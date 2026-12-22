"""Datos de contacto y de pago de Enjoying México.

Los usan la página de formas de pago (/reserva.html) y el PDF de cada tour:
si cambia una cuenta o un teléfono, se cambia solo aquí.
"""

SITIO = 'www.enjoyingmexico.org'
WHATSAPP = '525544652641'
TELEFONO = '55 4465 2641'
CORREO = 'info@enjoyingmexico.org'
OFICINA = 'Calle Valladolid #50, Roma Norte, Cuauhtémoc, CDMX'
HORARIO = 'Lunes a viernes de 10:00 a 18:00 h'
FACEBOOK = 'enjoyingmx'
INSTAGRAM = 'enjoying.mexico'
PAYPAL = 'paypal.me/enjoyingmx'

TITULAR_CUENTAS = 'Adhara Jalpa Flores'

# logo: archivo dentro de /img/iconospagos/ del sitio público.
# En cada dato, 'copiar' es el valor sin espacios ni guiones (para el botón Copiar).
CUENTAS = [
    {'banco': 'BBVA', 'logo': 'bancomerlogo.png', 'datos': [
        {'etiqueta': 'Cuenta', 'valor': '0470820490'},
        {'etiqueta': 'CLABE', 'valor': '012180004708204902'},
    ]},
    {'banco': 'Depósito en OXXO', 'logo': 'oxxo.png', 'datos': [
        {'etiqueta': 'Tarjeta BBVA', 'valor': '4152 3142 9895 6692'},
    ]},
    {'banco': 'Santander', 'logo': 'santanderlogo.png', 'datos': [
        {'etiqueta': 'Cuenta', 'valor': '23-00035585-9'},
        {'etiqueta': 'CLABE', 'valor': '014180230003558594'},
    ]},
]
for _cuenta in CUENTAS:
    for _dato in _cuenta['datos']:
        _dato['copiar'] = _dato['valor'].replace(' ', '').replace('-', '')
