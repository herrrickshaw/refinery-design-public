"""Progress and time-to-completion reporting for long runs (stage name, done/total, percent, elapsed, ETA)."""
from __future__ import annotations

import sys
import time


def fmt_seconds(s: float) -> str:
    if s < 60:
        return f"{s:.1f}s"
    m, sec = divmod(int(round(s)), 60)
    return f"{m}m{sec:02d}s" if m < 60 else f"{m // 60}h{m % 60:02d}m"


class Progress:
    """Prints one line per update: ``[label] ####---- 3/8 38% elapsed 1.2s ETA 2.0s note``.

    ETA is linear extrapolation of the average time per finished item, so it is only as good as the items are alike.
    """

    def __init__(self, label: str, total: int, stream=None, width: int = 20, quiet: bool = False):
        if total < 1:
            raise ValueError("total must be >= 1")
        self.label, self.total, self.done = label, total, 0
        self.stream = stream if stream is not None else sys.stdout
        self.width, self.quiet = width, quiet
        self.t0 = time.perf_counter()

    def eta_s(self) -> float:
        if self.done == 0:
            return float("nan")
        return (time.perf_counter() - self.t0) / self.done * (self.total - self.done)

    def line(self, note: str = "") -> str:
        frac = self.done / self.total
        n = int(round(frac * self.width))
        eta = self.eta_s()
        eta_s = "?" if eta != eta else fmt_seconds(eta)
        return (f"[{self.label}] {'#' * n}{'-' * (self.width - n)} {self.done}/{self.total} {100 * frac:3.0f}% "
                f"elapsed {fmt_seconds(time.perf_counter() - self.t0)} ETA {eta_s}" + (f"  {note}" if note else ""))

    def update(self, n: int = 1, note: str = "") -> str:
        self.done = min(self.total, self.done + n)
        s = self.line(note)
        if not self.quiet:
            print(s, file=self.stream, flush=True)
        return s
