from django import forms

from . import data
from .widgets import ZoneCardSelect


class RouteForm(forms.Form):
    """Shared by the start wizard and the navigator sidebar (submitted via GET)."""

    zona = forms.ChoiceField(
        choices=[(z["slug"], z["name"]) for z in data.ZONES],
        required=False,
        initial=data.DEFAULT_ZONE,
        widget=ZoneCardSelect(
            attrs={"class": "zone-grid"},
            descriptions={z["slug"]: z["description"] for z in data.ZONES},
        ),
    )
    dari = forms.CharField(
        label="Dari",
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Dari: ruangan atau lift, mis. Lift 1", "autocomplete": "off"}
        ),
    )
    ke = forms.CharField(
        label="Ke",
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Ke: ruangan tujuan, mis. Ruang 3.14", "autocomplete": "off"}
        ),
    )
    tanpa_tangga = forms.BooleanField(label="Akses tanpa tangga", required=False)
    hindari_eskalator = forms.BooleanField(label="Hindari eskalator", required=False)

    def clean_zona(self):
        return self.cleaned_data.get("zona") or data.DEFAULT_ZONE
