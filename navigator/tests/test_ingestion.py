import json
import tempfile
from io import StringIO
from pathlib import Path

import networkx as nx
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from navigator.models import Edge, FloorOverlay, Node
from navigator.services import routing

SAMPLE_CORNERS = [
    [106.8270, -6.3701],
    [106.8280, -6.3701],
    [106.8280, -6.3704],
    [106.8270, -6.3704],
]


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class WorkspaceIngestionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.out = StringIO()
        call_command("import_graph", stdout=cls.out)

    def test_auto_discovers_workspace_floor_package(self):
        nodes_files = sorted(Path(settings.GRAPH_DATA_DIR).rglob("nodes.geojson"))
        self.assertGreaterEqual(len(nodes_files), 1)
        expected_pois = sum(
            len(json.loads(nf.read_text(encoding="utf-8"))["features"])
            for nf in nodes_files
        )

        self.assertEqual(FloorOverlay.objects.count(), len(nodes_files))
        self.assertEqual(Node.objects.exclude(node_type="hallway").count(), expected_pois)
        self.assertNotIn("WARNING", self.out.getvalue())

        # GeoJSON 'poi' nodes are stored directly as node_type='poi'
        canteen = Node.objects.get(name="Canteen")
        self.assertEqual(canteen.node_type, "poi")
        self.assertEqual(canteen.connector_id, "")

        # Lifts & stairs retain their connector_id
        plaza_lift = Node.objects.get(name="Plaza Lift")
        self.assertEqual(plaza_lift.node_type, "lift")
        self.assertEqual(plaza_lift.connector_id, "right_lift")

        undirected = routing.build_graph().to_undirected()
        self.assertEqual(nx.number_connected_components(undirected), 1)

    def test_reimport_is_idempotent_and_preserves_admin_display_setting(self):
        node_count = Node.objects.count()
        edge_count = Edge.objects.count()
        node_ids = set(Node.objects.values_list("node_id", flat=True))

        canteen = Node.objects.get(name="Canteen")
        canteen.display_setting = "always"
        canteen.save()

        call_command("import_graph", stdout=StringIO())

        self.assertEqual(Node.objects.count(), node_count)
        self.assertEqual(Edge.objects.count(), edge_count)
        self.assertEqual(set(Node.objects.values_list("node_id", flat=True)), node_ids)
        canteen.refresh_from_db()
        self.assertEqual(canteen.display_setting, "always")


class ConnectorConstraintTests(TestCase):
    def test_connector_id_restricted_to_stairs_and_lift(self):
        room = Node(
            node_id="TEST-ROOM-1",
            name="Ruang 101",
            latitude=-6.3702,
            longitude=106.8271,
            building_id="TEST",
            floor_index=1,
            floor_label="1F",
            node_type="room",
            connector_id="illegal_shaft",
        )
        with self.assertRaises(ValidationError):
            room.clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                room.save()

        poi = Node(
            node_id="TEST-POI-1",
            name="Canteen",
            latitude=-6.3702,
            longitude=106.8272,
            building_id="TEST",
            floor_index=1,
            floor_label="1F",
            node_type="poi",
            connector_id="illegal_poi_shaft",
        )
        with self.assertRaises(ValidationError):
            poi.clean()

    def test_ingestion_warns_and_clears_connector_id_on_non_vertical_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            plans_dir = root / "floorplans"
            (plans_dir / "BLDG-C").mkdir(parents=True)
            (plans_dir / "BLDG-C" / "1f.png").write_bytes(b"PNG")

            _write_json(
                data_dir / "BLDG-C" / "1f" / "meta.json",
                {
                    "building_id": "BLDG-C",
                    "floor_index": 1,
                    "floor_label": "1F",
                    "image_filename": "1f.png",
                    "corners": SAMPLE_CORNERS,
                },
            )
            _write_json(
                data_dir / "BLDG-C" / "1f" / "nodes.json",
                [
                    {
                        "node_id": "C-ROOM",
                        "name": "Ruang Rapat",
                        "lng": 106.8272,
                        "lat": -6.3702,
                        "type": "room",
                        "connector_id": "should_be_cleared",
                    },
                ],
            )
            _write_json(data_dir / "BLDG-C" / "1f" / "edges.json", [])

            out = StringIO()
            call_command("import_graph", data_dir=str(data_dir), floorplans_dir=str(plans_dir), stdout=out)
            self.assertIn("WARNING", out.getvalue())
            self.assertIn("should_be_cleared", out.getvalue())
            node = Node.objects.get(node_id="C-ROOM")
            self.assertEqual(node.connector_id, "")


