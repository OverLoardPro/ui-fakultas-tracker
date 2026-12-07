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
        start = Node.objects.get(name="Right Stairwell", floor_label="D")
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

    def test_inter_floor_routing_normal_and_step_free(self):
        canteen = Node.objects.get(name="Canteen", floor_label="D")
        room_a101 = Node.objects.get(name="A1.01", floor_label="1")
        stulo = Node.objects.get(name="Student Lounge", floor_label="1")

        for dest in (room_a101, stulo):
            normal = routing.compute_route(canteen.node_id, dest.node_id, step_free=False)
            self.assertEqual(normal["floors"], [0, 1])
            self.assertEqual(len(normal["transitions"]), 1)
            self.assertEqual(len(normal["route"]["features"]), 2)
            floor_steps = [s for s in normal["steps"] if s["kind"] == "floor_change"]
            self.assertEqual(len(floor_steps), 1)
            self.assertIn("Lantai 1", floor_steps[0]["text"])

            accessible = routing.compute_route(canteen.node_id, dest.node_id, step_free=True)
            self.assertEqual(accessible["floors"], [0, 1])
            self.assertEqual(len(accessible["transitions"]), 1)
            self.assertEqual(accessible["transitions"][0]["edge_type"], "lift")
            sf_steps = [s for s in accessible["steps"] if s["kind"] == "floor_change"]
            self.assertEqual(len(sf_steps), 1)
            self.assertIn("Naik lift", sf_steps[0]["text"])
            self.assertIn("Lantai 1", sf_steps[0]["text"])

    def test_inter_floor_alternatives_use_distinct_lifts_or_stairs(self):
        canteen = Node.objects.get(name="Canteen", floor_label="D")
        room_a101 = Node.objects.get(name="A1.01", floor_label="1")

        normal = routing.compute_route(canteen.node_id, room_a101.node_id, step_free=False)
        self.assertGreaterEqual(len(normal["alternatives"]), 2)
        self.assertTrue(normal["via_label"].startswith("via "))

        all_normal = [normal] + normal["alternatives"]
        times = [r["estimated_time_s"] for r in all_normal]
        self.assertEqual(times, sorted(times))
        normal_conns = [r["transitions"][0]["connector_id"] for r in all_normal]
        self.assertEqual(len(normal_conns), len(set(normal_conns)))

        step_free = routing.compute_route(canteen.node_id, room_a101.node_id, step_free=True)
        self.assertGreaterEqual(len(step_free["alternatives"]), 2)
        all_sf = [step_free] + step_free["alternatives"]
        for opt in all_sf:
            self.assertEqual(len(opt["transitions"]), 1)
            self.assertEqual(opt["transitions"][0]["edge_type"], "lift")
        sf_conns = [r["transitions"][0]["connector_id"] for r in all_sf]
        self.assertEqual(len(sf_conns), len(set(sf_conns)))

    def test_same_floor_alternatives_do_not_leave_floor(self):
        canteen = Node.objects.get(name="Canteen", floor_label="D")
        tomoro = Node.objects.get(name="Tomoro Coffee", floor_label="D")
        loop_res = routing.compute_route(canteen.node_id, tomoro.node_id)
        self.assertGreaterEqual(len(loop_res["alternatives"]), 1)
        for alt in loop_res["alternatives"]:
            self.assertEqual(alt["floors"], [0])
            self.assertEqual(alt["transitions"], [])

        a101 = Node.objects.get(name="A1.01", floor_label="1")
        a104 = Node.objects.get(name="A1.04", floor_label="1")
        corridor_res = routing.compute_route(a101.node_id, a104.node_id)
        self.assertEqual(corridor_res["alternatives"], [])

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
