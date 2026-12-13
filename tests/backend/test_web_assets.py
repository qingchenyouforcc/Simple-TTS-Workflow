"""Check all files the browser discovers from the home page."""

import re
from urllib.parse import urljoin

from fastapi.testclient import TestClient

from simplettsworkflow.app import app


def test_homepage_styles_and_module_dependencies_are_served():
    client = TestClient(app)
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache"
    html = page.text
    prefix = re.search(r'src="(/static/v-[0-9a-f]+/)app.js"', html).group(1)
    pending = set(re.findall(r'(?:href|src)="(/static/[^"]+)"', html))
    assert any(".css" in url for url in pending)
    assert any(".js" in url for url in pending)
    visited = set()
    while pending:
        url = pending.pop()
        if url in visited:
            continue
        assert url.startswith(prefix), url
        visited.add(url)
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["cache-control"] == "no-cache"
        content_type = response.headers["content-type"]
        if url.split("?")[0].endswith(".css"):
            assert "text/css" in content_type, url
            continue
        assert "javascript" in content_type, url
        imports = re.findall(r'''(?:from\s+|import\s+|import\()["'](\.[^"']+)["']''', response.text)
        pending.update(urljoin(url, path) for path in imports)
    assert prefix + "script/profiles.js" in visited
