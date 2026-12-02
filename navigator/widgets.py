from django import forms


class ZoneCardSelect(forms.RadioSelect):
    """Radio buttons rendered as selectable zone cards (no JS required)."""

    option_template_name = "navigator/widgets/zone_card_option.html"

    def __init__(self, *args, descriptions=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.descriptions = descriptions or {}

    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option["attrs"]["class"] = "zone-option__input"
        option["description"] = self.descriptions.get(str(option["value"]), "")
        return option
