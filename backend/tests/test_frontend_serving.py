"""Serving the built frontend: files, client-side routes, and the boundaries.

The builds under test are small fakes in a temporary directory (AGENTS.md,
rule 10), shaped like what ``npm run build`` produces: ``index.html`` and
hashed files under ``assets/``.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hugging_raid.errors import ErrorEnvelope
from hugging_raid.main import create_app
from hugging_raid.settings import Settings

INDEX_HTML = "<!doctype html><html><body><div id=root></div></body></html>"
ASSET_JS = "console.log('bundled');"
ICON_SVG = "<svg xmlns='http://www.w3.org/2000/svg'/>"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (build / "assets" / "app-B1c2d3.js").write_text(ASSET_JS, encoding="utf-8")
    (build / "favicon.svg").write_text(ICON_SVG, encoding="utf-8")
    return build


def _client(dist_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(static_dir=dist_dir)))


def test_the_root_answers_index_html(dist: Path) -> None:
    response = _client(dist).get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == INDEX_HTML


def test_index_html_is_revalidated_so_an_upgrade_reaches_the_browser(dist: Path) -> None:
    # A cached index.html would keep naming the previous build's files (D27).
    for path in ("/", "/models/org--model-name"):
        response = _client(dist).get(path)

        assert response.headers["cache-control"] == "no-cache", path


def test_a_hashed_build_file_may_be_kept_forever(dist: Path) -> None:
    response = _client(dist).get("/assets/app-B1c2d3.js")

    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_an_unhashed_file_is_revalidated_like_the_entry_point(dist: Path) -> None:
    response = _client(dist).get("/favicon.svg")

    assert response.headers["cache-control"] == "no-cache"


def test_a_client_side_route_answers_index_html(dist: Path) -> None:
    response = _client(dist).get("/models/org--model-name")

    assert response.status_code == 200
    assert response.text == INDEX_HTML


def test_a_real_file_is_served_with_its_media_type(dist: Path) -> None:
    client = _client(dist)

    script = client.get("/assets/app-B1c2d3.js")
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/javascript")
    assert script.text == ASSET_JS

    icon = client.get("/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")


def test_a_missing_file_is_a_json_404_never_index_html(dist: Path) -> None:
    response = _client(dist).get("/assets/missing.js")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "not_found"
    assert "doctype" not in response.text.lower()


def test_nothing_under_api_falls_back_to_index_html(dist: Path) -> None:
    response = _client(dist).get("/api/no-such-thing")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    assert "doctype" not in response.text.lower()


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("/..%2F..%2F..%2Fetc%2Fpasswd", "encoded dot-dot segments"),
        ("/%2e%2e/%2e%2e/etc/passwd", "dot-dot written with encoded dots"),
        ("/%2Fetc%2Fpasswd", "an absolute path"),
        ("/assets/..%2f..%2fsecret", "dot-dot under a real directory"),
        ("/..\\..\\secret", "backslash trickery"),
    ],
)
def test_traversal_never_leaves_the_static_directory(dist: Path, path: str, why: str) -> None:
    del why  # the parameter names say it; pytest shows it
    response = _client(dist).get(path)

    assert response.status_code == 404, path
    assert response.headers["content-type"] == "application/json"


def test_a_symlink_out_is_refused(tmp_path: Path, dist: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("outside", encoding="utf-8")
    (dist / "assets" / "leak.js").symlink_to(outside)

    response = _client(dist).get("/assets/leak.js")

    assert response.status_code == 404
    assert "outside" not in response.text


def test_without_a_static_directory_the_api_still_works(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings(static_dir=tmp_path / "absent")))

    root = client.get("/")
    assert root.status_code == 404
    assert root.headers["content-type"] == "application/json"
    assert client.get("/api/health").status_code == 200


def test_without_index_html_the_root_answers_the_envelope(tmp_path: Path) -> None:
    empty = tmp_path / "dist"
    empty.mkdir()

    response = _client(empty).get("/")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"


def test_a_head_request_answers_without_a_body(dist: Path) -> None:
    response = _client(dist).head("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.read() == b""


def test_the_settings_environment_reaches_the_app(
    dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HFRAID_STATIC_DIR", str(dist))
    client = TestClient(create_app())

    assert client.get("/").text == INDEX_HTML
