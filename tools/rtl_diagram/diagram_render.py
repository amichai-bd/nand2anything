"""Render the self-contained offline HTML viewer.

The viewer is a single file: the CSS, JavaScript and JSON model are inlined
from the checked-in template so no network request or CDN is ever needed.
Data reaches the page only through a JSON script block; the JavaScript sets
text content, never HTML, so instance and module names are never interpreted
as markup. This module escapes the JSON so a ``</script>`` sequence in data
cannot close the block.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

VIEWER_DIR = Path(__file__).resolve().parent / "viewer"


def embed_json(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    # \u003c is a valid JSON escape for '<', so the text stays parseable while
    # never containing a literal '</' or '<!--' sequence inside the script.
    return (
        text.replace("</", "\\u003c/")
        .replace("<!--", "\\u003c!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(model: dict[str, Any], title: str) -> str:
    template = (VIEWER_DIR / "viewer.html").read_text(encoding="utf-8")
    css = (VIEWER_DIR / "viewer.css").read_text(encoding="utf-8")
    js = (VIEWER_DIR / "viewer.js").read_text(encoding="utf-8")
    if "</script" in js.lower() or "</style" in css.lower():
        raise ValueError("viewer assets must not contain closing script/style tags")
    return (
        template.replace("__TITLE__", html.escape(title, quote=True))
        .replace("__CSS__", css)
        .replace("__JS__", js)
        .replace("__DATA__", embed_json(model))
    )
