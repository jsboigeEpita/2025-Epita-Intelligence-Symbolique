"""#4455 — the cycle's journal is written one event at a time.

The judge families run side by side and both write ``status.jsonl``. Seen on
01/01: the ``consensus`` line of one family without its end of line, the next
event of the other family glued to it. A reader of the journal passes over a
line it cannot read, so a family that was judged would be forgotten by a later
invocation of the same cycle.
"""

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from scripts.panel import run_cycle


class _Handle:
    """A file that takes its time, and says who was inside with it."""

    def __init__(self, real: Any, seen: Dict[str, int]) -> None:
        self.real, self.seen = real, seen

    def __enter__(self) -> "_Handle":
        self.seen["inside"] += 1
        self.seen["most"] = max(self.seen["most"], self.seen["inside"])
        time.sleep(0.01)
        return self

    def __exit__(self, *_: Any) -> None:
        self.real.close()
        self.seen["inside"] -= 1

    def write(self, text: str) -> None:
        self.real.write(text)


class _SlowPath:
    """The journal's path, whose file opens as a :class:`_Handle`."""

    def __init__(self, path: Path) -> None:
        self.path, self.parent = path, path.parent
        self.seen = {"inside": 0, "most": 0}

    def open(self, *args: Any, **kwargs: Any) -> _Handle:
        return _Handle(self.path.open(*args, **kwargs), self.seen)


def _two_families(status: run_cycle.Status, events: int) -> None:
    """Two families writing at the same moment, as the cycle runs them."""
    start = threading.Barrier(2)

    def family(name: str) -> None:
        start.wait()
        for n in range(events):
            status.event("consensus", judge=name, size=n, rc=0)

    threads = [threading.Thread(target=family, args=(name,)) for name in ("g", "s")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_two_families_never_write_the_journal_at_once(tmp_path: Path) -> None:
    slow = _SlowPath(tmp_path / "cycle" / "status.jsonl")
    status = run_cycle.Status(slow)  # type: ignore[arg-type]

    _two_families(status, events=10)

    assert slow.seen["most"] == 1, (
        f"{slow.seen['most']} events were being written at the same moment: "
        "a line can land inside another"
    )


def test_every_event_is_a_line_of_its_own_in_the_order_kept(tmp_path: Path) -> None:
    path = tmp_path / "status.jsonl"
    status = run_cycle.Status(path)

    _two_families(status, events=50)

    lines = path.read_text(encoding="utf-8").splitlines()
    read: List[Dict[str, Any]] = [json.loads(line) for line in lines]
    assert len(read) == 100
    assert read == status.events, "the file and the memory disagree on the order"
