from django import forms

from .models import Campania


class CampaniaForm(forms.ModelForm):
    class Meta:
        model = Campania
        fields = ['asunto', 'titulo', 'mensaje', 'imagen', 'boton_texto', 'boton_url',
                  'solo_frecuentes', 'solo_tingo', 'quitar_no_deseados']
        widgets = {
            'asunto': forms.TextInput(attrs={'placeholder': 'Ej.: ¡Nuevas salidas a Chiapas, {nombre}!'}),
            'titulo': forms.TextInput(attrs={'placeholder': 'Ej.: Vive Chiapas en Semana Santa'}),
            'mensaje': forms.Textarea(attrs={'rows': 10, 'placeholder': 'Hola {nombre}:\n\nTe compartimos nuestras próximas salidas…'}),
            'boton_url': forms.URLInput(attrs={'placeholder': 'https://…'}),
        }

    def clean(self):
        datos = super().clean()
        if bool(datos.get('boton_texto')) != bool(datos.get('boton_url')):
            raise forms.ValidationError('Para poner un botón escribe su texto y su enlace (o deja los dos vacíos).')
        return datos


class PruebaForm(forms.Form):
    correo = forms.EmailField(label='Enviar una prueba a')
