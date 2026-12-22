import re
from django import forms
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Row, Column, Fieldset, Submit, ButtonHolder, HTML
from .models import Tour, DiaItinerario


class TourForm(forms.ModelForm):
    class Meta:
        model = Tour
        fields = [
            'titulo', 'duracion',
            'inicio_registro', 'hora_salida', 'hora_regreso', 'lugar_salida',
            'titulo_descripcion', 'descripcion',
            'costo', 'costo_frecuente', 'anticipo',
            'incluye', 'no_incluye',
            'imagen_principal', 'imagen_index',
            'texto_automatico', 'titulo_tarjeta', 'subtitulo_tarjeta', 'color_fecha', 'sombreado',
            'imagen_incluye', 'imagen_itinerario',
            'pdf_info',
            'activo',
        ]
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 4}),
            'lugar_salida': forms.Textarea(attrs={'rows': 4, 'placeholder': 'Estadio Azteca - 06:30 AM\nÁngel de la Independencia - 07:00 AM'}),
            'incluye': forms.Textarea(attrs={'rows': 5}),
            'no_incluye': forms.Textarea(attrs={'rows': 4}),
            'color_fecha': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
        }

    def clean_color_fecha(self):
        color = (self.cleaned_data.get('color_fecha') or '').strip()
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            raise forms.ValidationError('Elige un color válido.')
        return color.lower()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['costo_frecuente'].required = False
        self.fields['anticipo'].required = False
        self.fields['lugar_salida'].help_text = (
            'Un punto por línea con su hora de salida, ej.: Estadio Azteca - 07:00 AM. '
            'La hora se muestra junto a cada punto en el sitio y en el PDF.')
        self.fields['pdf_info'].help_text = (
            'Opcional. El sitio ya genera un PDF con la información del tour; '
            'sube uno aquí solo si quieres ofrecer también tu propio diseño.')
        self.fields['imagen_incluye'].required = False
        self.fields['imagen_itinerario'].required = False
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Fieldset('Información general',
                Row(Column('titulo', css_class='col-md-8'),
                    Column('duracion', css_class='col-md-4')),
                Row(Column('inicio_registro', css_class='col-md-4'),
                    Column('hora_salida', css_class='col-md-4'),
                    Column('hora_regreso', css_class='col-md-4')),
                'lugar_salida',
            ),
            Fieldset('Descripción',
                'titulo_descripcion',
                'descripcion',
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
            Fieldset('Imágenes y archivos',
                Row(Column('imagen_principal', css_class='col-md-6'),
                    Column('imagen_index', css_class='col-md-6')),
                'texto_automatico',
                Row(Column('titulo_tarjeta', css_class='col-md-6'),
                    Column('subtitulo_tarjeta', css_class='col-md-6')),
                Row(Column('color_fecha', css_class='col-md-6'),
                    Column('sombreado', css_class='col-md-6')),
                Row(Column('imagen_incluye', css_class='col-md-6'),
                    Column('imagen_itinerario', css_class='col-md-6')),
                'pdf_info',
            ),
            'activo',
        )


class DiaItinerarioForm(forms.ModelForm):
    class Meta:
        model = DiaItinerario
        fields = ['dia', 'titulo', 'actividades']
        widgets = {
            'actividades': forms.Textarea(attrs={'rows': 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
