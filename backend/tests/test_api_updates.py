"""The update-check routes (M5): queued, polled, never a job.

The check runs inside the job manager but never enters the job registry, so
there is no event stream and no dock entry: the UI polls
``GET /api/updates/check``. These tests cover the 202 and its progress, the
404s, the 409, the card's and Detail's ``update`` field, and the periodic
setting of the lifespan — all against a scripted Hub, offline.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hugging_raid.archive.updates import UpdateRecord, read_update, updates_path, write_update
from hugging_raid.hub.contract import HubUpstream
from hugging_raid.main import create_app
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import FakeHubClient, fake_disk_usage
from tests.test_api_models import error_body, make_app, wait_until
from tests.test_scanner import complete_model, make_manifest

NAME = "org--model"
SHA = "1" * 40
NEW_SHA = "2" * 40
FREE = 10**12


def _archived(tmp_path: Path, repo_id: str = "org/model") -> None:
    """One complete archive under the models root."""
    complete_model(tmp_path / "models", make_manifest(repo_id=repo_id))


def _newer_hub(repo_id: str = "org/model") -> FakeHubClient:
    """A Hub whose current revision is newer than the manifest's."""
    return FakeHubClient(upstreams={repo_id: HubUpstream(revision=NEW_SHA, downloads=7, likes=8)})


def _periodic_app(tmp_path: Path, client: FakeHubClient, hours: float) -> FastAPI:
    """An app whose periodic check setting is the point of the test.

    ``sleeper`` stays the real ``asyncio.sleep``, because the interval is
    hours long and the test never waits for it: it cancels at shutdown.
    """
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
        update_check_hours=hours,
    )
    return create_app(settings, hub_client=client, disk_usage=fake_disk_usage(FREE))


def test_post_queues_one_check_and_get_polls_it_to_the_end(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, _newer_hub())

    with TestClient(app) as client:
        before = client.get("/api/models").json()["models"][0]["update"]
        started = client.post("/api/updates/check", json={"dir_names": [NAME]})
        wait_until(lambda: client.get("/api/updates/check").json()["done"] == 1)
        finished = client.get("/api/updates/check")
        (card,) = client.get("/api/models").json()["models"]
        detail = client.get(f"/api/models/{NAME}").json()

    assert before is None  # never checked: no field, no failure
    assert started.status_code == 202
    assert started.json() == {"running": True, "done": 0, "total": 1, "failures": 0}
    assert finished.json() == {"running": False, "done": 1, "total": 1, "failures": 0}
    record = UpdateRecord(
        status="update_available",
        checked_at=card["update"]["checked_at"],
        requested_revision="main",
        upstream_revision=NEW_SHA,
        downloads=7,
        likes=8,
    )
    assert card["update"] == record.model_dump()
    assert detail["update"] == card["update"]
    assert read_update(tmp_path / "config", NAME) == record


def test_a_check_of_every_model_is_the_default_body(tmp_path: Path) -> None:
    _archived(tmp_path, "org/model")
    _archived(tmp_path, "org/other")
    app = make_app(tmp_path, _newer_hub())

    with TestClient(app) as client:
        response = client.post("/api/updates/check", json={})
        wait_until(lambda: client.get("/api/updates/check").json()["done"] == 2)

    assert response.status_code == 202
    assert response.json()["total"] == 2
    assert read_update(tmp_path / "config", NAME) is not None
    assert read_update(tmp_path / "config", "org--other") is not None


def test_unknown_incomplete_and_unsafe_names_are_the_envelope(tmp_path: Path) -> None:
    _archived(tmp_path)
    (tmp_path / "models" / "org--half").mkdir()
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        unknown = client.post("/api/updates/check", json={"dir_names": ["no-such-model"]})
        incomplete = client.post("/api/updates/check", json={"dir_names": ["org--half"]})
        unsafe = client.post("/api/updates/check", json={"dir_names": ["../evil"]})

    for response in (unknown, incomplete, unsafe):
        assert response.status_code == 404
        assert error_body(response)["code"] == "not_found"
    assert read_update(tmp_path / "config", NAME) is None


