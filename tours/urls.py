from django.urls import path
from django.views.generic import TemplateView
from . import empresa, views

app_name = 'tours'

urlpatterns = [
    # Índice público (reemplaza al estático)
    path('', views.IndexView.as_view(), name='index'),

    # Páginas informativas: conservan la dirección de las páginas HTML viejas,
    # que están enlazadas desde los correos, el pase de abordar y redes sociales
    path('nosotros.html', TemplateView.as_view(template_name='tours/public/nosotros.html'), name='nosotros'),
    path('reserva.html', TemplateView.as_view(
        template_name='tours/public/reserva.html',
        extra_context={'cuentas': empresa.CUENTAS, 'titular_cuentas': empresa.TITULAR_CUENTAS,
                       'comision_meses': empresa.COMISION_MESES},
    ), name='reserva'),
    path('terminos.html', TemplateView.as_view(template_name='tours/public/terminos.html'), name='terminos'),

    # Detalle público de un tour
    path('tour/<slug:slug>/', views.TourDetailView.as_view(), name='detalle'),
    path('tour/<slug:slug>/informacion.pdf', views.tour_pdf, name='pdf'),

    # Panel de administración de tours
    path('tours/panel/', views.TourPanelListView.as_view(), name='panel_lista'),
    path('tours/panel/nuevo/', views.tour_crear, name='crear'),
    path('tours/panel/<slug:slug>/editar/', views.tour_editar, name='editar'),
    path('tours/panel/<slug:slug>/eliminar/', views.tour_eliminar, name='eliminar'),
    path('tours/panel/<slug:slug>/carrusel/', views.carrusel_manage, name='carrusel'),
    path('tours/panel/<slug:slug>/itinerario/', views.itinerario_manage, name='itinerario'),
    path('tours/panel/<slug:slug>/itinerario/nuevo/', views.dia_crear, name='dia_crear'),
    path('tours/panel/<slug:slug>/itinerario/<int:dia_pk>/editar/', views.dia_editar, name='dia_editar'),
    path('tours/panel/<slug:slug>/itinerario/<int:dia_pk>/eliminar/', views.dia_eliminar, name='dia_eliminar'),
]
