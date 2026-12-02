from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from navigator.models import Edge, Node
from navigator.services import routing


class RoutingServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("import_graph", stdout=StringIO())

    def test_shortest_path_on_imported_floor(self):
        start = Node.objects.get(name="Right Stairwell")
        end = Node.objects.get(name="Canteen")

        result = routing.compute_route(start.node_id, end.node_id)

        self.assertGreater(result["distance_m"], 0)
        self.assertGreater(result["estimated_time_s"], 0)
        features = result["route"]["features"]
        self.assertGreaterEqual(len(features), 1)
        self.assertEqual(features[0]["geometry"]["type"], "LineString")
        self.assertEqual(features[0]["properties"]["floor_index"], start.floor_index)
        self.assertEqual(features[0]["geometry"]["coordinates"][0], [start.longitude, start.latitude])
        self.assertEqual(result["steps"][-1]["kind"], "arrive")

    def test_same_origin_and_destination_returns_zero_route(self):
        canteen = Node.objects.get(name="Canteen")
        result = routing.compute_route(canteen.node_id, canteen.node_id)
        self.assertEqual(result["distance_m"], 0.0)
        self.assertEqual(result["estimated_time_s"], 0)
        self.assertEqual(result["route"]["features"], [])

    def test_unknown_node_raises_404(self):
        valid = Node.objects.first()
        with self.assertRaises(routing.RouteError) as ctx:
            routing.compute_route("UNKNOWN-NODE", valid.node_id)
        self.assertEqual(ctx.exception.status, 404)


class StepFreeAndCacheTests(TestCase):
    def setUp(self):
        self.a = Node.objects.create(
            node_id="A", name="Point A", latitude=-6.3702, longitude=106.8271,
            building_id="TEST", floor_index=1, floor_label="1F", node_type="room",
        )
        self.b = Node.objects.create(
            node_id="B", name="Point B", latitude=-6.3702, longitude=106.8272,
            building_id="TEST", floor_index=1, floor_label="1F", node_type="room",
        )
        self.c = Node.objects.create(
            node_id="C", name="", latitude=-6.3703, longitude=106.82715,
            building_id="TEST", floor_index=1, floor_label="1F", node_type="hallway",
            display_setting="hidden",
        )
        Edge.objects.create(
            source=self.a, target=self.b, distance_m=5.0, cost_seconds=5.0,
            edge_type="stairs",
        )
        Edge.objects.create(
            source=self.a, target=self.c, distance_m=20.0, cost_seconds=20.0,
            edge_type="walk",
        )
        Edge.objects.create(
            source=self.c, target=self.b, distance_m=20.0, cost_seconds=20.0,
            edge_type="walk",
        )

    def test_step_free_filter_and_unreachable_422(self):
        self.assertEqual(routing.compute_route("A", "B", step_free=False)["node_ids"], ["A", "B"])
        self.assertEqual(routing.compute_route("A", "B", step_free=True)["node_ids"], ["A", "C", "B"])

        self.c.delete()
        with self.assertRaises(routing.RouteError) as ctx:
            routing.compute_route("A", "B", step_free=True)
        self.assertEqual(ctx.exception.status, 422)

    def test_graph_cached_and_invalidated_on_model_save(self):
        g1 = routing.get_graph()
        g2 = routing.get_graph()
        self.assertIs(g1, g2)

        self.a.name = "Updated Point A"
        self.a.save()
        g3 = routing.get_graph()
        self.assertIsNot(g1, g3)
