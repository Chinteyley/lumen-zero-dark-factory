"""Durable storage: an append-only log of accepted records, one canonical JSON line each.

Every record is written and fsync'd before the service answers the request it records
(spec §2: every response sent stays true after a kill). A reset or an import rewrites the
whole log atomically (temp file, fsync, rename, fsync of the directory). A torn last line,
left by a kill in the middle of a write, was never answered and is dropped at start-up.
"""
from __future__ import annotations

import json
import os


def canonical(value):
    """The one spelling of a JSON value used in the log, in exports and for comparing
    retried bodies (decision D7)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class Log:
    """The service's log file in `directory`."""

    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.directory = directory
        self.path = os.path.join(directory, "state.log")
        self._file = None

    def load(self):
        """The records in the log, oldest first. Drops a torn last line."""
        if not os.path.exists(self.path):
            return []
        with open(self.path, "rb") as handle:
            data = handle.read()
        records, good = [], 0
        for line in data.split(b"\n"):
            end = good + len(line) + 1
            if end > len(data):          # the last line has no newline: torn
                break
            try:
                records.append(json.loads(line))
            except ValueError:
                break
            good = end
        if good != len(data):
            with open(self.path, "r+b") as handle:
                handle.truncate(good)
                handle.flush()
                os.fsync(handle.fileno())
        return records

    def _handle(self):
        if self._file is None:
            self._file = open(self.path, "ab")  # pylint: disable=consider-using-with
        return self._file

    def append(self, line):
        """Write one record line durably."""
        handle = self._handle()
        handle.write(line.encode("ascii") + b"\n")
        handle.flush()
        os.fsync(handle.fileno())

    def rewrite(self, lines):
        """Replace the whole log with `lines`, atomically."""
        if self._file is not None:
            self._file.close()
            self._file = None
        temp = self.path + ".tmp"
        with open(temp, "wb") as handle:
            for line in lines:
                handle.write(line.encode("ascii") + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, self.path)
        folder = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
