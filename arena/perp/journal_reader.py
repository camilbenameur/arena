"""A reader of the league journal that parses a line once per process.

`Journal` parses the whole file at every read, and one watcher tick reads it some twenty times. `CachedJournal`
keeps the records it parsed and, at the next read, parses only what was appended since (by this process or by
another one). It reads what `Journal` reads: same records, same errors on a truncated or unreadable line. It
reads the file again from the start when the file was replaced or shortened, or when the last line it parsed is
no longer at its place (the lines before it are chained to it by their hashes).

It lives here and not in `arena/journal.py`, which is part of the frozen code of the season (`arena/season.py`).

The records are shared by all the reads: callers must not modify them. The list returned is theirs.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO

from arena.journal import Journal, JournalCorruptError, _loads


class CachedJournal(Journal):
    def __init__(self, path: str | Path):
        super().__init__(path)
        self._read_lock = threading.Lock()
        self._file_id: tuple[int, int] | None = None
        self._reset()

    def _reset(self) -> None:
        self._records: list[dict[str, Any]] = []
        self._offset = 0  # end of the last line parsed
        self._last_line = b""

    def iter_events(self, *, strict: bool = True) -> Iterator[dict[str, Any]]:
        """The records of the file as it is at the first `next`; see `Journal.iter_events`."""
        with self._read_lock:
            error = self._refresh(strict)
            records = self._records[:]
        yield from records
        if error is not None:
            raise error

    def _refresh(self, strict: bool) -> JournalCorruptError | None:
        """Parses the appended lines. Returns the error `Journal` raises after the records before it."""
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                if (st.st_dev, st.st_ino) != self._file_id or not self._last_line_in_place(f):
                    self._reset()
                    self._file_id = (st.st_dev, st.st_ino)
                f.seek(self._offset)
                return self._parse(f, strict)
        except FileNotFoundError:
            self._reset()
            return None

    def _parse(self, f: BinaryIO, strict: bool) -> JournalCorruptError | None:
        for raw in f:
            lineno = len(self._records) + 1
            if not raw.endswith(b"\n"):  # being written: left for the next read
                return JournalCorruptError(f"{self.path} line {lineno}: truncated") if strict else None
            try:
                self._records.append(_loads(raw))
            except ValueError as exc:
                error = JournalCorruptError(f"{self.path} line {lineno}: unreadable JSON ({exc})")
                error.__cause__ = exc
                return error
            self._offset += len(raw)
            self._last_line = raw
        return None

    def _last_line_in_place(self, f: BinaryIO) -> bool:
        f.seek(self._offset - len(self._last_line))
        return f.read(len(self._last_line)) == self._last_line
