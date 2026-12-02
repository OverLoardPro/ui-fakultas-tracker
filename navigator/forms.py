from django import forms

from . import data
from .widgets import ZoneCardSelect


class RouteForm(forms.Form):
    """Shared by the start wizard and the preview navigator sidebar (submitted via GET)."""

    zona = forms.ChoiceField(
        choices=[],
        required=False,
        widget=ZoneCardSelect(attrs={"class": "zone-grid"}),
    )
    dari = forms.CharField(
        label="Dari",
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Dari: ruangan atau lift, mis. Plaza Lift", "autocomplete": "off"}
        ),
    )
    ke = forms.CharField(
        label="Ke",
        required=False,
        max_length=100,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Ke: ruangan tujuan, mis. Canteen", "autocomplete": "off"}
        ),
    )
    tanpa_tangga = forms.BooleanField(label="Akses tanpa tangga", required=False)
    hindari_eskalator = forms.BooleanField(label="Hindari eskalator", required=False)

    def __init__(self, *args, zones=None, **kwargs):
        super().__init__(*args, **kwargs)
        zone_list = zones or data.ZONES
        self._default_zone = zone_list[0]["slug"]
        self.fields["zona"].choices = [(z["slug"], z["name"]) for z in zone_list]
        self.fields["zona"].initial = self._default_zone
        self.fields["zona"].widget.descriptions = {z["slug"]: z["description"] for z in zone_list}

    def clean_zona(self):
        return self.cleaned_data.get("zona") or self._default_zone
