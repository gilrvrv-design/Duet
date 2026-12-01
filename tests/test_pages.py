"""The Hub's pages share one nav bar (duet.studio.api.pages): every page lists every
page, and marks its own. And one status bar, at the top of each."""

import re

from fastapi.testclient import TestClient

from duet.rig_sim.view import standalone
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.pages import PAGES
from duet.studio.api.routes.firmware import served_view
from helpers import ROOT


def test_every_page_has_the_nav_bar_with_itself_marked():
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    for path, name in PAGES:
        html = client.get(path).text
        nav = re.search(r'<nav class="site-nav".*?</nav>', html, re.S).group(0)
        assert re.findall(r'href="([^"]+)"', nav) == [p for p, _ in PAGES]
        assert re.findall(r'aria-current="page">([^<]+)<', nav) == [name]


def test_every_page_has_the_status_bar_first():
    """Every page the Hub serves, a firmware test's view (stored without one) too: the bar
    first in the page's body, once."""
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    pages = {path: client.get(path).text for path, _ in PAGES}
    pages["a firmware test's view"] = served_view(standalone([]))
    for name, html in pages.items():
        assert html.count('<div class="duet-status"') == 1, name
        assert html.index("duet-status") < html.index('<div class="wrap">'), name
        assert html.index("<nav") > html.index("</script>", html.index("duet-status")), name


def test_the_architecture_page_shows_the_diagrams_the_docs_draw():
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    html = client.get("/v1/architecture").text
    for name in ("system-architecture", "firmware-objects"):
        assert f'src="/v1/architecture/{name}.svg"' in html
        svg = client.get(f"/v1/architecture/{name}.svg")
        assert svg.headers["content-type"] == "image/svg+xml"
        assert svg.content == (ROOT / "docs" / "images" / f"{name}.svg").read_bytes()
    assert client.get("/v1/architecture/wiring.svg").status_code == 404
    assert "github.com/gilrvrv-design/Duet/blob/main/docs/modules.md" in html
    assert 'href="/v1/architecture#firmware"' in client.get("/v1/firmware-lab").text


def test_the_container_has_the_diagrams():
    """The image is built without docs/, but for the diagrams the Hub serves."""
    assert "!docs/images" in (ROOT / ".dockerignore").read_text().split()
    assert "COPY docs/images docs/images" in (ROOT / "Dockerfile").read_text()
