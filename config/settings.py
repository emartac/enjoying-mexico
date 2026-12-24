from pathlib import Path
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost').split(',')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'crispy_forms',
    'crispy_bootstrap5',
    'clientes',
    'hoteles',
    'viajes',
    'reservaciones',
    'tours',
    'correos',
]

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Archivos privados (comprobantes de pago): fuera de MEDIA_ROOT para que no se
# publiquen como estáticos; solo se sirven a usuarios con sesión iniciada
PRIVATE_MEDIA_ROOT = config('PRIVATE_MEDIA_ROOT', default=str(BASE_DIR / 'archivos_privados'))

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

if config('USE_SQLITE', default=True, cast=bool):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': config('DB_NAME', default='turismo_db'),
            'USER': config('DB_USER', default='postgres'),
            'PASSWORD': config('DB_PASSWORD', default='postgres'),
            'HOST': config('DB_HOST', default='localhost'),
            'PORT': config('DB_PORT', default='5432'),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'es-mx'
TIME_ZONE = 'America/Mexico_City'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
# Solo si existe: el proyecto no tiene estáticos propios y así no sale el aviso W004
STATICFILES_DIRS = [d for d in [BASE_DIR / 'static'] if d.is_dir()]
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Ruta al sitio HTML estático (Enjoying México público)
# En local: coloca el sitio en turismo/sitio_publico/
# En PythonAnywhere: ajusta esta ruta con la ubicación real
STATIC_SITE_ROOT = config(
    'STATIC_SITE_ROOT',
    default=str(BASE_DIR / 'sitio_publico'),
)

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Cachés: la normal (memoria) y 'login', en archivos para que todos los procesos
# del servidor compartan los intentos fallidos de inicio de sesión (config/seguridad.py)
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
    'login': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': config('CACHE_LOGIN_DIR', default=str(BASE_DIR / 'cache_login')),
    },
}

# HTTPS: en producción (DEBUG=False) las cookies de sesión y de formularios solo
# viajan cifradas, y el navegador recuerda usar siempre https (HSTS). La
# redirección de http a https la hace PythonAnywhere ("Force HTTPS" en la pestaña Web).
HTTPS = config('HTTPS', default=not DEBUG, cast=bool)
if HTTPS:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = config('HSTS_SEGUNDOS', default=60 * 60 * 24 * 30, cast=int)

CRISPY_ALLOWED_TEMPLATE_PACKS = 'bootstrap5'
CRISPY_TEMPLATE_PACK = 'bootstrap5'

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/panel/'
LOGOUT_REDIRECT_URL = '/login/'

EMAIL_BACKEND = config('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
# Copia oculta (CCO) de las confirmaciones y los pases de abordaje. Vacío = sin copia.
EMAIL_COPIA_RESERVACIONES = config('EMAIL_COPIA_RESERVACIONES', default='reservaciones@enjoyingmexico.org')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='Enjoying Mexico <noreply@enjoyingmexico.com>')

# Reseñas de Google Maps en el sitio público (tours/resenas.py).
# Sin clave, la sección de reseñas no aparece. El Place ID se obtiene con:
#   python manage.py buscar_place_id "Enjoying México Valladolid 50 Roma Norte"
GOOGLE_PLACES_API_KEY = config('GOOGLE_PLACES_API_KEY', default='')
GOOGLE_PLACE_ID = config('GOOGLE_PLACE_ID', default='')
