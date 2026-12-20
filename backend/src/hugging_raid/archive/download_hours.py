"""The download hours: the one window a day in which jobs download (D30).

The hours are two times of day in the container's own time zone (``TZ``),
saved in ``/config/download-hours.json`` and written like the manifest: a
temporary file in the same directory, then a rename. A from earlier than the
to is a window inside one day; a from later than the to crosses midnight;
two equal times mean no schedule, so every hour is allowed. There is no
separate "enabled" flag to disagree with the times.

The file is read each time the clock is consulted, so a change takes effect
without a restart. A file that cannot be read is no schedule, and the GET
route says so in the log once per call.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from pathlib import Path
from time import tzname
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator

DOWNLOAD_HOURS_NAME: Final = "download-hours.json"
_TIME_PATTERN: Final = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")

MINUTES_PER_DAY: Final = 24 * 60


class StoredDownloadHours(BaseModel):
    """The file under ``/config``: two ``HH:MM`` times of day, both required."""

    model_config = ConfigDict(extra="forbid")

    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _is_a_time_of_day(cls, value: str) -> str:
        if not _TIME_PATTERN.fullmatch(value):
            raise ValueError(f"{value!r} is not a time of day written HH:MM")
        return value


def _minutes(text: str) -> int:
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def _text(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass(frozen=True)
class DownloadHours:
    """One window a day, as minutes since local midnight."""

    start: int = 0
    end: int = 0

    @property
    def enabled(self) -> bool:
        """False when the two times are equal: every hour is allowed."""
        return self.start != self.end

    @property
    def start_text(self) -> str:
        return _text(self.start)

    @property
    def end_text(self) -> str:
        return _text(self.end)

    @classmethod
    def of(cls, start: str, end: str) -> DownloadHours:
        """Build from two ``HH:MM`` times; anything else is a ``ValueError``.

        Two equal times are no schedule, and are kept as midnight to midnight
        so the file never says "disabled" in two different ways.
        """
        stored = StoredDownloadHours(start=start, end=end)
        first, last = _minutes(stored.start), _minutes(stored.end)
        return cls(start=0, end=0) if first == last else cls(start=first, end=last)

    @property
    def crosses_midnight(self) -> bool:
        return self.start > self.end

    def is_open(self, now: datetime, zone: tzinfo) -> bool:
        """Is *now* inside the window?"""
        if not self.enabled:
            return True
        local = now.astimezone(zone)
        minute = local.hour * 60 + local.minute
        if not self.crosses_midnight:
            return self.start <= minute < self.end
        return minute >= self.start or minute < self.end

    def next_change(self, now: datetime, zone: tzinfo) -> datetime | None:
        """When whether the window is open next flips; None when it never does.

        The answer is a boundary of today or of tomorrow in local time, as an
        aware datetime. A boundary that does not exist on a daylight-saving
        night is the instant the zone maps it to.
        """
        if not self.enabled:
            return None
        local = now.astimezone(zone)
        boundaries = []
        for days in (0, 1):
            day = local.date() + timedelta(days=days)
            for minutes in (self.start, self.end):
                at = time(minutes // 60, minutes % 60)
                boundaries.append(datetime.combine(day, at, tzinfo=zone))
        return min((edge for edge in boundaries if edge > local), default=None)


def download_hours_path(config_dir: Path) -> Path:
    """Where the download hours live under *config_dir*."""
    return config_dir / DOWNLOAD_HOURS_NAME


def read_download_hours(config_dir: Path) -> DownloadHours | None:
    """The saved hours, or None when there is none this app can trust.

    A missing file, anything that is not JSON and anything that is not two
    times of day are all "no schedule", like a manifest that cannot be read.
    """
    try:
        raw = download_hours_path(config_dir).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    try:
        stored = StoredDownloadHours.model_validate(data)
    except Exception:
        return None
    return DownloadHours(start=_minutes(stored.start), end=_minutes(stored.end))


def write_download_hours(config_dir: Path, hours: DownloadHours) -> Path:
    """Persist *hours* atomically; return the file's path."""
    config_dir.mkdir(parents=True, exist_ok=True)
    destination = download_hours_path(config_dir)
    temporary = config_dir / (destination.name + f".tmp-{os.getpid()}")
    payload = json.dumps({"start": hours.start_text, "end": hours.end_text}, indent=2)
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(payload)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, destination)
    return destination


def local_zone() -> tuple[tzinfo, str, bool]:
    """The zone the hours are read in: the zone, its name, and whether ``TZ`` names a zone.

    ``TZ`` is the container's own variable, read by everything else in it. A
    ``TZ`` that names no zone the image knows is reported as not known, and
    the clock falls back to the system's own, so the modal can say so instead
    of silently showing the wrong hour.
    """
    name = os.environ.get("TZ", "").strip().lstrip(":")
    if name:
        try:
            return ZoneInfo(name), name, True
        except (ZoneInfoNotFoundError, ValueError, KeyError, OSError):
            pass
    # No ``TZ``: the system's zone, which in the image is UTC. Its name comes
    # from the C library (``UTC``, ``CET``), not from a file that may not exist.
    system = datetime.now().astimezone().tzinfo or UTC
    return system, name or tzname[0] or "UTC", not name
