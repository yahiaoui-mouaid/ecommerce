import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_alpine_component_used_in_templates_is_registered():
    """The CSP build of Alpine silently does nothing for an unknown x-data name."""
    used = set()
    for template in (ROOT / "templates").rglob("*.html"):
        used |= set(re.findall(r'x-data="([A-Za-z]+)"', template.read_text(encoding="utf-8")))
    app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
    registered = set(re.findall(r'Alpine\.data\("([A-Za-z]+)"', app_js))
    assert used, "no components found: check the pattern"
    assert used <= registered, f"not registered in app.js: {sorted(used - registered)}"
