"""The download hours (D30, D31): the window, and the jobs that wait for it.

The window is pure arithmetic on an injected clock, so every case here sits
exactly on a boundary. The worker tests drive ``apply_schedule`` by hand: it
is what the clock loop calls, without the loop's real sleeping.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from hugging_raid.archive.download_hours import (
    DownloadHours,
    download_hours_path,
    local_zone,
    read_download_hours,
    write_download_hours,
)
from hugging_raid.archive.manifest import HubBlock, UpstreamFile, read_manifest
from hugging_raid.hub.contract import HubClient
from hugging_raid.jobs.state import (
    JobState,
    new_job_state,
    read_job_state,
    state_path,
    write_job_state,
)
from hugging_raid.jobs.worker import JobError, JobManager, JobNotFound
from hugging_raid.main import create_app
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import (
    FakeHubClient,
    InstantSleeper,
    fake_disk_usage,
)
from tests.test_worker import (
    FILE_A,
    FILE_B,
    FREE,
    TWO_FILES,
    make_settings,
    run_to_completion,
    until_mid_file,
)

UTC = UTC


def at(hour: int, minute: int = 0, day: int = 8, month: int = 6) -> datetime:
    """A moment in 2026, in UTC: no daylight-saving change near it."""
    return datetime(2026, month, day, hour, minute, tzinfo=UTC)


class Clock:
    """A clock the test sets by hand."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class TestTheWindow:
    def test_a_window_inside_one_day(self) -> None:
        hours = DownloadHours.of("07:00", "12:00")
        zone = UTC
        assert hours.enabled and not hours.crosses_midnight
        assert not hours.is_open(at(6, 59), zone)
        assert hours.is_open(at(7, 0), zone), "the from time is inside"
        assert hours.is_open(at(11, 59), zone)
        assert not hours.is_open(at(12, 0), zone), "the to time is outside"

    def test_a_window_across_midnight(self) -> None:
        hours = DownloadHours.of("22:00", "04:00")
        zone = UTC
        assert hours.crosses_midnight
        assert hours.is_open(at(23, 30), zone)
        assert hours.is_open(at(0, 0), zone)
        assert hours.is_open(at(3, 59), zone)
        assert not hours.is_open(at(4, 0), zone)
        assert not hours.is_open(at(21, 59), zone)
        assert hours.is_open(at(22, 0), zone)

    def test_two_equal_times_mean_no_schedule(self) -> None:
        hours = DownloadHours.of("09:00", "09:00")
        assert not hours.enabled
        for hour in range(24):
            assert hours.is_open(at(hour), UTC)
        assert hours.next_change(at(12), UTC) is None

    def test_anything_but_two_times_of_day_is_refused(self) -> None:
        for start, end in (("7:00", "12:00"), ("24:00", "04:00"), ("22:00", "4:60"), ("", "")):
            with pytest.raises(ValueError):
                DownloadHours.of(start, end)

    def test_the_next_edge_of_a_window_inside_one_day(self) -> None:
        hours = DownloadHours.of("07:00", "12:00")
        assert hours.next_change(at(6, 0), UTC) == at(7, 0)
        assert hours.next_change(at(7, 0), UTC) == at(12, 0)
        assert hours.next_change(at(13, 0), UTC) == at(7, 0, day=9)

    def test_the_next_edge_of_a_window_across_midnight(self) -> None:
        hours = DownloadHours.of("22:00", "04:00")
        assert hours.next_change(at(13, 0), UTC) == at(22, 0)
        assert hours.next_change(at(23, 0), UTC) == at(4, 0, day=9)
        assert hours.next_change(at(2, 0), UTC) == at(4, 0)

    def test_the_window_is_read_in_the_zone_and_survives_the_clock_change(
        self,
    ) -> None:
        amsterdam = ZoneInfo("Europe/Amsterdam")
        hours = DownloadHours.of("02:30", "03:30")
        # 29 March 2026: the hour from 02:00 to 03:00 does not exist there.
        spring = datetime(2026, 3, 29, 1, 30, tzinfo=amsterdam)
        assert not hours.is_open(spring, amsterdam)
        # The window opens at an instant that does not exist that night: 02:30
        # local is 03:30 by the clock, which is its end, so it never opens.
        edge = hours.next_change(spring, amsterdam)
        assert edge is not None and edge.utcoffset() == timedelta(hours=1)
        # Read as an instant, that edge is 03:30 on the clock that night.
        assert edge.astimezone(UTC).astimezone(amsterdam).time().isoformat() == "03:30:00"
        # 25 October 2026: the hour from 02:00 to 03:00 happens twice.
        assert hours.is_open(datetime(2026, 10, 25, 2, 30, tzinfo=amsterdam), amsterdam)
        assert not hours.is_open(datetime(2026, 10, 25, 1, 0, tzinfo=amsterdam), amsterdam)


