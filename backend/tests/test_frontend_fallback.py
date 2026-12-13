"""The fallback rules of the single-page frontend, corner by corner.

The decided behaviour (orchestrator decision 1):

* a path naming a real file in the static directory is served that file;
* a missing path under assets/ or under api/ never gets index.html;
* any other missing path gets index.html when the request accepts HTML
  (its Accept header contains text/html), and the JSON 404 envelope when it
  does not;
* a dot in the last segment is not, by itself, a reason to refuse the fallback:
  repository ids contain dots (org/Qwen2.5-7B).
"""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hugging_raid.errors import ErrorEnvelope
from hugging_raid.main import create_app
from hugging_raid.settings import Settings

INDEX_HTML = "<!doctype html><html><body>INDEX</body></html>"
ASSET_JS = "console.log('bundled');"
HTML = "text/html"
JSON = "application/json"

REAL_ROUTE = "/models/org--model-name"
DOTTED_ROUTE = "/org/Qwen2.5-7B"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (build / "assets" / "app-B1c2d3.js").write_text(ASSET_JS, encoding="utf-8")
    (build / "a b.txt").write_text("space file", encoding="utf-8")
    (build / "résumé.txt").write_text("accent file", encoding="utf-8")
    (build / ".hidden").write_text("dotfile content", encoding="utf-8")
    return build


def _client(dist_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(static_dir=dist_dir)), raise_server_exceptions=False)


def _is_index(response: Any) -> bool:
    return bool(response.text == INDEX_HTML and response.headers["content-type"].startswith(HTML))


# --- decision 1, the four quadrants -------------------------------------------


def test_a_real_file_is_served_whatever_the_accept(dist: Path) -> None:
    client = _client(dist)

    for accept in (HTML, JSON, "image/png"):
        response = client.get("/assets/app-B1c2d3.js", headers={"Accept": accept})
        assert response.status_code == 200, accept
        assert response.text == ASSET_JS


@pytest.mark.parametrize("accept", ["text/html", "application/json", "*/*"])
def test_a_missing_path_under_assets_never_gets_index_html(dist: Path, accept: str) -> None:
    client = _client(dist)

    response = client.get("/assets/missing.js", headers={"Accept": accept})

    assert response.status_code == 404, accept
    assert response.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(response.json())
    assert INDEX_HTML not in response.text


@pytest.mark.parametrize("accept", ["text/html", "application/json", "*/*"])
def test_a_missing_path_under_api_never_gets_index_html(dist: Path, accept: str) -> None:
    client = _client(dist)

    response = client.get("/api/no-such-thing", headers={"Accept": accept})

    assert response.status_code == 404, accept
    assert response.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(response.json())


def test_a_missing_route_gets_index_html_for_a_client_that_accepts_html(dist: Path) -> None:
    client = _client(dist)

    response = client.get(REAL_ROUTE, headers={"Accept": "text/html,application/xhtml+xml"})

    assert response.status_code == 200
    assert _is_index(response)


# Decision 1: a client that does not accept HTML gets the JSON 404 envelope,
# never the application entry point.
def test_a_missing_route_for_a_json_client_gets_the_envelope_not_index(dist: Path) -> None:
    client = _client(dist)

    response = client.get(REAL_ROUTE, headers={"Accept": "application/json"})

    assert response.status_code == 404, "a JSON client must not be answered with HTML"
    assert response.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(response.json())


# Decision 1, for another non-HTML client.
def test_a_missing_route_for_an_image_client_gets_the_envelope_not_index(dist: Path) -> None:
    client = _client(dist)

    response = client.get(REAL_ROUTE, headers={"Accept": "image/png"})

    assert response.status_code == 404
    assert response.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(response.json())


# Decision 1: repository ids contain dots, so a dot in the last segment does
# not refuse the fallback ("Qwen2.5-7B" is a client-side route, not a file).
def test_a_dotted_client_route_still_gets_index_html_for_an_html_client(dist: Path) -> None:
    client = _client(dist)

    response = client.get(DOTTED_ROUTE, headers={"Accept": "text/html"})

    assert response.status_code == 200, "a dot in the last segment must not refuse the fallback"
    assert _is_index(response)


