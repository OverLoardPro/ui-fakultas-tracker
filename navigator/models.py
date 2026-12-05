from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.templatetags.static import static

from .services.geo import VERTICAL_FLOOR_HEIGHT_M, estimate_cost_seconds, haversine_m

CONNECTOR_NODE_TYPES = ("stairs", "lift")


def default_display_setting(node_type: str) -> str:
    if node_type in CONNECTOR_NODE_TYPES:
        return "always"
    if node_type == "hallway":
        return "hidden"
    return "zoomed"


class FloorOverlay(models.Model):
    building_id = models.CharField(max_length=50)
    building_name = models.CharField(max_length=100, blank=True)
    floor_index = models.IntegerField()
    floor_label = models.CharField(max_length=20)
    image_url = models.CharField(
        max_length=500,
        help_text="Path relatif di folder static/ (mis. floorplans/<building_id>/<file>.png) atau URL.",
    )
    corners = models.JSONField(
        help_text="4 koordinat [lng, lat] berurutan: Top-Left, Top-Right, Bottom-Right, Bottom-Left.",
    )

    class Meta:
        unique_together = [("building_id", "floor_index")]
        ordering = ["building_id", "-floor_index"]

    def clean(self):
        if not isinstance(self.corners, list) or len(self.corners) != 4:
            raise ValidationError({"corners": "Harus berisi tepat 4 pasangan [lng, lat]."})
        for pair in self.corners:
            if (
                not isinstance(pair, (list, tuple))
                or len(pair) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pair)
            ):
                raise ValidationError({"corners": "Setiap sudut harus berupa pasangan 2 angka [lng, lat]."})

    def bounds(self) -> list[list[float]]:
        lngs = [c[0] for c in self.corners]
        lats = [c[1] for c in self.corners]
        return [[min(lngs), min(lats)], [max(lngs), max(lats)]]

    def center(self) -> dict[str, float]:
        (min_lng, min_lat), (max_lng, max_lat) = self.bounds()
        return {
            "lng": (min_lng + max_lng) / 2.0,
            "lat": (min_lat + max_lat) / 2.0,
        }

    def resolved_image_url(self) -> str:
        if self.image_url.startswith(("http://", "https://", "/")):
            return self.image_url
        url = static(self.image_url)
        disk_path = Path(settings.BASE_DIR) / "static" / self.image_url
        if disk_path.is_file():
            return f"{url}?v={int(disk_path.stat().st_mtime)}"
        return url

    def __str__(self) -> str:
        return f"{self.building_id} {self.floor_label}"


class Node(models.Model):
    NODE_TYPE_CHOICES = [
        ("room", "Ruangan"),
        ("poi", "POI / Fasilitas"),
        ("stairs", "Tangga"),
        ("lift", "Lift"),
        ("hallway", "Lorong"),
    ]
    DISPLAY_CHOICES = [
        ("always", "Selalu tampil"),
        ("zoomed", "Tampil saat diperbesar"),
        ("hidden", "Tersembunyi"),
    ]

    node_id = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=200, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    building_id = models.CharField(max_length=50, null=True, blank=True)
    floor_index = models.IntegerField(default=0)
    floor_label = models.CharField(max_length=20, blank=True)
    node_type = models.CharField(max_length=20, choices=NODE_TYPE_CHOICES, default="poi")
    display_setting = models.CharField(max_length=10, choices=DISPLAY_CHOICES, default="zoomed")
    keywords = models.CharField(max_length=500, blank=True)
    connector_id = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Khusus untuk stairs atau lift sebagai titik referensi antar lantai.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["building_id", "floor_index"])]
        ordering = ["building_id", "floor_index", "name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(connector_id="") | models.Q(node_type__in=["stairs", "lift"]),
                name="node_connector_id_only_stairs_or_lift",
            ),
        ]

    def clean(self):
        self.connector_id = (self.connector_id or "").strip()
        if self.connector_id and self.node_type not in CONNECTOR_NODE_TYPES:
            raise ValidationError(
                {"connector_id": "Connector ID hanya diperbolehkan untuk node bertipe 'stairs' atau 'lift'."}
            )
        if self.connector_id and self.building_id:
            dup = (
                Node.objects.filter(
                    building_id=self.building_id,
                    floor_index=self.floor_index,
                    connector_id=self.connector_id,
                )
                .exclude(pk=self.pk)
                .exists()
            )
            if dup:
                raise ValidationError(
                    {"connector_id": "Connector ID sudah digunakan pada lantai yang sama di gedung ini."}
                )

    def save(self, *args, **kwargs):
        self.connector_id = (self.connector_id or "").strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.node_id})" if self.name else self.node_id


class Edge(models.Model):
    EDGE_TYPE_CHOICES = [
        ("walk", "Koridor / Jalan kaki"),
        ("stairs", "Tangga (antar lantai)"),
        ("lift", "Lift (antar lantai)"),
    ]

    source = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="out_edges")
    target = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="in_edges")
    edge_type = models.CharField(max_length=20, choices=EDGE_TYPE_CHOICES, default="walk")
    distance_m = models.FloatField(blank=True)
    cost_seconds = models.FloatField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("source", "target")]

    @property
    def is_step_free(self) -> bool:
        return self.edge_type != "stairs"

    def save(self, *args, **kwargs):
        if self.distance_m is None:
            horiz = haversine_m(
                self.source.longitude,
                self.source.latitude,
                self.target.longitude,
                self.target.latitude,
            )
            floor_diff = (
                abs(self.source.floor_index - self.target.floor_index)
                if self.source.building_id and self.source.building_id == self.target.building_id
                else 0
            )
            self.distance_m = horiz + floor_diff * VERTICAL_FLOOR_HEIGHT_M
        if self.cost_seconds is None:
            self.cost_seconds = estimate_cost_seconds(self.distance_m, self.edge_type)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        dist = f"{self.distance_m:.1f} m" if self.distance_m is not None else "–"
        return f"{self.source.node_id} → {self.target.node_id} ({dist})"
