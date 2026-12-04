from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from navigator.models import Node


class EmptyDatabaseViewTests(TestCase):
    def test_empty_db_renders_all_pages_and_apis_cleanly(self):
        for url in ("/", "/beranda/", "/mulai/", "/peta/", "/navigasi/", "/map/", "/pratinjau/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

        peta_html = self.client.get("/peta/").content.decode()
        self.assertNotIn("Fasilkom Gedung Lama", peta_html)
        self.assertNotIn("Fasilkom (denah penuh)", peta_html)

        floors = self.client.get("/api/floors/").json()
        self.assertEqual(floors, {"floors": [], "buildings": []})
        pois = self.client.get("/api/pois/").json()
        self.assertEqual(pois, {"type": "FeatureCollection", "features": []})


class PopulatedApiAndViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("import_graph", stdout=StringIO())

    def test_all_html_pages_render(self):
        for url in (
            "/",
            "/beranda/",
            "/mulai/",
            "/mulai/?ke=Canteen",
            "/peta/",
            "/peta/?poi=lift",
            "/peta/?q=Canteen",
            "/navigasi/",
            "/navigasi/?dari=Plaza+Lift&ke=Canteen&tanpa_tangga=on",
            "/map/",
            "/pratinjau/",
        ):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)

        nav_resp = self.client.get("/navigasi/")
        self.assertIn(b"map-config", nav_resp.content)

    def test_campus_and_wizard_are_strictly_database_driven(self):
        peta_html = self.client.get("/peta/").content.decode()
        self.assertIn("Fasilkom New Building", peta_html)
        self.assertIn("1 lantai tersedia", peta_html)
        self.assertNotIn("Fasilkom Gedung Lama", peta_html)
        self.assertNotIn("Fasilkom (denah penuh)", peta_html)

        mulai_html = self.client.get("/mulai/").content.decode()
        self.assertIn("Fasilkom New Building", mulai_html)
        self.assertIn("1 lantai tersedia", mulai_html)
        self.assertNotIn("Fasilkom Gedung Lama", mulai_html)

    def test_floors_api_returns_overlay_and_building_group(self):
        resp = self.client.get("/api/floors/")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(len(payload["floors"]), 1)
        self.assertEqual(len(payload["buildings"]), 1)
        floor = payload["floors"][0]
        self.assertEqual(len(floor["corners"]), 4)
        self.assertIn("/floorplans/", floor["image_url"])
        self.assertTrue(floor["image_url"].endswith(".png"))

    def test_pois_search_excludes_hallways_and_validates_floor_param(self):
        resp = self.client.get("/api/pois/?q=toilet")
        self.assertEqual(resp.status_code, 200)
        features = resp.json()["features"]
        self.assertGreater(len(features), 0)

        by_id = {n.node_id: n for n in Node.objects.all()}
        for feat in features:
            props = feat["properties"]
            self.assertNotEqual(props["node_type"], "hallway")
            self.assertIn("connector_id", props)
            node = by_id[props["node_id"]]
            self.assertIn("toilet", f"{node.name} {node.keywords}".lower())

        self.assertEqual(self.client.get("/api/pois/?floor=invalid").status_code, 400)

    def test_route_api_validation_and_success(self):
        self.assertEqual(self.client.get("/api/route/").status_code, 400)
        self.assertEqual(self.client.get("/api/route/?start=NOPE&end=NOPE2").status_code, 404)

        start = Node.objects.get(name="Plaza Lift")
        end = Node.objects.get(name="Canteen")
        resp = self.client.get(f"/api/route/?start={start.node_id}&end={end.node_id}")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ("distance_m", "estimated_time_s", "steps", "transitions", "route"):
            self.assertIn(key, body)
