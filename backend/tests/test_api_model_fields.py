"""The §4 fields of the Library cards and the Detail payload (M2).

Format, quantization and runtime are derived on every read (D7) and never
stored; the hub fields come from the manifest, captured at archive time. An
empty axis list means "unknown", so the UI has one placeholder for a model
without a signal and for one that is not archived yet.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from hugging_raid.archive.manifest import HubBlock
from hugging_raid.errors import ErrorEnvelope
from hugging_raid.jobs.worker import DiskUsage
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import FREE, make_app
from tests.test_scanner import complete_model, make_manifest

FILE_A = "model-q4_k_m.gguf"


def _rich_hub() -> HubBlock:
    """A hub block with everything §4 asks the UI to show."""
    return HubBlock(
        license="apache-2.0",
        pipeline_tag="text-generation",
        library_name="transformers",
        tags=["text-generation", "safetensors"],
        card={"safetensors": {"parameters": {"BF16": 10, "F32": 2}}},
    )


def _complete_model(root: Path, hub: HubBlock, repo_id: str = "org/model") -> Path:
    """A complete model with a GGUF file, a config.json and the given hub block."""
    model_dir = complete_model(
        root,
        make_manifest(files=[(FILE_A, 5)], upstream=[(FILE_A, 5)], repo_id=repo_id, hub=hub),
    )
    (model_dir / "config.json").write_text(json.dumps({"model_type": "qwen3"}), encoding="utf-8")
    return model_dir


def test_cards_carry_every_section_4_field(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    _complete_model(tmp_path / "models", _rich_hub())

    with TestClient(app) as client:
        response = client.get("/api/models")

    assert response.status_code == 200
    body = response.json()
    assert body["free_space"] == FREE
    (card,) = body["models"]
    assert card["format"] == ["gguf"]
    # §4 row 9: the parameter dtypes in the card are quantization signals too.
    assert card["quantization"] == ["Q4_K_M", "bf16", "fp32"]
    # §4 row 13: a GGUF repository also carries the llama.cpp runtime hint.
    assert card["runtime"] == ["llama.cpp", "transformers"]
    assert card["license"] == "apache-2.0"
    assert card["tags"] == ["text-generation", "safetensors"]
    assert card["parameter_count"] == 12
    assert card["state"] == "complete"


def test_a_card_without_any_signal_has_empty_axes_not_unknown(tmp_path: Path) -> None:
    # The classifier says "unknown"; the API says nothing, and the UI shows its
    # own placeholder. An archive made before 2026-11-25 has an empty card, so
    # there is no parameter count either.
    app = make_app(tmp_path, FakeHubClient())
    complete_model(
        tmp_path / "models",
        make_manifest(files=[("README.md", 5)], upstream=[("README.md", 5)]),
    )

    with TestClient(app) as client:
        (card,) = client.get("/api/models").json()["models"]

    assert card["format"] == []
    assert card["quantization"] == []
    assert card["runtime"] == []
    assert card["license"] is None
    assert card["tags"] == []
    assert card["parameter_count"] is None


def test_untrusted_repository_files_are_never_followed_or_overread(tmp_path: Path) -> None:
    # Rule 1 and rule 8: a symlinked config.json is not read through, and a
    # config.json larger than the classifier's 1 MiB cap is not read at all.
    app = make_app(tmp_path, FakeHubClient())
    model_dir = _complete_model(tmp_path / "models", _rich_hub())
    (model_dir / "config.json").unlink()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "real.json").write_text('{"model_type": "qwen3"}', encoding="utf-8")
    (model_dir / "config.json").symlink_to(elsewhere / "real.json")

    with TestClient(app) as client:
        symlinked = client.get("/api/models/org--model").json()

    assert "transformers" not in symlinked["runtime"], "no signal was read through the link"
    assert symlinked["format"] == ["gguf"]

    other = _complete_model(tmp_path / "models", _rich_hub(), repo_id="org/huge")
    (other / "config.json").write_text(
        json.dumps({"model_type": "qwen3", "padding": "x" * (1024 * 1024 + 1)}),
        encoding="utf-8",
    )
    with TestClient(app) as client:
        oversized = client.get("/api/models/org--huge").json()
    assert "transformers" not in oversized["runtime"], "the oversized file was not read"


def test_an_incomplete_model_reads_with_empty_derived_fields(tmp_path: Path) -> None:
    # Reading a model that is not complete must not fail (M2).
    app = make_app(tmp_path, FakeHubClient())
    model_dir = tmp_path / "models" / "org--model"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").write_bytes(b"0" * 5)

    with TestClient(app) as client:
        listing = client.get("/api/models").json()
        detail = client.get("/api/models/org--model").json()

    (card,) = listing["models"]
    assert card["state"] == "incomplete"
    assert card["format"] == []
    assert card["license"] is None
    assert detail["state"] == "incomplete"
    assert detail["format"] == []
    assert detail["parameter_count"] is None


def test_detail_carries_the_path_another_container_gets(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    _complete_model(tmp_path / "models", _rich_hub())

    with TestClient(app) as client:
        detail = client.get("/api/models/org--model").json()

    assert detail["path"] == str(tmp_path / "models" / "org--model")
    assert detail["license"] == "apache-2.0"
    assert detail["tags"] == ["text-generation", "safetensors"]
    assert detail["parameter_count"] == 12


def test_a_parameter_count_ignores_junk_in_the_card(tmp_path: Path) -> None:
    # Repository metadata is untrusted data: counts that are not ints never
    # reach the UI as a number.
    hub = _rich_hub()
    hub.card = {"safetensors": {"parameters": {"BF16": "many", "F32": True, "F16": 4}}}
    app = make_app(tmp_path, FakeHubClient())
    _complete_model(tmp_path / "models", hub)

    with TestClient(app) as client:
        detail = client.get("/api/models/org--model").json()

    assert detail["parameter_count"] == 4

    hub.card = {"safetensors": {"parameters": {"BF16": "many"}}}
    _complete_model(tmp_path / "models", hub, repo_id="org/another")
    with TestClient(app) as client:
        detail = client.get("/api/models/org--another").json()
    assert detail["parameter_count"] is None


def test_the_listing_says_how_much_space_is_left(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    _complete_model(tmp_path / "models", _rich_hub())

    with TestClient(app) as client:
        body = client.get("/api/models").json()

    assert body["free_space"] == FREE
    assert body["models"][0]["state"] == "complete"


def test_the_listing_is_the_envelope_when_free_space_cannot_be_read(tmp_path: Path) -> None:
    # The same probe the worker's space check uses; when it cannot answer, the
    # listing says so instead of guessing a number.
    app = make_app(tmp_path, FakeHubClient())
    _complete_model(tmp_path / "models", _rich_hub())

    def broken_probe(_: Path) -> DiskUsage:
        raise OSError("no such file system")

    with TestClient(app) as client:
        manager = app.state.jobs
        original = manager._disk_usage
        manager._disk_usage = broken_probe
        try:
            response = client.get("/api/models")
        finally:
            manager._disk_usage = original

    assert response.status_code == 503
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "service_unavailable"
    assert "free space" in envelope.error.message
    assert envelope.error.retryable is True
