import re
from django import forms
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Row, Column, Fieldset, Submit, ButtonHolder, HTML
from .models import Tour, separar_punto_salida


# Filas "lugar + hora" de los puntos de salida; el JavaScript del editor las arma a partir del campo
# oculto lugar_salida y, al guardar, las vuelve a escribir ahí (una línea "Lugar - HH:MM" por punto)
PUNTOS_SALIDA_HTML = '''
<div class="mb-3" id="puntos-salida">
  <label class="form-label">Puntos de salida<span class="asteriskField">*</span></label>
  <div class="form-text mt-0 mb-2">Cada punto con su hora de salida. Se muestran en este orden en el sitio y en el PDF.</div>
  {{ form.puntos_iniciales|json_script:"puntos-iniciales" }}
  <div id="lista-puntos"></div>
  <button type="button" class="btn btn-sm btn-outline-secondary" id="btn-add-punto"><i class="bi bi-plus-lg me-1"></i>Agregar punto</button>
  {% for error in form.lugar_salida.errors %}<div class="text-danger small mt-2">{{ error }}</div>{% endfor %}
</div>
<template id="plantilla-punto">
  <div class="row g-2 mb-2 punto-fila">
    <div class="col"><input type="text" class="form-control punto-lugar" maxlength="150" placeholder="Lugar, ej.: Estadio Azteca (puerta 8)"></div>
    <div class="col-4 col-md-3"><input type="time" class="form-control punto-hora" title="Hora de salida"></div>
    <div class="col-auto"><button type="button" class="btn btn-outline-danger quitar-punto" title="Quitar"><i class="bi bi-x-lg"></i></button></div>
  </div>
</template>
'''


def _hora_24(hora):
    """'06:30 AM' → '06:30', '7:30 PM' → '19:30', '19:00 h' → '19:00' (para el campo de hora); '' si no hay."""
    m = re.match(r'(\d{1,2}):(\d{2})\s*([AP]M)?', hora or '', re.I)
    if not m:
        return ''
    h, minutos, sufijo = int(m.group(1)), int(m.group(2)), (m.group(3) or '').upper()
    if sufijo == 'PM' and h < 12:
        h += 12
    elif sufijo == 'AM' and h == 12:
        h = 0
    return f'{h:02d}:{minutos:02d}' if h < 24 and minutos < 60 else ''


