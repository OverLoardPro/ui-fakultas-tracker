import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import TestCase

from navigator.models import FloorOverlay, Node
from navigator.services.icons import find_building_icon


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
        self.assertIn(b'id="route-alternatives"', nav_resp.content)

        logo_static_path = "navigator/images/NAVIU Wayfinder Logo NEW.png"
        self.assertIsNotNone(finders.find(logo_static_path))
        for page_url in ("/", "/mulai/", "/peta/", "/navigasi/", "/pratinjau/"):
            with self.subTest(branding_url=page_url):
                html = self.client.get(page_url).content.decode()
                self.assertIn("NAVIU", html)
                self.assertIn("NAVIU%20Wayfinder%20Logo%20NEW.png", html)

    def test_campus_and_wizard_are_strictly_database_driven(self):
        floor_count = FloorOverlay.objects.filter(building_id="fasilkom_new_building").count()
        expected_desc = f"{floor_count} floors" if floor_count > 1 else "1 floor"

        peta_html = self.client.get("/peta/").content.decode()
        self.assertIn("fasilkom new building", peta_html.lower())
        self.assertIn(expected_desc, peta_html)
        self.assertNotIn("Fasilkom Gedung Lama", peta_html)
        self.assertNotIn("Fasilkom (denah penuh)", peta_html)

        mulai_html = self.client.get("/mulai/").content.decode()
        self.assertIn("fasilkom new building", mulai_html.lower())
        self.assertIn(expected_desc, mulai_html)
        self.assertNotIn("Fasilkom Gedung Lama", mulai_html)

    def test_wizard_renders_building_icon_and_endpoint_serves_image(self):
        building_id = FloorOverlay.objects.first().building_id
        mulai_html = self.client.get("/mulai/").content.decode()
        self.assertIn("building-option__icon--has-img", mulai_html)
        self.assertIn(f"/building-icon/{building_id}/", mulai_html)

        icon_resp = self.client.get(f"/building-icon/{building_id}/")
        self.assertEqual(icon_resp.status_code, 200)
        self.assertEqual(icon_resp["Content-Type"], "image/png")
        icon_resp.close()

        self.assertEqual(self.client.get("/building-icon/does-not-exist/").status_code, 404)

    def test_find_building_icon_supports_custom_png_name_and_missing_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            b_with_custom = root / "ft_ui"
            b_with_custom.mkdir()
            (b_with_custom / "makara_ft.png").write_bytes(b"PNG")

            b_empty = root / "feb_ui"
            b_empty.mkdir()

            found = find_building_icon("ft_ui", data_dir=root)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "makara_ft.png")
            self.assertIsNone(find_building_icon("feb_ui", data_dir=root))

    def test_floors_api_returns_overlay_and_building_group(self):
        resp = self.client.get("/api/floors/")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(len(payload["floors"]), FloorOverlay.objects.count())
        self.assertEqual(len(payload["buildings"]), 1)
        for floor in payload["floors"]:
            self.assertEqual(len(floor["corners"]), 4)
            self.assertIn("/floorplans/", floor["image_url"])
            self.assertTrue(floor["image_url"].split("?")[0].endswith(".png"))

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

        # Disambiguated display labels (e.g. "Building Door (1)") remain searchable even while editing
        for q_val in ("Building+Door+(1)", "Building+Door+(1"):
            label_resp = self.client.get(f"/api/pois/?q={q_val}")
            self.assertEqual(label_resp.status_code, 200)
            label_feats = label_resp.json()["features"]
            self.assertGreater(len(label_feats), 0)
            self.assertEqual(label_feats[0]["properties"]["label"], "Building Door (1)")

        all_resp = self.client.get("/api/pois/?building=fasilkom_new_building")
        self.assertEqual(all_resp.status_code, 200)
        floor_labels = {f["properties"]["floor_label"] for f in all_resp.json()["features"]}
        self.assertTrue({"D", "1"}.issubset(floor_labels))

    def test_route_api_validation_and_success(self):
        self.assertEqual(self.client.get("/api/route/").status_code, 400)
        self.assertEqual(self.client.get("/api/route/?start=NOPE&end=NOPE2").status_code, 404)

        start = Node.objects.get(name="Plaza Lift", floor_label="D")
        end = Node.objects.get(name="Canteen", floor_label="D")
        resp = self.client.get(f"/api/route/?start={start.node_id}&end={end.node_id}")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ("distance_m", "estimated_time_s", "steps", "transitions", "route"):
            self.assertIn(key, body)

        dest_f1 = Node.objects.get(name="A1.01", floor_label="1")
        cross_resp = self.client.get(
            f"/api/route/?start={end.node_id}&end={dest_f1.node_id}&step_free=true"
        )
        self.assertEqual(cross_resp.status_code, 200)
        cross_body = cross_resp.json()
        self.assertEqual(cross_body["floors"], [0, 1])
        self.assertEqual(len(cross_body["transitions"]), 1)
        self.assertEqual(cross_body["transitions"][0]["edge_type"], "lift")
        self.assertIn("via_label", cross_body)
        self.assertIn("alternatives", cross_body)
        self.assertGreaterEqual(len(cross_body["alternatives"]), 2)

        no_alt = self.client.get(
            f"/api/route/?start={end.node_id}&end={dest_f1.node_id}&step_free=true&alternatives=0"
        )
        self.assertEqual(no_alt.status_code, 200)
        self.assertEqual(no_alt.json()["alternatives"], [])

        bad_alt = self.client.get(
            f"/api/route/?start={end.node_id}&end={dest_f1.node_id}&alternatives=invalid"
        )
        self.assertEqual(bad_alt.status_code, 400)
