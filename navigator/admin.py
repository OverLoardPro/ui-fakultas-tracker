from django.contrib import admin

from .models import Edge, FloorOverlay, Node


@admin.register(FloorOverlay)
class FloorOverlayAdmin(admin.ModelAdmin):
    list_display = ("building_id", "building_name", "floor_index", "floor_label", "image_url")


@admin.register(Node)
class NodeAdmin(admin.ModelAdmin):
    list_display = ("node_id", "name", "node_type", "connector_id", "building_id", "floor_label", "display_setting")
    list_filter = ("node_type", "display_setting", "building_id", "floor_index")
    search_fields = ("node_id", "name", "keywords", "connector_id")
    list_editable = ("display_setting",)


@admin.action(description="Hitung ulang jarak & waktu")
def recalculate_distance_and_cost(modeladmin, request, queryset):
    for edge in queryset.select_related("source", "target"):
        edge.distance_m = None
        edge.cost_seconds = None
        edge.save()


@admin.register(Edge)
class EdgeAdmin(admin.ModelAdmin):
    list_display = ("source", "target", "edge_type", "distance_m", "cost_seconds", "step_free_display")
    list_filter = ("edge_type",)
    autocomplete_fields = ("source", "target")
    actions = [recalculate_distance_and_cost]

    @admin.display(boolean=True, description="Bebas tangga")
    def step_free_display(self, obj: Edge) -> bool:
        return obj.is_step_free
