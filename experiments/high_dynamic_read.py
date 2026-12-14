from collections import deque
from collections.abc import Iterable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os
from pathlib import Path
import threading
import time


class DynamicConcurrencyGate:
    """Allows adjusting active worker concurrency dynamically at runtime."""

    def __init__(self, initial: int = 2, min_workers: int = 1, max_workers: int = 8):
        self.min_workers = max(1, min_workers)
        self.max_workers = max(self.min_workers, max_workers)
        self.target = max(self.min_workers, min(self.max_workers, initial))
        self.active = 0
        self.cond = threading.Condition()

    def acquire(self) -> None:
        with self.cond:
            while self.active >= self.target:
                self.cond.wait()
            self.active += 1

    def release(self) -> None:
        with self.cond:
            self.active -= 1
            self.cond.notify_all()

    def scale_up(self, step: int = 1) -> None:
        with self.cond:
            self.target = min(self.max_workers, self.target + step)
            self.cond.notify_all()

    def scale_down(self, step: int = 1) -> None:
        with self.cond:
            self.target = max(self.min_workers, self.target - step)
            self.cond.notify_all()


def read_known_files_dynamically(
    paths: Iterable[str | Path],
    min_workers: int = 1,
    initial_workers: int = 2,
    max_workers: int = 8,
    sort_paths: bool = True,
):
    file_paths = [str(p) for p in paths]
    if sort_paths:
        file_paths.sort()

    gate = DynamicConcurrencyGate(
        initial=initial_workers,
        min_workers=min_workers,
        max_workers=max_workers,
    )
    latencies: deque[float] = deque(maxlen=64)
    baseline_latency: float | None = None

    def read_one(path: str) -> tuple[str, bytes, float]:
        gate.acquire()
        start = time.perf_counter()
        try:
            with open(path, "rb") as f:
                data = f.read()
            return path, data, time.perf_counter() - start
        finally:
            gate.release()

    it = iter(file_paths)
    in_flight = set()

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for _ in range(max_workers):
            try:
                in_flight.add(pool.submit(read_one, next(it)))
            except StopIteration:
                break

        while in_flight:
            done, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
            for fut in done:
                path, data, elapsed = fut.result()
                latencies.append(elapsed)

                if len(latencies) >= 16:
                    avg = sum(latencies) / len(latencies)
                    if baseline_latency is None or avg < baseline_latency:
                        baseline_latency = avg
                    if avg > baseline_latency * 1.5:
                        gate.scale_down(1)
                    elif avg < baseline_latency * 1.15:
                        gate.scale_up(1)

                yield path, data

                try:
                    in_flight.add(pool.submit(read_one, next(it)))
                except StopIteration:
                    pass
