from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.views import LoginView
from django.views.generic import RedirectView
from .seguridad import AdminLoginForm, LoginForm
from .views import limpiar_datos, serve_sitio_publico, tablero

# El admin también usa el límite de intentos de inicio de sesión
admin.site.login_form = AdminLoginForm

urlpatterns = [
    path('admin/', admin.site.urls),

    # Autenticación (el login con límite de intentos va antes que las rutas de Django)
    path('login/', LoginView.as_view(authentication_form=LoginForm), name='login'),
    path('', include('django.contrib.auth.urls')),

    # Inicio del sistema — tablero con próximas salidas, saldos y pagos
    path('panel/', tablero, name='home'),
    path('panel/borrar-datos/', limpiar_datos, name='limpiar_datos'),

    # Apps del sistema de reservas
    path('clientes/', include('clientes.urls', namespace='clientes')),
    path('hoteles/', include('hoteles.urls', namespace='hoteles')),
    path('viajes/', include('viajes.urls', namespace='viajes')),
    path('reservaciones/', include('reservaciones.urls', namespace='reservaciones')),
    path('correos/', include('correos.urls', namespace='correos')),  # correos masivos a clientes

    # El índice estático viejo (enlazado desde "VIAJES" en las páginas antiguas)
    # redirige al índice dinámico
    path('index.html', RedirectView.as_view(url='/', permanent=False)),

    # Tours (índice dinámico + panel + detalle)
    path('', include('tours.urls', namespace='tours')),

    # Sitio estático (páginas HTML antiguas y assets) — SIEMPRE AL FINAL
    re_path(r'^(?P<path>.+)$', serve_sitio_publico, name='sitio_publico_archivo'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
