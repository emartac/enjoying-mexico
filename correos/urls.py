from django.urls import path

from . import views

app_name = 'correos'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('nuevo/', views.nueva, name='nueva'),
    path('contar/', views.contar, name='contar'),
    path('baja/<str:token>/', views.baja, name='baja'),
    path('<int:pk>/', views.detalle, name='detalle'),
    path('<int:pk>/editar/', views.editar, name='editar'),
    path('<int:pk>/vista-previa/', views.vista_previa, name='vista_previa'),
    path('<int:pk>/prueba/', views.prueba, name='prueba'),
    path('<int:pk>/enviar/', views.iniciar, name='iniciar'),
    path('<int:pk>/lote/', views.lote, name='lote'),
    path('<int:pk>/duplicar/', views.duplicar, name='duplicar'),
    path('<int:pk>/eliminar/', views.eliminar, name='eliminar'),
]
