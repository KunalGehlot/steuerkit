"""Run independent model calls in threads (each is a subprocess or an HTTP request)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, TypeVar

T = TypeVar("T")
R = TypeVar("R")


def parallel_map(fn: Callable[[T], R], items: list[T], workers: int,
                 on_done: Callable[[int, R | None, Exception | None], None] | None = None,
                 ) -> list[tuple[R | None, Exception | None]]:
    """(result, error) per item, in item order. on_done(index, result, error) runs in the calling thread
    as each item finishes, so logging from it needs no lock. One failure doesn't stop the others."""
    out: list[tuple[R | None, Exception | None]] = [(None, None)] * len(items)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
        for fut in as_completed(futures):
            i = futures[fut]
            try:
                out[i] = (fut.result(), None)
            except Exception as e:
                out[i] = (None, e)
            if on_done:
                on_done(i, *out[i])
    return out
