#!/usr/bin/env python3
"""Unit tests for agents/skills/web-artifact/scripts/html_lint.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
LINT_PATH = ROOT / "agents/skills/web-artifact/scripts/html_lint.py"


def load_lint():
    spec = importlib.util.spec_from_file_location("web_artifact_html_lint", LINT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


LINT = load_lint()

CLEAN_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Stack Overview: Clean Report</title>
  <style>
    :root { --bg: #fff; --fg: #111; }
    [data-theme="dark"] { --bg: #111; --fg: #eee; }
    main { padding: 0 24px; }
    .sidebar { max-width: 280px; }
    .search-input { max-width: 360px; }
    table { width: 100%; table-layout: fixed; }
    @media (max-width: 900px) {
      .sidebar { width: 100%; max-width: 100%; }
    }
  </style>
</head>
<body>
  <main>
    <div role="button" tabindex="0">
      <span>Item one</span>
      <button type="button">Filter pill</button>
    </div>
    <table><tr><td>Cell A</td></tr></table>
    <table><tr><td>Cell B</td></tr></table>
    <code>example - not prose</code>
  </main>
  <script>
    const saved = localStorage.getItem("theme") || "light";
    document.documentElement.dataset.theme = saved;
    const jsLiteral = "dash \u2014 inside script is ignored";
  </script>
</body>
</html>
"""


class WebArtifactLintTests(unittest.TestCase):
    def test_clean_artifact_passes_with_zero_errors_and_warnings(self):
        issues = LINT.lint_html(CLEAN_HTML)
        self.assertEqual(issues, [])

    def test_catches_layout_max_width_but_allows_media_query_and_widgets(self):
        html = """<!doctype html>
<html><head><style>
  .content { max-width: 1080px; }
  p { max-width: 78ch; }
  .tooltip { max-width: 240px; }
  @media (max-width: 768px) {
    body { padding: 12px; }
  }
</style></head>
<body><div style="max-width: 900px">Narrow box</div></body></html>
"""
        issues = LINT.lint_html(html)
        max_w = [i for i in issues if i.code == "max-width"]
        self.assertEqual(len(max_w), 3)
        self.assertTrue(any("1080px" in i.message for i in max_w))
        self.assertTrue(any("78ch" in i.message for i in max_w))
        self.assertTrue(any("900px" in i.message for i in max_w))

    def test_catches_dashes_and_spaced_hyphens_in_visible_copy_and_attributes(self):
        html = (
            "<!doctype html><html><body>"
            "<p>Summary \u2014 first part</p>"
            "<p>Pages 1\u20135</p>"
            "<input placeholder=\"Filter items - all\">"
            "<pre>keep \u2014 verbatim inside pre</pre>"
            "</body></html>"
        )
        issues = LINT.lint_html(html, fragment=True)
        codes = [i.code for i in issues]
        self.assertEqual(codes, ["em-dash", "en-dash", "spaced-hyphen"])

    def test_catches_nested_interactive_buttons_and_links(self):
        html = '<div><button>Outer <button>Inner pill</button></button><a href="#x"><button>Bad</button></a></div>'
        issues = LINT.lint_html(html, fragment=True)
        nested = [i for i in issues if i.code == "nested-interactive"]
        self.assertEqual(len(nested), 2)

    def test_warns_on_missing_theme_and_unfixed_multi_tables_and_strict_cli(self):
        html = "<!doctype html><html><body><table><tr><td>1</td></tr></table><table><tr><td>2</td></tr></table></body></html>"
        issues = LINT.lint_html(html)
        codes = {i.code for i in issues}
        self.assertEqual(codes, {"theme-toggle", "table-alignment"})
        self.assertTrue(all(i.severity == "warning" for i in issues))

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "page.html"
            p.write_text(html, encoding="utf-8")
            ok = subprocess.run([sys.executable, str(LINT_PATH), str(p)], capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0)
            strict = subprocess.run([sys.executable, str(LINT_PATH), "--strict", str(p)], capture_output=True, text=True)
            self.assertEqual(strict.returncode, 1)


if __name__ == "__main__":
    unittest.main()