def test_a_second_concurrent_check_is_refused_with_409(tmp_path: Path) -> None:
    _archived(tmp_path)
    gate = threading.Event()
    hub = FakeHubClient(upstreams={"org/model": HubUpstream(revision=NEW_SHA)}, upstream_gate=gate)
    app = make_app(tmp_path, hub)

    with TestClient(app) as client:
        started = client.post("/api/updates/check", json={})
        refused = client.post("/api/updates/check", json={})
        gate.set()
        wait_until(lambda: client.get("/api/updates/check").json()["running"] is False)

    assert started.status_code == 202
    assert refused.status_code == 409
    assert error_body(refused)["code"] == "conflict"
    assert "already running" in error_body(refused)["message"]


def test_a_post_from_another_origin_is_refused_before_anything_runs(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, _newer_hub())

    with TestClient(app) as client:
        response = client.post(
            "/api/updates/check", json={}, headers={"Origin": "https://elsewhere.example"}
        )

    assert response.status_code == 403
    assert error_body(response)["code"] == "forbidden"
    assert read_update(tmp_path / "config", NAME) is None


@pytest.mark.needs_non_root
def test_the_listing_survives_an_unreadable_record_directory(tmp_path: Path) -> None:
    _archived(tmp_path)
    write_update(
        tmp_path / "config",
        NAME,
        UpdateRecord(
            status="current",
            checked_at="2026-12-05T00:00:00.000Z",
            requested_revision="main",
            upstream_revision=SHA,
        ),
    )
    directory = updates_path(tmp_path / "config", NAME).parent
    directory.chmod(0o000)
    app = make_app(tmp_path, FakeHubClient())
    try:
        with TestClient(app) as client:
            listing = client.get("/api/models")
            detail = client.get(f"/api/models/{NAME}")
    finally:
        directory.chmod(0o755)

    assert listing.status_code == 200
    assert detail.status_code == 200
    assert listing.json()["models"][0]["update"] is None
    assert detail.json()["update"] is None


def test_deleting_the_model_removes_its_update_record(tmp_path: Path) -> None:
    _archived(tmp_path)
    app = make_app(tmp_path, _newer_hub())

    with TestClient(app) as client:
        assert client.post("/api/updates/check", json={"dir_names": [NAME]}).status_code == 202
        wait_until(lambda: client.get("/api/updates/check").json()["done"] == 1)
        assert updates_path(tmp_path / "config", NAME).is_file()
        response = client.delete(f"/api/models/{NAME}")

    assert response.status_code == 200
    assert not updates_path(tmp_path / "config", NAME).exists()


def test_the_check_routes_are_documented_with_their_models_and_the_envelope(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path, FakeHubClient())
    spec = app.openapi()
    paths = spec["paths"]
    schemas = spec["components"]["schemas"]
    item = paths["/api/updates/check"]

    assert item["post"]["responses"]["202"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/CheckProgress"
    )
    assert item["post"]["responses"]["404"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ErrorEnvelope"
    )
    assert item["post"]["responses"]["409"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ErrorEnvelope"
    )
    assert item["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/CheckProgress"
    )
    for name in ("CheckRequest", "CheckProgress", "UpdateRecord"):
        assert name in schemas


def test_the_periodic_setting_checks_once_at_startup_when_above_zero(tmp_path: Path) -> None:
    _archived(tmp_path)
    hub = _newer_hub()
    app = _periodic_app(tmp_path, hub, hours=1.0)

    with TestClient(app) as client:
        wait_until(lambda: client.get("/api/updates/check").json()["done"] == 1)
        progress = client.get("/api/updates/check").json()

    assert (progress["running"], progress["total"], progress["failures"]) == (False, 1, 0)
    assert hub.upstream_log == [("org/model", "main")]  # the next tick is an hour away
    record = read_update(tmp_path / "config", NAME)
    assert record is not None and record.upstream_revision == NEW_SHA


def test_the_periodic_setting_never_checks_when_it_is_zero(tmp_path: Path) -> None:
    _archived(tmp_path)
    hub = _newer_hub()
    app = _periodic_app(tmp_path, hub, hours=0.0)

    with TestClient(app) as client:
        response = client.get("/api/updates/check")

    assert response.json() == {"running": False, "done": 0, "total": 0, "failures": 0}
    assert hub.upstream_log == []
    assert read_update(tmp_path / "config", NAME) is None
