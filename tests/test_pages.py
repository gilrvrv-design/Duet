"""The Hub's pages share one nav bar (duet.studio.api.pages): every page lists every
page, and marks its own."""

import re

from fastapi.testclient import TestClient

from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.pages import PAGES


def test_every_page_has_the_nav_bar_with_itself_marked():
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    for path, name in PAGES:
        html = client.get(path).text
        nav = re.search(r'<nav class="site-nav".*?</nav>', html, re.S).group(0)
        assert re.findall(r'href="([^"]+)"', nav) == [p for p, _ in PAGES]
        assert re.findall(r'aria-current="page">([^<]+)<', nav) == [name]
