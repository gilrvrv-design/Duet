"""The Hub's pages share one nav bar (duet.studio.api.pages): every page lists every
page, and marks its own. And one status bar, at the top of each."""

import re
from html import escape

from fastapi.testclient import TestClient

from duet.rig_sim.view import standalone
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.pages import PAGES
from duet.studio.api.routes.firmware import served_view
from helpers import ROOT, served_pages


def test_every_page_has_the_nav_bar_with_itself_marked():
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    for path, name in PAGES:
        html = client.get(path).text
        nav = re.search(r'<nav class="site-nav".*?</nav>', html, re.S).group(0)
        assert re.findall(r'href="([^"]+)"', nav) == [p for p, _ in PAGES]
        assert re.findall(r'aria-current="page">([^<]+)<', nav) == [name]
    assert {p for p, _ in PAGES} <= set(served_pages())
    for path in set(served_pages()) - {p for p, _ in PAGES}:  # reached from a page's links
        nav = re.search(r'<nav class="site-nav".*?</nav>', client.get(path).text, re.S).group(0)
        assert re.findall(r'href="([^"]+)"', nav) == [p for p, _ in PAGES]
        assert "aria-current" not in nav


def test_every_page_defines_the_colours_its_nav_bar_uses():
    """The nav bar is the same on every page, so each page names its colours the same."""
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    for path in served_pages():
        html = client.get(path).text
        nav = re.search(r"<style>[^<]*\.site-nav.*?</style>", html, re.S).group(0)
        for token in set(re.findall(r"var\((--[a-z-]+)", nav)):
            assert f"{token}:" in html, (path, token)


def test_every_working_diagram_is_the_one_and_its_page_defines_its_colours():
    """The system check, the firmware lab and the Play page draw their diagrams with the
    one working diagram (working_diagram.html), each in its own colours."""
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    diagram = (ROOT / "src" / "duet" / "studio" / "api" / "working_diagram.html").read_text()
    drawn = {path: client.get(path).text for path in served_pages()}
    drawn = {path: html for path, html in drawn.items() if diagram in html}
    assert set(drawn) == {"/", "/v1/firmware-lab", "/v1/system-check"}
    for path, html in drawn.items():
        assert html.count(diagram) == 1
        for token in set(re.findall(r"var\((--[a-z-]+)", diagram)):
            assert f"{token}:" in html, (path, token)


def test_every_page_has_the_status_bar_first():
    """Every page the Hub serves, a firmware test's view (stored without one) too: the bar
    first in the page's body, once."""
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    pages = {path: client.get(path).text for path in served_pages()}
    pages["a firmware test's view"] = served_view(standalone([]))
    for name, html in pages.items():
        assert html.count('<div class="duet-status"') == 1, name
        assert html.index("<nav") > html.index("</script>", html.index("duet-status")), name


def test_every_page_links_to_the_source_through_its_one_url():
    """The repository's URL is put in where a page asks for it (REPO_PLACEHOLDER): the
    status bar's commit link, the architecture page's docs, the lab's text."""
    from duet import REPO_PLACEHOLDER, REPO_URL
    from duet.rig_sim.view import lab_about

    client = TestClient(create_app(store=new_store(), live_inputs={}))
    pages = {path: client.get(path).text for path in served_pages()}
    pages["a firmware test's view"] = served_view(standalone([]))
    pages["the lab's text"] = lab_about()
    for name, html in pages.items():
        assert REPO_PLACEHOLDER not in html, name
        assert REPO_URL in html, name
    assert f'href="{REPO_URL}/blob/main/docs/modules.md"' in pages["/v1/architecture"]
    assert f'const REPO = "{REPO_URL}/commit/";' in pages["/"]


def test_the_architecture_page_shows_the_diagrams_the_docs_draw():
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    html = client.get("/v1/architecture").text
    for name in ("system-architecture", "firmware-objects"):
        assert f'src="/v1/architecture/{name}.svg"' in html
        svg = client.get(f"/v1/architecture/{name}.svg")
        assert svg.headers["content-type"] == "image/svg+xml"
        assert svg.content == (ROOT / "docs" / "images" / f"{name}.svg").read_bytes()
    assert client.get("/v1/architecture/wiring.svg").status_code == 404
    assert 'href="/v1/architecture#firmware"' in client.get("/v1/firmware-lab").text
    how = client.get("/v1/how").text
    assert 'href="/v1/architecture#system"' in how and 'href="/v1/architecture#firmware"' in how


def test_the_container_has_the_diagrams():
    """The image is built without docs/, but for the diagrams the Hub serves."""
    assert "!docs/images" in (ROOT / ".dockerignore").read_text().split()
    assert "COPY docs/images docs/images" in (ROOT / "Dockerfile").read_text()


def test_the_how_page_shows_the_bench_wiring_the_docs_draw():
    """The wiring page, as it is in docs/, framed on the How page; the image is built
    without docs/, but for it and the diagrams."""
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    assert (
        '<iframe class="wiring" src="/v1/how/wiring/bench-wiring.html"'
        in client.get("/v1/how").text
    )
    wiring = client.get("/v1/how/wiring/bench-wiring.html")
    assert wiring.headers["content-type"].startswith("text/html")
    assert wiring.text == (ROOT / "docs" / "bench-wiring.html").read_text(encoding="utf-8")
    assert client.get("/v1/how/wiring/rig-guide.html").status_code == 404
    assert "!docs/bench-wiring.html" in (ROOT / ".dockerignore").read_text().split()
    assert "COPY docs/bench-wiring.html docs/bench-wiring.html" in (ROOT / "Dockerfile").read_text()


