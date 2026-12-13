"""The edits routes (D26): the owner's answers, outside the archive.

The manifest and the files under ``/models`` are never touched; only the
effective values the API reports change. These tests cover the routes, the
validation, the 404s, the envelope, and the two jobs that may run beside an
edit: Update (which leaves the file alone) and Delete (which removes it).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from hugging_raid.archive.edits import UserEdits, edits_path, read_edits
from hugging_raid.archive.manifest import HubBlock, read_manifest
from hugging_raid.errors import ErrorEnvelope
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import error_body, make_app, wait_until
from tests.test_scanner import complete_model, make_manifest

NAME = "org--model"
GGUF = "model-q4_k_m.gguf"
NEW_SHA = "2" * 40

EDITS: dict[str, Any] = {
    "format": ["safetensors"],
    "quantization": ["fp8"],
    "runtime": ["vllm"],
    "license": "mit",
    "parameter_count": 7,
    "tags": ["text-generation", "gguf"],
}
EDITED_FIELDS = ["format", "quantization", "runtime", "license", "parameter_count", "tags"]


def _hub() -> HubBlock:
    """A hub block whose captured values differ from the edits above."""
    return HubBlock(
        license="apache-2.0",
        tags=["text-generation"],
        card={"safetensors": {"parameters": {"BF16": 10}}},
    )


def _archived(tmp_path: Path) -> Path:
    """A complete model whose derived values are all known and all wrong."""
    return complete_model(
        tmp_path / "models",
        make_manifest(files=[(GGUF, 5)], upstream=[(GGUF, 5)], hub=_hub()),
    )


def _put(client: TestClient, body: dict[str, Any], name: str = NAME) -> Any:
    return client.put(f"/api/models/{name}/edits", json=body)


def _edits_file(tmp_path: Path) -> Path:
    return edits_path(tmp_path / "config", NAME)


def _tree_digest(root: Path) -> dict[str, str]:
    """Every file under *root* as ``relative path -> sha256``, nothing else."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _manifest_revision(tmp_path: Path) -> str | None:
    """The revision the model's manifest pins, to prove an Update really ran."""
    manifest = read_manifest(tmp_path / "models" / NAME)
    return manifest.revision if manifest is not None else None