class DynamicAddAndSyncTests(TestCase):
    def test_missing_floorplan_image_emits_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            plans_dir = root / "floorplans"
            plans_dir.mkdir()

            _write_json(
                data_dir / "BLDG-X" / "1f" / "meta.json",
                {
                    "building_id": "BLDG-X",
                    "floor_index": 1,
                    "floor_label": "1F",
                    "image_filename": "missing_1f.png",
                    "corners": SAMPLE_CORNERS,
                },
            )
            _write_json(
                data_dir / "BLDG-X" / "1f" / "nodes.json",
                [{"node_id": "X-1", "name": "Lobby", "lng": 106.8272, "lat": -6.3702, "type": "poi"}],
            )
            _write_json(data_dir / "BLDG-X" / "1f" / "edges.json", [])

            out = StringIO()
            call_command(
                "import_graph",
                data_dir=str(data_dir),
                floorplans_dir=str(plans_dir),
                stdout=out,
            )
            self.assertIn("WARNING", out.getvalue())
            self.assertIn("static/floorplans/BLDG-X/missing_1f.png", out.getvalue())
            self.assertEqual(FloorOverlay.objects.count(), 1)

    def test_add_and_sync_multi_floor_via_connector_id_without_connectors_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            plans_dir = root / "floorplans"

            # Floor 1 & Floor 2 of Building A — NO connectors.json file; linked solely via connector_id
            (plans_dir / "BLDG-A").mkdir(parents=True)
            (plans_dir / "BLDG-A" / "1f.png").write_bytes(b"PNG")
            (plans_dir / "BLDG-A" / "2f.png").write_bytes(b"PNG")

            _write_json(
                data_dir / "BLDG-A" / "1f" / "meta.json",
                {
                    "building_id": "BLDG-A",
                    "building_name": "Gedung A",
                    "floor_index": 1,
                    "floor_label": "1F",
                    "image_filename": "1f.png",
                    "corners": SAMPLE_CORNERS,
                },
            )
            _write_json(
                data_dir / "BLDG-A" / "1f" / "nodes.json",
                [
                    {"node_id": "A-1F-DOOR", "name": "Entrance A", "lng": 106.8271, "lat": -6.3702, "type": "poi"},
                    {"node_id": "A-1F-STAIR", "name": "Stair A", "lng": 106.8272, "lat": -6.3702, "type": "stairs", "connector_id": "shaft_stair"},
                    {"node_id": "A-1F-LIFT", "name": "Lift A", "lng": 106.8275, "lat": -6.3702, "type": "lift", "connector_id": "shaft_lift"},
                ],
            )
            _write_json(
                data_dir / "BLDG-A" / "1f" / "edges.json",
                [
                    {"source": "A-1F-DOOR", "target": "A-1F-STAIR", "distance_m": 5.0},
                    {"source": "A-1F-STAIR", "target": "A-1F-LIFT", "distance_m": 30.0},
                ],
            )

            _write_json(
                data_dir / "BLDG-A" / "2f" / "meta.json",
                {
                    "building_id": "BLDG-A",
                    "building_name": "Gedung A",
                    "floor_index": 2,
                    "floor_label": "2F",
                    "image_filename": "2f.png",
                    "corners": SAMPLE_CORNERS,
                },
            )
            _write_json(
                data_dir / "BLDG-A" / "2f" / "nodes.json",
                [
                    {"node_id": "A-2F-STAIR", "name": "Stair A", "lng": 106.8272, "lat": -6.3702, "type": "stairs", "connector_id": "shaft_stair"},
                    {"node_id": "A-2F-LIFT", "name": "Lift A", "lng": 106.8275, "lat": -6.3702, "type": "lift", "connector_id": "shaft_lift"},
                    {"node_id": "A-2F-R201", "name": "Ruang 201", "lng": 106.8273, "lat": -6.3702, "type": "room"},
                ],
            )
            _write_json(
                data_dir / "BLDG-A" / "2f" / "edges.json",
                [
                    {"source": "A-2F-STAIR", "target": "A-2F-R201", "distance_m": 5.0},
                    {"source": "A-2F-LIFT", "target": "A-2F-R201", "distance_m": 20.0},
                ],
            )

            # Building B + Outdoor connector
            (plans_dir / "BLDG-B").mkdir(parents=True)
            (plans_dir / "BLDG-B" / "gf.png").write_bytes(b"PNG")
            _write_json(
                data_dir / "BLDG-B" / "gf" / "meta.json",
                {
                    "building_id": "BLDG-B",
                    "building_name": "Gedung B",
                    "floor_index": 0,
                    "floor_label": "GF",
                    "image_filename": "gf.png",
                    "corners": SAMPLE_CORNERS,
                },
            )
            _write_json(
                data_dir / "BLDG-B" / "gf" / "nodes.json",
                [{"node_id": "B-GF-LAB", "name": "Lab Riset", "lng": 106.8285, "lat": -6.3702, "type": "room"}],
            )
            _write_json(data_dir / "BLDG-B" / "gf" / "edges.json", [])

            _write_json(
                data_dir / "outdoor" / "nodes.json",
                [{"node_id": "OUT-PATH-1", "name": "Koridor Taman", "lng": 106.8280, "lat": -6.3702, "type": "poi"}],
            )
            _write_json(
                data_dir / "outdoor" / "connectors.json",
                [
                    {"source": "A-1F-DOOR", "target": "OUT-PATH-1", "distance_m": 25.0},
                    {"source": "OUT-PATH-1", "target": "B-GF-LAB", "distance_m": 25.0},
                ],
            )

            out = StringIO()
            call_command("import_graph", data_dir=str(data_dir), floorplans_dir=str(plans_dir), stdout=out)
            self.assertNotIn("WARNING", out.getvalue())

            # 1. Floor discovery API reflects both buildings and all 3 floors
            floors_resp = self.client.get("/api/floors/").json()
            self.assertEqual(len(floors_resp["floors"]), 3)
            self.assertEqual(len(floors_resp["buildings"]), 2)

            # 2. Cross-floor route uses stairs normally, and records Floor 2 origin connector
            fast_route = self.client.get("/api/route/?start=A-1F-DOOR&end=A-2F-R201").json()
            self.assertIn("A-2F-STAIR", fast_route["node_ids"])
            self.assertNotIn("A-2F-LIFT", fast_route["node_ids"])
            self.assertEqual(len(fast_route["transitions"]), 1)
            self.assertEqual(fast_route["transitions"][0]["connector_id"], "shaft_stair")
            self.assertEqual(fast_route["transitions"][0]["origin_node_id"], "A-2F-STAIR")
            self.assertEqual(fast_route["route"]["features"][1]["properties"]["origin_connector_id"], "shaft_stair")

            # 3. Step-free switches to lift automatically and records lift as Floor 2 origin
            accessible_route = self.client.get(
                "/api/route/?start=A-1F-DOOR&end=A-2F-R201&step_free=true"
            ).json()
            self.assertIn("A-2F-LIFT", accessible_route["node_ids"])
            self.assertNotIn("A-2F-STAIR", accessible_route["node_ids"])
            self.assertEqual(accessible_route["transitions"][0]["connector_id"], "shaft_lift")
            self.assertEqual(accessible_route["route"]["features"][1]["properties"]["origin_connector_id"], "shaft_lift")

            # 4. Cross-building route via outdoor node works seamlessly
            campus_route = self.client.get("/api/route/?start=A-2F-R201&end=B-GF-LAB&step_free=true").json()
            self.assertIn("OUT-PATH-1", campus_route["node_ids"])
            self.assertEqual(campus_route["steps"][-1]["kind"], "arrive")
