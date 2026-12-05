from django import forms


class BuildingCardSelect(forms.RadioSelect):
    """Radio buttons rendered as selectable building cards (no JS required)."""

    option_template_name = "navigator/widgets/building_card_option.html"

    def __init__(self, *args, descriptions=None, icons=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.descriptions = descriptions or {}
        self.icons = icons or {}

    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        value = str(option["value"])
        option["attrs"]["class"] = "building-option__input"
        option["description"] = self.descriptions.get(value, "")
        option["icon_url"] = self.icons.get(value, "")
        return option