class TourForm(forms.ModelForm):
    class Meta:
        model = Tour
        fields = [
            'titulo', 'duracion',
            'inicio_registro', 'hora_regreso', 'lugar_salida',
            'titulo_descripcion', 'descripcion', 'palabras_clave',
            'costo', 'costo_frecuente', 'anticipo',
            'incluye', 'no_incluye',
            'tipo_transporte', 'hotel', 'hotel_url', 'tiempo_traslado',
            'imagen_principal', 'portada_pos_x', 'portada_pos_y', 'imagen_index',
            'texto_automatico', 'titulo_tarjeta', 'subtitulo_tarjeta', 'color_fecha', 'sombreado',
            'imagen_incluye', 'imagen_itinerario',
            'activo',
        ]
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 4}),
            # Lo llenan las filas "Puntos de salida" (lugar + hora) del editor: una línea "Lugar - HH:MM" por punto
            'lugar_salida': forms.HiddenInput(),
            'incluye': forms.Textarea(attrs={'rows': 5}),
            'no_incluye': forms.Textarea(attrs={'rows': 4}),
            'portada_pos_x': forms.NumberInput(attrs={'min': 0, 'max': 100}),
            'portada_pos_y': forms.NumberInput(attrs={'min': 0, 'max': 100}),
            'color_fecha': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
        }

    def clean_portada_pos_x(self):
        valor = self.cleaned_data.get('portada_pos_x')
        return 50 if valor is None else valor

    def clean_portada_pos_y(self):
        valor = self.cleaned_data.get('portada_pos_y')
        return 50 if valor is None else valor

    def clean_color_fecha(self):
        color = (self.cleaned_data.get('color_fecha') or '').strip()
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            raise forms.ValidationError('Elige un color válido.')
        return color.lower()

    @property
    def puntos_iniciales(self):
        """Filas para el editor: [{'lugar', 'hora' (HH:MM, 24 h)}] de lo guardado o de lo recién enviado."""
        puntos = []
        for linea in (self['lugar_salida'].value() or '').splitlines():
            if linea.strip():
                lugar, hora = separar_punto_salida(linea)
                puntos.append({'lugar': lugar or linea.strip(), 'hora': _hora_24(hora)})
        return puntos

    def clean_lugar_salida(self):
        """Al menos un punto, y cada uno con su hora."""
        lineas = [' '.join(l.split()) for l in (self.cleaned_data.get('lugar_salida') or '').splitlines() if l.strip()]
        if not lineas:
            raise forms.ValidationError('Agrega al menos un punto de salida con su hora.')
        sin_lugar = any(not separar_punto_salida(l)[0] for l in lineas)
        sin_hora = [separar_punto_salida(l)[0] for l in lineas if not separar_punto_salida(l)[1]]
        if sin_lugar:
            raise forms.ValidationError('Escribe el lugar de cada punto de salida.')
        if sin_hora:
            raise forms.ValidationError('Falta la hora de salida de: ' + ', '.join(sin_hora) + '.')
        return '\n'.join(lineas)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['costo_frecuente'].required = False
        self.fields['anticipo'].required = False
        self.fields['lugar_salida'].required = False  # el mensaje lo da clean_lugar_salida
        self.fields['hora_regreso'].help_text = (
            'Hora aproximada, ej.: 22:30. La fecha se calcula con la duración y cada fecha de salida; '
            'si quieres fijarla (tours de una sola fecha), agrégala: 22:30 26/02/2027.')
        self.fields['imagen_incluye'].required = False
        # Si se dejan vacíos, la portada queda centrada (50 %)
        self.fields['portada_pos_x'].required = False
        self.fields['portada_pos_y'].required = False
        self.fields['imagen_itinerario'].required = False
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            # Hasta arriba, a la altura de la vista previa de la tarjeta (columna derecha)
            Fieldset('Imágenes',
                Row(Column('imagen_principal', css_class='col-md-6'),
                    Column('imagen_index', css_class='col-md-6')),
                Row(Column('portada_pos_x', css_class='col-md-6'),
                    Column('portada_pos_y', css_class='col-md-6')),
                'texto_automatico',
                Row(Column('titulo_tarjeta', css_class='col-md-6'),
                    Column('subtitulo_tarjeta', css_class='col-md-6')),
                Row(Column('color_fecha', css_class='col-md-6'),
                    Column('sombreado', css_class='col-md-6')),
                Row(Column('imagen_incluye', css_class='col-md-6'),
                    Column('imagen_itinerario', css_class='col-md-6')),
            ),
            Fieldset('Información general',
                Row(Column('titulo', css_class='col-md-8'),
                    Column('duracion', css_class='col-md-4')),
                Row(Column('inicio_registro', css_class='col-md-6'),
                    Column('hora_regreso', css_class='col-md-6')),
                HTML(PUNTOS_SALIDA_HTML),
                'lugar_salida',
            ),
            Fieldset('Descripción',
                'titulo_descripcion',
                'descripcion',
                'palabras_clave',
            ),
            Fieldset('Costos',
                Row(Column('costo', css_class='col-md-4'),
                    Column('costo_frecuente', css_class='col-md-4'),
                    Column('anticipo', css_class='col-md-4')),
            ),
            Fieldset('Contenido',
                Row(Column('incluye', css_class='col-md-6'),
                    Column('no_incluye', css_class='col-md-6')),
            ),
            Fieldset('Datos del itinerario',
                HTML('<p class="small text-muted">Aparecen al abrir el itinerario en la página del tour, antes de los días. '
                     'Los días se capturan abajo, en "Itinerario por días".</p>'),
                Row(Column('tipo_transporte', css_class='col-md-6'),
                    Column('tiempo_traslado', css_class='col-md-6')),
                Row(Column('hotel', css_class='col-md-6'),
                    Column('hotel_url', css_class='col-md-6')),
            ),
            'activo',
        )

