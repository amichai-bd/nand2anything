import json
import re
import unittest

from support import TOOL_DIR  # Establish the tool import path for isolated discovery.
import diagram_render as render


class RenderTests(unittest.TestCase):
    def test_json_cannot_break_out_of_script_block(self) -> None:
        hostile = {"name": "</script><script>alert(1)</script>", "c": "<!--", "u": " "}
        embedded = render.embed_json(hostile)
        self.assertNotIn("</script", embedded)
        self.assertNotIn("<!--", embedded)
        self.assertNotIn(" ", embedded)
        # The escaped text is still exactly the same JSON value.
        self.assertEqual(json.loads(embedded), hostile)

    def test_html_is_self_contained_and_escapes_title(self) -> None:
        model = {"project": "x", "profiles": []}
        html = render.render_html(model, "<b>title</b> & co")
        self.assertIn("&lt;b&gt;title&lt;/b&gt; &amp; co", html)
        self.assertNotIn("<b>title</b>", html)
        self.assertIn('<script id="diagram-data" type="application/json">', html)
        self.assert_no_fetchable_urls(html)
        # Outside the data block the only URL string is the SVG xmlns namespace identifier, an inert string, not a resource.
        markup = re.sub(r'<script id="diagram-data"[^>]*>.*?</script>', "", html, flags=re.S)
        self.assertEqual(set(re.findall(r"https?://[^\s\"')]+", markup)), {"http://www.w3.org/2000/svg"})

    @staticmethod
    def fetchable_urls(html: str) -> list[str]:
        """URLs in positions a browser would load: element src/href attributes,
        CSS @import and url(). Text content, including JSON data, is inert."""
        found = re.findall(r'<(?:script|link|img|iframe|video|audio|source|embed|object|use)[^>]+(?:src|href|data|xlink:href)="(https?://[^"]+)"', html)
        found += re.findall(r"@import\s+(?:url\()?['\"]?(https?://[^'\")\s]+)", html)
        found += re.findall(r"url\(\s*['\"]?(https?://[^'\")\s]+)", html)
        return found

    def assert_no_fetchable_urls(self, html: str) -> None:
        self.assertEqual(self.fetchable_urls(html), [], "no CDN, network asset, stylesheet or font may be loaded")

    def test_inert_diagnostic_urls_render_safely_and_external_resources_stay_rejected(self) -> None:
        """Retained Verilator warnings quote documentation links verbatim; they
        must survive unchanged as inert text while any fetchable external
        resource is still rejected by the same checks."""
        warning = "%Warning-WIDTHEXPAND: x.sv:1:2: Operator ASSIGN expects 32 bits ... For warning description see https://verilator.org/warn/WIDTHEXPAND?v=5.052"
        hostile = '<script src="https://evil.example/x.js"></script><link rel="stylesheet" href="https://evil.example/x.css">'
        model = {
            "project": "x",
            "profiles": [{"name": "p", "verilator": {"warning_lines": [warning, hostile], "diagnostics": ["see https://verilator.org/guide/latest/exe_verilator.html"]}}],
        }
        html = render.render_html(model, "t")
        self.assert_no_fetchable_urls(html)
        self.assertIn("verilator.org/warn/WIDTHEXPAND", html, "diagnostic text is retained verbatim, not stripped")
        self.assertNotIn(hostile, html, "markup inside data is escaped, never emitted as HTML")
        embedded = re.search(r'<script id="diagram-data"[^>]*>(.*?)</script>', html, flags=re.S).group(1)
        self.assertEqual(json.loads(embedded)["profiles"][0]["verilator"]["warning_lines"], [warning, hostile])
        # Negative control: a real external resource in a fetchable position is caught.
        self.assertEqual(self.fetchable_urls('<html><img src="https://evil.example/pixel.png"></html>'), ["https://evil.example/pixel.png"])
        self.assertEqual(self.fetchable_urls("<style>body{background:url(https://evil.example/bg.png)}</style>"), ["https://evil.example/bg.png"])
        self.assertIn("__TITLE__", (render.VIEWER_DIR / "viewer.html").read_text(encoding="utf-8"))
        self.assertNotIn("__TITLE__", html)
        self.assertNotIn("__DATA__", html)
        self.assertNotIn("__JS__", html)
        self.assertNotIn("__CSS__", html)

    def test_viewer_never_uses_inner_html(self) -> None:
        js = (render.VIEWER_DIR / "viewer.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("outerHTML", js)
        self.assertNotIn("insertAdjacentHTML", js)
        self.assertNotIn("document.write", js)
        self.assertNotIn("eval(", js)
        # Keyboard contract mentioned in the issue: search focus, hierarchy navigation, escape.
        for key in ('"/"', '"Escape"', '"ArrowUp"', '"ArrowDown"', '"ArrowLeft"', '"ArrowRight"', '"Enter"'):
            self.assertIn(key, js)
        self.assertIn('tabindex: "0"', js)
        self.assertIn('role: "button"', js)
        self.assertIn("if (!profile.instances.length) return;", js, "blocked profiles must not throw on navigation keys")
        self.assertIn("try { path = decodeURIComponent", js, "malformed URL fragments must not throw")


if __name__ == "__main__":
    unittest.main()