def test_put_saves_one_file_and_reports_what_is_edited(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        response = _put(client, EDITS)

    assert response.status_code == 200
    assert response.json() == {"edits": EDITS, "edited_fields": EDITED_FIELDS}
    assert read_edits(tmp_path / "config", NAME) == UserEdits(**EDITS)
    assert _edits_file(tmp_path).is_file()


def test_the_edits_win_in_the_listing_and_the_detail(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, EDITS).status_code == 200
        (card,) = client.get("/api/models").json()["models"]
        detail = client.get(f"/api/models/{NAME}").json()

    for payload in (card, detail):
        assert payload["format"] == ["safetensors"]
        assert payload["quantization"] == ["fp8"]
        assert payload["runtime"] == ["vllm"]
        assert payload["license"] == "mit"
        assert payload["parameter_count"] == 7
        assert payload["tags"] == ["text-generation", "gguf"]
        assert payload["edited_fields"] == EDITED_FIELDS
        assert payload["edits"] == EDITS
    assert detail["path"] == str(tmp_path / "models" / NAME)


def test_an_unset_field_keeps_the_derived_or_captured_value(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, {"license": "mit"}).status_code == 200
        detail = client.get(f"/api/models/{NAME}").json()

    assert detail["format"] == ["gguf"]
    assert detail["quantization"] == ["Q4_K_M", "bf16"]
    assert detail["runtime"] == ["llama.cpp"]
    assert detail["license"] == "mit"
    assert detail["parameter_count"] == 10
    assert detail["tags"] == ["text-generation"]
    assert detail["edited_fields"] == ["license"]


def test_an_explicit_empty_list_means_unknown(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, {"format": []}).status_code == 200
        (card,) = client.get("/api/models").json()["models"]

    assert card["format"] == []
    assert card["edited_fields"] == ["format"]


def test_put_strips_text_and_drops_empty_and_duplicate_items(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        response = _put(
            client,
            {
                "license": "  mit  ",
                "tags": [" gguf ", "", "gguf", "gguf"],
                "format": ["  ", "safetensors"],
            },
        )

    assert response.status_code == 200
    edits = response.json()["edits"]
    assert edits["license"] == "mit"
    assert edits["tags"] == ["gguf"]
    assert edits["format"] == ["safetensors"]
    assert response.json()["edited_fields"] == ["format", "license", "tags"]


def test_no_field_set_writes_no_file(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        response = _put(client, {})

    assert response.status_code == 200
    assert response.json() == {
        "edits": {
            "format": None,
            "quantization": None,
            "runtime": None,
            "license": None,
            "parameter_count": None,
            "tags": None,
        },
        "edited_fields": [],
    }
    assert not (tmp_path / "config" / "edits").exists()


def test_blank_text_is_not_an_edit_but_a_list_is(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        response = _put(client, {"license": "   ", "tags": []})

    assert response.status_code == 200
    assert response.json()["edited_fields"] == ["tags"]
    assert read_edits(tmp_path / "config", NAME) == UserEdits(tags=[])


def test_validation_failures_are_the_422_envelope_and_write_nothing(
    tmp_path: Path,
) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())
    cases: list[dict[str, Any]] = [
        {"license": "x" * 121},
        {"tags": ["x" * 65]},
        {"tags": [f"item-{number}" for number in range(17)]},
        {"license": "bad\x00license"},
        {"tags": ["bad\x1fitem"]},
        {"format": ["fine", "bad\x00item"]},
        {"parameter_count": 0},
        {"parameter_count": 10**15 + 1},
        {"parameter_count": "many"},
    ]

    with TestClient(app) as client:
        for body in cases:
            response = _put(client, body)

            assert response.status_code == 422, body
            envelope = ErrorEnvelope.model_validate(response.json())
            assert envelope.error.code == "unprocessable_entity"
            assert envelope.error.retryable is False
    assert not (tmp_path / "config" / "edits").exists()


def test_a_422_never_echoes_the_request_body(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())
    body = {"license": "SENTINEL" + "x" * 200}

    with TestClient(app) as client:
        response = _put(client, body)

    assert response.status_code == 422
    assert "SENTINEL" not in response.text
    assert set(response.json()) == {"error"}
    assert set(error_body(response)) == {"code", "message", "retryable"}


def test_an_edit_is_refused_when_the_directory_is_not_archived(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    model_dir = tmp_path / "models" / NAME
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").write_bytes(b"0" * 5)

    with TestClient(app) as client:
        put = _put(client, EDITS)
        delete = client.delete(f"/api/models/{NAME}/edits")

    assert put.status_code == 404
    assert "not an archived model" in error_body(put)["message"]
    assert delete.status_code == 404
    assert not (tmp_path / "config" / "edits").exists()


def test_an_unknown_or_unsafe_name_is_a_404_not_a_path(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        unknown = _put(client, EDITS, name="nope")
        unsafe = _put(client, EDITS, name="%2e%2e")
        unsafe_delete = client.delete("/api/models/%2e%2e/edits")

    assert unknown.status_code == 404
    assert unsafe.status_code == 404
    assert unsafe_delete.status_code == 404
    assert not (tmp_path / "config" / "edits").exists()


def test_a_cross_origin_put_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        refused = client.put(
            f"/api/models/{NAME}/edits",
            json={"license": "mit"},
            headers={"Origin": "https://elsewhere.example"},
        )

    assert refused.status_code == 403
    assert error_body(refused)["code"] == "forbidden"
    assert read_edits(tmp_path / "config", NAME) is None


def test_delete_resets_the_effective_values_and_is_idempotent(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, EDITS).status_code == 200
        first = client.delete(f"/api/models/{NAME}/edits")
        (card,) = client.get("/api/models").json()["models"]
        second = client.delete(f"/api/models/{NAME}/edits")

    empty = {
        "edits": {
            "format": None,
            "quantization": None,
            "runtime": None,
            "license": None,
            "parameter_count": None,
            "tags": None,
        },
        "edited_fields": [],
    }
    assert first.status_code == 200
    assert first.json() == empty
    assert second.status_code == 200
    assert second.json() == empty
    assert card["format"] == ["gguf"]
    assert card["edited_fields"] == []
    assert card["edits"] is None
    assert not _edits_file(tmp_path).exists()


def test_a_corrupt_edits_file_never_breaks_a_read(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())
    _edits_file(tmp_path).parent.mkdir(parents=True)
    _edits_file(tmp_path).write_text('{"format": ["gguf"', encoding="utf-8")

    with TestClient(app) as client:
        listing = client.get("/api/models")
        detail = client.get(f"/api/models/{NAME}")

    assert listing.status_code == 200
    assert detail.status_code == 200
    assert listing.json()["models"][0]["format"] == ["gguf"]
    assert detail.json()["edited_fields"] == []


def test_deleting_the_model_removes_its_edits_file(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, EDITS).status_code == 200
        response = client.delete(f"/api/models/{NAME}")

    assert response.status_code == 200
    assert response.json()["deleted"] == "complete"
    assert not (tmp_path / "models" / NAME).exists()
    assert not _edits_file(tmp_path).exists()


def test_the_archive_tree_is_byte_identical_across_put_and_delete(tmp_path: Path) -> None:
    _archived(tmp_path)
    root = tmp_path / "models"
    before = _tree_digest(root)
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        assert _put(client, EDITS).status_code == 200
        after_put = _tree_digest(root)
        assert client.delete(f"/api/models/{NAME}/edits").status_code == 200
        after_delete = _tree_digest(root)

    assert after_put == before
    assert after_delete == before
    assert before  # the digest really walked something


def test_an_update_job_started_afterwards_leaves_the_edits_file_untouched(
    tmp_path: Path,
) -> None:
    _archived(tmp_path)
    app = make_app(
        tmp_path, FakeHubClient(files={GGUF: b"new" * 5, "model.bin": b"0" * 10}, sha=NEW_SHA)
    )

    with TestClient(app) as client:
        assert _put(client, EDITS).status_code == 200
        before = _edits_file(tmp_path).read_bytes()
        started = client.post(f"/api/models/{NAME}/update", json={})
        assert started.status_code == 202
        wait_until(
            lambda: client.get(f"/api/models/{NAME}").json()["revision"] == NEW_SHA,
            timeout=10,
        )
        after = _edits_file(tmp_path).read_bytes()

    assert after == before
    assert read_edits(tmp_path / "config", NAME) == UserEdits(**EDITS)
    assert _manifest_revision(tmp_path) == NEW_SHA


def test_the_edits_routes_are_documented_with_their_models_and_the_envelope(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path, FakeHubClient())
    spec = app.openapi()
    paths = spec["paths"]
    schemas = spec["components"]["schemas"]
    item = paths["/api/models/{dir_name}/edits"]

    assert item["put"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/EditsResponse"
    )
    assert item["put"]["responses"]["404"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ErrorEnvelope"
    )
    assert item["put"]["responses"]["422"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ErrorEnvelope"
    )
    assert item["delete"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/EditsResponse"
    )
    assert item["delete"]["responses"]["404"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ErrorEnvelope"
    )
    for name in ("EditsPutRequest", "EditsResponse", "UserEdits"):
        assert name in schemas
