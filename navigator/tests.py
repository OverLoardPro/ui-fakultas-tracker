from django.test import SimpleTestCase


class PageRenderTests(SimpleTestCase):
    def test_pages_render(self):
        for url in [
            "/",
            "/mulai/",
            "/mulai/?zona=zona-2&ke=Ruang+3.14",
            "/peta/",
            "/peta/?poi=lift",
            "/navigasi/",
            "/navigasi/?zona=zona-3&lantai=2&dari=Lift+1&ke=Ruang+3.14&tanpa_tangga=on",
            "/navigasi/?zona=bogus&lantai=99",
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_zone_preselected_in_wizard(self):
        html = self.client.get("/mulai/?zona=zona-2").content.decode()
        self.assertRegex(html, r'value="zona-2"[^>]*checked')

    def test_floor_switcher_keeps_route(self):
        html = self.client.get("/navigasi/?dari=A&ke=B&lantai=2").content.decode()
        self.assertIn("lantai=3", html)
        self.assertIn("dari=A", html)