# Decision 1, for a path that looks even more like a file: only assets/ and
# api/ refuse the fallback.
def test_a_missing_path_with_an_extension_still_falls_back_for_an_html_client(
    dist: Path,
) -> None:
    client = _client(dist)

    response = client.get("/missing.js", headers={"Accept": "text/html"})

    assert response.status_code == 200, "only assets/ and api/ refuse the fallback"
    assert _is_index(response)


# Decision 1: /assets/ itself is a missing path under assets/ (there is no
# assets/index.html), so it answers the envelope, not the entry point.
def test_a_directory_without_index_html_under_assets_is_not_the_entry_point(
    dist: Path,
) -> None:
    client = _client(dist)

    response = client.get("/assets/", headers={"Accept": "text/html"})

    assert response.status_code == 404
    assert response.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(response.json())


# --- encoded traversal and odd paths ------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/%2E%2E/%2E%2E/etc/passwd",  # dot-dot with encoded uppercase dots
        "/%252e%252e/secret",  # double-encoded dot-dot
        "/file%00.txt",  # a NUL byte in the path
        "/%5C..%5Csecret",  # an encoded backslash
        "//etc/passwd",  # a doubled leading slash
        "/assets/..%2F..%2F..%2Fsecret",  # encoded dot-dot under a real directory
    ],
)
def test_odd_paths_never_serve_anything_outside_the_static_directory(dist: Path, path: str) -> None:
    passwd = Path("/etc/passwd").read_text(encoding="utf-8", errors="replace")[:200]
    client = _client(dist)

    response = client.get(path)

    assert response.status_code in (200, 404), path
    assert passwd not in response.text, path  # nothing from a real outside file
    assert "secret" not in response.text, path


def test_a_symlinked_directory_out_is_refused(tmp_path: Path, dist: Path) -> None:
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    (outside / "real.js").write_text("OUTSIDE SECRET", encoding="utf-8")
    (dist / "linkdir").symlink_to(outside, target_is_directory=True)

    response = _client(dist).get("/linkdir/real.js")

    assert response.status_code == 404
    assert "OUTSIDE SECRET" not in response.text


def test_a_file_name_with_a_space_is_served(dist: Path) -> None:
    response = _client(dist).get("/a%20b.txt")

    assert response.status_code == 200
    assert response.text == "space file"


def test_a_non_ascii_file_name_is_served(dist: Path) -> None:
    response = _client(dist).get("/r%C3%A9sum%C3%A9.txt")

    assert response.status_code == 200
    assert response.text == "accent file"


def test_encoded_dot_dot_in_the_middle_that_stays_inside_serves_the_target(dist: Path) -> None:
    response = _client(dist).get("/assets/..%2Findex.html")

    assert response.status_code == 200
    assert _is_index(response)


def test_repeated_slashes_inside_the_path_collapse(dist: Path) -> None:
    response = _client(dist).get("/assets//app-B1c2d3.js")

    assert response.status_code == 200
    assert response.text == ASSET_JS


# A path component longer than the file system's name limit is a missing
# path: a 404 for a client that does not accept HTML, index.html for one that
# does, and never a server error.
def test_a_very_long_path_is_not_a_server_error(dist: Path) -> None:
    client = _client(dist)
    long_name = "a" * 300

    json_client = client.get(f"/{long_name}.txt", headers={"Accept": JSON})
    html_client = client.get(f"/{long_name}", headers={"Accept": HTML})

    assert json_client.status_code == 404
    assert json_client.headers["content-type"] == JSON
    ErrorEnvelope.model_validate(json_client.json())
    assert html_client.status_code == 200
    assert _is_index(html_client)


def test_head_on_a_client_side_route_answers_without_a_body(dist: Path) -> None:
    response = _client(dist).head(REAL_ROUTE, headers={"Accept": "text/html"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(HTML)
    assert response.content == b""


def test_a_dotfile_in_the_static_directory_is_served_like_any_real_file(dist: Path) -> None:
    # Reported behaviour, per decision 1: .hidden names a real file, so it is
    # served. Worth knowing for the day the build lands a dotfile that should
    # stay private.
    response = _client(dist).get("/.hidden")

    assert response.status_code == 200
    assert response.text == "dotfile content"
