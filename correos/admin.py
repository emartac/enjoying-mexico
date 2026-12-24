from django.contrib import admin

from .models import Campania, Envio


class EnvioInline(admin.TabularInline):
    model = Envio
    extra = 0
    can_delete = False
    fields = ['nombre', 'email', 'estado', 'enviado', 'error']
    readonly_fields = fields


@admin.register(Campania)
class CampaniaAdmin(admin.ModelAdmin):
    list_display = ['asunto', 'estado', 'creada', 'creada_por', 'terminada']
    list_filter = ['estado']
    search_fields = ['asunto', 'mensaje']
    readonly_fields = ['creada', 'creada_por', 'terminada']
    inlines = [EnvioInline]