class TestTheSavedHours:
    def test_a_round_trip(self, tmp_path: Path) -> None:
        write_download_hours(tmp_path, DownloadHours.of("22:00", "04:00"))
        assert download_hours_path(tmp_path).read_text(encoding="utf-8") == (
            '{\n  "start": "22:00",\n  "end": "04:00"\n}\n'
        )
        assert read_download_hours(tmp_path) == DownloadHours(22 * 60, 4 * 60)

    def test_no_file_no_schedule(self, tmp_path: Path) -> None:
        assert read_download_hours(tmp_path) is None

    def test_a_file_this_app_cannot_trust_is_no_schedule(self, tmp_path: Path) -> None:
        path = download_hours_path(tmp_path)
        for text in ("{", "[]", '{"start": "25:00", "end": "04:00"}', '{"start": "22:00"}'):
            path.write_text(text, encoding="utf-8")
            assert read_download_hours(tmp_path) is None

    def test_the_zone_is_tz(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TZ", "Europe/Rome")
        zone, name, known = local_zone()
        assert name == "Europe/Rome" and known
        assert datetime(2026, 6, 1, 12, tzinfo=zone).utcoffset() == timedelta(hours=2)

    def test_a_tz_that_names_no_zone_is_said_so(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TZ", "Mars/Olympus_Mons")
        _, name, known = local_zone()
        assert name == "Mars/Olympus_Mons" and not known

    def test_without_tz_the_system_zone_is_named(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("TZ", raising=False)
        zone, _name, known = local_zone()
        assert known and zone is not None
        assert datetime(2026, 6, 1, 12).astimezone(zone).tzinfo is zone


def make_manager(
    tmp_path: Path,
    client: HubClient,
    clock: Clock,
    hours: DownloadHours | None = None,
    *,
    free: int = FREE,
) -> JobManager:
    settings = make_settings(tmp_path)
    if hours is not None:
        write_download_hours(settings.config_dir, hours)
    return JobManager(
        settings,
        lambda: client,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(free),
        clock=clock,
    )


def wait_until(predicate: Callable[[], Any], timeout: float = 5.0) -> None:
    """Poll until *predicate* is truthy; the failure names the timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not reached in time")


def state_of(manager: JobManager, repo_id: str = "org/model") -> JobState | None:
    return read_job_state(state_path(manager.settings.config_dir, repo_id))


NIGHT = DownloadHours.of("22:00", "04:00")


class TestAJobOutsideTheWindow:
    def test_start_outside_the_window_schedules_and_downloads_nothing(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            state = await manager.start("org/model")
            assert state.status == "scheduled" and not state.override_schedule
            assert "org/model" not in manager._tasks
            assert await manager.apply_schedule() == 0

        asyncio.run(run())

        assert client.download_log == []
        assert read_manifest(tmp_path / "models" / "org--model") is None
        view = manager.job_view("org/model")
        assert view is not None and view.status == "scheduled" and not view.running
        assert view.override_schedule is False
        assert not client.download_log

    def test_start_inside_the_window_runs_as_before(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(23, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            state = await manager.start("org/model")
            assert state.status == "in_progress"
            await run_to_completion(manager)

        asyncio.run(run())
        assert read_manifest(tmp_path / "models" / "org--model") is not None

    def test_a_scheduled_job_begins_by_itself_when_the_window_opens(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            clock.now = at(22, 0)
            assert await manager.apply_schedule() == 1
            assert manager.job_view("org/model") is not None
            await run_to_completion(manager)
            assert state_of(manager) is None

        asyncio.run(run())
        manifest = read_manifest(tmp_path / "models" / "org--model")
        assert manifest is not None and client.download_log == [FILE_A, FILE_B]

    def test_update_outside_the_window_is_scheduled_and_the_archive_stays(
        self, tmp_path: Path
    ) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(23, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            await run_to_completion(manager)
            clock.now = at(14, 0)
            state = await manager.start_update("org--model")
            assert state.status == "scheduled" and state.is_update
            assert await manager.apply_schedule() == 0

        asyncio.run(run())
        manifest = read_manifest(tmp_path / "models" / "org--model")
        assert manifest is not None, "the old manifest is the truth while the job waits"


class TestTheWindowEnding:
    def test_a_job_running_at_the_end_of_the_window_is_suspended(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(
            files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
        )
        clock = Clock(at(23, 59))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            await until_mid_file(manager, FILE_B)
            clock.now = at(4, 0)
            assert await manager.apply_schedule() == 0
            gate.set()
            await run_to_completion(manager)

        asyncio.run(run())

        state = state_of(manager)
        assert state is not None and state.status == "suspended"
        assert not state.override_schedule
        assert read_manifest(tmp_path / "models" / "org--model") is None
        assert (tmp_path / "models" / "org--model" / FILE_A).exists()

    def test_a_suspended_job_begins_again_at_the_next_window_and_keeps_its_files(
        self, tmp_path: Path
    ) -> None:
        gate = threading.Event()
        client = FakeHubClient(
            files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
        )
        clock = Clock(at(23, 59))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            await until_mid_file(manager, FILE_B)
            clock.now = at(4, 0)
            await manager.apply_schedule()
            gate.set()
            await run_to_completion(manager)
            assert await manager.apply_schedule() == 0, "the window is closed"
            clock.now = at(22, 0)
            assert await manager.apply_schedule() == 1
            await run_to_completion(manager)

        asyncio.run(run())
        manifest = read_manifest(tmp_path / "models" / "org--model")
        assert manifest is not None
        assert client.download_log == [FILE_A, FILE_B, FILE_B], "file A is not fetched again"

    def test_a_paused_job_does_not_begin_when_the_window_opens(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            assert await manager.cancel("org/model") == "paused"
            clock.now = at(23, 0)
            assert await manager.apply_schedule() == 0

        asyncio.run(run())
        state = state_of(manager)
        assert state is not None and state.status == "paused"
        assert client.download_log == []


class TestStartNow:
    def test_start_now_runs_outside_the_window_to_the_end(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            await manager.start("org/model")
            state = await manager.start_now("org/model")
            assert state.status == "in_progress" and state.override_schedule
            view = manager.job_view("org/model")
            assert view is not None and view.override_schedule
            await run_to_completion(manager)

        asyncio.run(run())
        assert read_manifest(tmp_path / "models" / "org--model") is not None

    def test_the_window_ending_does_not_stop_a_job_started_now(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(
            files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
        )
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def scenario() -> None:
            await manager.start("org/model")
            await manager.start_now("org/model")
            await until_mid_file(manager, FILE_B)
            # The hours are closed, and a tick sees that; the job is left alone.
            assert await manager.apply_schedule() == 0
            assert manager.is_running("org/model")
            gate.set()
            await run_to_completion(manager)

        asyncio.run(scenario())
        assert read_manifest(tmp_path / "models" / "org--model") is not None

    def test_only_a_scheduled_job_can_be_started_now(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)

        async def run() -> None:
            with pytest.raises(JobNotFound):
                await manager.start_now("org/model")
            await manager.start("org/model")
            await manager.cancel("org/model")
            with pytest.raises(JobError, match="paused"):
                await manager.start_now("org/model")

        asyncio.run(run())


class TestRestart:
    def _crashed_state(self, manager: JobManager, first_file_done: bool) -> None:
        state = new_job_state(
            repo_id="org/model",
            requested_revision="main",
            revision="3" * 40,
            upstream=[UpstreamFile(path=FILE_A, size=40), UpstreamFile(path=FILE_B, size=40)],
            hub=HubBlock(),
        )
        if first_file_done:
            state.selected_files[0].status = "done"
        state.override_schedule = True  # a job "Start now" was running
        write_job_state(manager.settings.config_dir, state)
        (manager.settings.models_root / "org--model").mkdir(parents=True, exist_ok=True)

    def test_outside_the_window_a_crashed_job_waits_and_loses_its_start_now(
        self, tmp_path: Path
    ) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)
        self._crashed_state(manager, first_file_done=False)

        assert asyncio.run(manager.resume_all()) == 0
        state = state_of(manager)
        assert state is not None and state.status == "scheduled" and not state.override_schedule
        assert client.download_log == []

    def test_outside_the_window_a_crashed_job_with_files_on_disk_is_suspended(
        self, tmp_path: Path
    ) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)
        self._crashed_state(manager, first_file_done=True)

        assert asyncio.run(manager.resume_all()) == 0
        state = state_of(manager)
        assert state is not None and state.status == "suspended"
        assert client.download_log == []

    def test_inside_the_window_a_crashed_job_resumes_as_before(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(23, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)
        self._crashed_state(manager, first_file_done=True)

        async def run() -> None:
            assert await manager.resume_all() == 1
            await run_to_completion(manager)

        asyncio.run(run())
        assert read_manifest(tmp_path / "models" / "org--model") is not None
        # File A is marked done but is not on disk, so it is fetched again.
        assert client.download_log == [FILE_A, FILE_B]


def make_app(tmp_path: Path, client: HubClient, clock: Clock) -> Any:
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )
    return create_app(
        settings,
        hub_client=client,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
        clock=clock,
    )


class TestTheRoutes:
    @pytest.fixture(autouse=True)
    def _the_container_is_on_utc(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TZ", "UTC")

    def test_without_a_schedule_every_hour_is_open(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            body = c.get("/api/download-hours").json()

        assert body["start"] == "00:00" and body["end"] == "00:00"
        assert body["enabled"] is False and body["open"] is True
        assert body["next_change"] is None
        assert body["zone"]["utc_offset_minutes"] == 0
        assert datetime.fromisoformat(body["zone"]["now"]) == at(14, 0)

    def test_apply_saves_the_hours_and_says_whether_the_window_is_open(
        self, tmp_path: Path
    ) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            response = c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            assert response.status_code == 200
            body = response.json()

        assert body["enabled"] is True and body["open"] is False
        assert body["next_change"] == "2026-06-08T22:00:00+00:00"
        assert read_download_hours(tmp_path / "config") == DownloadHours(22 * 60, 4 * 60)
        assert c.get("/api/download-hours").json()["start"] == "22:00"

    def test_two_equal_times_are_saved_as_no_schedule(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            body = c.put("/api/download-hours", json={"start": "09:00", "end": "09:00"}).json()

        assert body["enabled"] is False and body["open"] is True
        assert body["start"] == "00:00" and body["end"] == "00:00"
        assert read_download_hours(tmp_path / "config") == DownloadHours(0, 0)

    def test_anything_else_is_a_422_that_does_not_echo_the_body(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            response = c.put("/api/download-hours", json={"start": " whenever ", "end": "04:00"})

        assert response.status_code == 422
        assert "whenever" not in response.text
        assert read_download_hours(tmp_path / "config") is None

    def test_start_answers_scheduled_outside_the_window_and_the_row_says_so(
        self, tmp_path: Path
    ) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            started = c.post("/api/models", json={"repo_id": "org/model"})
            assert started.status_code == 202
            assert started.json()["status"] == "scheduled"

            card = c.get("/api/models").json()["models"][0]
            assert card["state"] == "incomplete" and card["job_status"] == "scheduled"
            detail = c.get("/api/models/org--model").json()
            assert detail["job_status"] == "scheduled"
            assert detail["job"]["status"] == "scheduled" and detail["job"]["running"] is False
            assert c.get("/api/jobs/org/model").json()["status"] == "scheduled"

    def test_start_now_runs_the_job(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            c.post("/api/models", json={"repo_id": "org/model"})
            response = c.post("/api/models/org--model/start-now")

            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "in_progress" and body["repo_id"] == "org/model"
            wait_until(lambda: c.get("/api/models/org--model").json()["state"] == "complete")

    def test_start_now_is_refused_for_what_is_not_scheduled(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            assert c.post("/api/models/org--model/start-now").status_code == 404
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            c.post("/api/models", json={"repo_id": "org/model"})
            paused = c.post("/api/jobs/org/model/cancel")
            assert paused.status_code == 200, paused.text
            response = c.post("/api/models/org--model/start-now")

        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "conflict"

    def test_pause_of_a_scheduled_job_makes_it_paused(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            c.post("/api/models", json={"repo_id": "org/model"})
            assert c.post("/api/jobs/org/model/cancel").json()["status"] == "paused"
            assert c.get("/api/models").json()["models"][0]["job_status"] is None

    def test_a_file_that_cannot_be_read_is_no_schedule(self, tmp_path: Path) -> None:
        (tmp_path / "config").mkdir()
        download_hours_path(tmp_path).write_text("{", encoding="utf-8")
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            body = c.get("/api/download-hours").json()

        assert body["enabled"] is False and body["open"] is True


class TestTheConsole:
    def test_a_scheduled_job_is_said_and_so_is_its_start(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock, NIGHT)
        caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

        async def run() -> None:
            await manager.start("org/model")
            clock.now = at(22, 0)
            await manager.apply_schedule()
            await run_to_completion(manager)

        asyncio.run(run())
        lines = [record.getMessage() for record in caplog.records]
        assert lines[0] == (
            "archive job scheduled: repository=org/model, revision=000000000000, files=2, "
            "bytes=80; the download hours are closed"
        )
        assert lines[1] == (
            "resumed job: repository=org/model, revision=000000000000, files done=0, files "
            "total=2; the download hours are open"
        )
        assert all(record.levelno == logging.INFO for record in caplog.records[:2])

    def test_a_suspended_job_is_a_warning(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        gate = threading.Event()
        client = FakeHubClient(
            files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
        )
        clock = Clock(at(23, 59))
        manager = make_manager(tmp_path, client, clock, NIGHT)
        caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

        async def run() -> None:
            await manager.start("org/model")
            await until_mid_file(manager, FILE_B)
            clock.now = at(4, 0)
            await manager.apply_schedule()
            gate.set()
            await run_to_completion(manager)

        asyncio.run(run())
        assert caplog.records[-1].getMessage() == (
            "archive job suspended: the download hours ended, repository=org/model, "
            "revision=000000000000, files done=1, files total=2"
        )
        assert caplog.records[-1].levelno == logging.WARNING


def _done_payload(lines: list[str]) -> dict[str, Any]:
    """The data of the one `event: done` frame in an event stream."""
    for index, line in enumerate(lines):
        if line == "event: done":
            import json

            return dict(json.loads(lines[index + 1].removeprefix("data: ")))
    raise AssertionError(f"the stream has no done frame: {lines}")


class TestTheEventStream:
    def test_a_scheduled_job_ends_its_stream_at_once(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES), Clock(at(14, 0)))
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            c.post("/api/models", json={"repo_id": "org/model"})
            with c.stream("GET", "/api/jobs/org/model/events") as response:
                lines = list(response.iter_lines())

        assert [line for line in lines if line.startswith("event: ")] == [
            "event: job",
            "event: done",
        ]
        assert _done_payload(lines)["outcome"] == "scheduled"

    def test_the_end_of_the_hours_ends_the_stream_as_suspended(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(
            files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
        )
        clock = Clock(at(23, 59))
        app = make_app(tmp_path, client, clock)
        with TestClient(app) as c:
            c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
            c.post("/api/models", json={"repo_id": "org/model"})
            wait_until(lambda: c.get("/api/jobs/org/model").json().get("current_file_bytes", 0) > 0)
            lines: list[str] = []
            with c.stream("GET", "/api/jobs/org/model/events") as response:
                reader = threading.Thread(target=lambda: lines.extend(response.iter_lines()))
                reader.start()
                # The day ends, and the next tick of the clock loop sees it. (A
                # saved schedule is applied at once, which is the same call.)
                clock.now = at(4, 0)
                c.put("/api/download-hours", json={"start": "22:00", "end": "04:00"})
                gate.set()
                reader.join(timeout=10)

        assert not reader.is_alive(), "the stream must end when the job is suspended"
        assert _done_payload(lines)["outcome"] == "suspended"


class TestACompletingJob:
    def test_the_job_is_gone_as_soon_as_the_model_reads_complete(self, tmp_path: Path) -> None:
        # Between the manifest and the end of its task, a job only refreshes
        # the library's copy (D29). Slow on a CI runner, that gap made a
        # complete model still answer with a running job.
        import hugging_raid.jobs.worker as worker_module

        gate = threading.Event()
        entered = threading.Event()
        worker_any = cast(Any, worker_module)
        real_refresh = worker_any.refresh_detail_cache

        def slow_refresh(*args: Any, **kwargs: Any) -> None:
            entered.set()
            gate.wait(timeout=10)
            real_refresh(*args, **kwargs)

        client = FakeHubClient(files=TWO_FILES)
        clock = Clock(at(14, 0))
        manager = make_manager(tmp_path, client, clock)
        original = worker_any.refresh_detail_cache
        worker_any.refresh_detail_cache = slow_refresh
        try:

            async def run() -> None:
                await manager.start("org/model")
                await asyncio.to_thread(entered.wait, 10)
                assert read_manifest(tmp_path / "models" / "org--model") is not None
                assert state_of(manager) is None, "the job state went with the manifest"
                assert manager.job_view("org/model") is None
                gate.set()
                await run_to_completion(manager)

            asyncio.run(run())
        finally:
            worker_any.refresh_detail_cache = original
        assert manager.job_view("org/model") is None
