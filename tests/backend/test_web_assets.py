"""Check all files the browser discovers from the home page."""

import re
from urllib.parse import urljoin

from fastapi.testclient import TestClient

from simplettsworkflow.app import app


def test_homepage_styles_and_module_dependencies_are_served():
    client = TestClient(app)
    html = client.get("/").text
    pending = set(re.findall(r'(?:href|src)="(/static/[^"]+)"', html))
    assert any(".css" in url for url in pending)
    assert any(".js" in url for url in pending)
    visited = set()
    while pending:
        url = pending.pop()
        if url in visited:
            continue
        visited.add(url)
        response = client.get(url)
        assert response.status_code == 200, url
        content_type = response.headers["content-type"]
        if url.split("?")[0].endswith(".css"):
            assert "text/css" in content_type, url
            continue
        assert "javascript" in content_type, url
        imports = re.findall(r'''(?:from\s+|import\s+)["'](\.[^"']+)["']''', response.text)
        pending.update(urljoin(url, path) for path in imports)