def test_the_how_page_has_each_section_and_jumps_to_it():
    from duet.studio.api.routes.how import SECTIONS

    html = TestClient(create_app(store=new_store(), live_inputs={})).get("/v1/how").text
    for anchor in SECTIONS:
        assert f'id="{anchor}"' in html and f'href="#{anchor}"' in html
    assert "<!--HOW" not in html  # every number filled in


def test_each_file_the_how_page_names_is_in_the_repository():
    """A file renamed or moved is not left named on the page: each path it cites, from
    the repository's root or, for the Python packages, from src/."""
    html = TestClient(create_app(store=new_store(), live_inputs={})).get("/v1/how").text
    cited = [
        path
        for code in re.findall(r'<code class="src">([^<]+)</code>', html)
        for path in code.split(" · ")
    ]
    assert "duet/listener/expected.py" in cited
    for path in cited:
        assert (ROOT / path).is_file() or (ROOT / "src" / path).is_file(), path


def test_the_how_page_shows_the_lab_s_own_text_and_the_scenarios_way():
    """One source each: the lab's text, unfolded; the scenarios' chain, which the system
    check links to instead of carrying."""
    from duet.rig_sim.view import lab_about
    from duet.studio.architecture import COMPONENTS
    from duet.studio.system_check import IN_A_SCENARIO

    client = TestClient(create_app(store=new_store(), live_inputs={}))
    html = client.get("/v1/how").text
    assert lab_about(unfolded=True) in html and lab_about() != lab_about(unfolded=True)
    for c in COMPONENTS:
        assert f"<b>{escape(c.name)}</b><span> · {escape(IN_A_SCENARIO[c.key])}</span>" in html
    check = client.get("/v1/system-check").text
    assert 'href="/v1/how#scenario"' in check and 'id="chain"' not in check


def test_the_how_page_s_numbers_are_the_code_s():
    from duet.conductor.perform import LOOKAHEAD_US
    from duet.instruments.kinematics import reachability
    from duet.instruments.profile import robot_profile
    from duet.music.pitch import midi_to_name
    from duet.studio.api.routes.how import profile_file

    robot = robot_profile()
    html = TestClient(create_app(store=new_store(), live_inputs={})).get("/v1/how").text
    table = re.search(r'<table class="reach">.*?</table>', html, re.S).group(0)
    matrix = reachability(robot)
    rows = re.findall(r'<th scope="row">([^<]+)</th>(.*?)</tr>', table)
    assert [name for name, _ in rows] == [midi_to_name(p) for p in matrix.pitches]
    shown = [[int(ms) for ms in re.findall(r"<td[^>]*>(\d+)</td>", cells)] for _, cells in rows]
    assert shown == [[round(s * 1000) for s in row] for row in matrix.seconds]
    kin, striker = robot.kinematics, robot.striker
    assert f"{kin.v_max_mm_s:,g} mm/s" in html and f"{kin.a_max_mm_s2:,g} mm/s²" in html
    assert f"{striker.latency_ms:g} ms before the beat" in html
    assert f"{LOOKAHEAD_US / 1e6:g} s before its time" in html
    assert (ROOT / profile_file(robot)).is_file() and profile_file(robot) in html


def test_every_piano_sample_the_pages_ask_for_is_served():
    """The pages' piano (piano.js) names each recording by a formula (every 3 semitones,
    C, D♯, F♯ or A and the octave); each name it makes is a file in piano/, and each file
    is one it asks for."""
    html = (ROOT / "src" / "duet" / "studio" / "api" / "piano.js").read_text()
    loop = re.search(r"for \(let p = (\d+); p <= (\d+); p \+= (\d+)\)", html)
    low, high, step = map(int, loop.groups())
    letters = re.search(r"const name = \(p\) => \(\{ ([^}]+) \}\)\[p % 12\]", html).group(1)
    letter = {int(k): v.strip('"') for k, v in (pair.split(": ") for pair in letters.split(", "))}
    asked = {f"{letter[p % 12]}{p // 12 - 1}.mp3" for p in range(low, high + 1, step)}
    served = {p.name for p in (ROOT / "src" / "duet" / "studio" / "api" / "piano").glob("*.mp3")}
    assert asked == served and len(asked) == 30


def test_three_js_is_served_by_the_site_gzipped_and_kept():
    """The Play page's three.js comes from the site, as vendored (its licence beside it),
    gzipped for a browser that takes it, and kept: its name carries its version."""
    import gzip

    from duet.studio.api.routes.play import THREE, VENDOR

    client = TestClient(create_app())
    assert f'"/vendor/{THREE}"' in client.get("/").text
    raw = (VENDOR / THREE).read_bytes()
    packed = client.get(f"/vendor/{THREE}", headers={"Accept-Encoding": "gzip"})
    assert (
        packed.headers["content-encoding"] == "gzip"
        and "immutable" in packed.headers["cache-control"]
    )
    assert packed.content == raw  # unpacked by the client
    assert len(gzip.compress(raw)) < len(raw) / 3
    plain = client.get(f"/vendor/{THREE}", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.content == raw
    assert "MIT License" in (VENDOR / "three-LICENSE").read_text()
