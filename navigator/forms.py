from django import forms

from .widgets import BuildingCardSelect


class RouteForm(forms.Form):
    """Shared by the start wizard and the preview navigator sidebar (submitted via GET)."""

    building = forms.ChoiceField(
        choices=[],
        required=False,
        widget=BuildingCardSelect(attrs={"class": "building-grid"}),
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

    def __init__(self, *args, buildings=None, **kwargs):
        super().__init__(*args, **kwargs)
        building_list = list(buildings or [])
        self._default_building = building_list[0]["slug"] if building_list else ""
        self.fields["building"].choices = [(b["slug"], b["name"]) for b in building_list]
        self.fields["building"].initial = self._default_building
        self.fields["building"].widget.descriptions = {b["slug"]: b["description"] for b in building_list}
        self.fields["building"].widget.icons = {b["slug"]: b.get("icon_url", "") for b in building_list}

    def clean_building(self):
        return self.cleaned_data.get("building") or self._default_building
