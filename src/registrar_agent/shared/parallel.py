"""Run independent work concurrently while keeping request-scoped context.

Model calls spend almost all their time waiting on the model server, so
threads are enough. Each task runs in a copy of the caller's contextvars, so
the per-request model route (ModelRouter) follows the work into the thread.
"""

import contextvars
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")

# Upper bound on concurrent tasks per call. Ollama serves OLLAMA_NUM_PARALLEL
# requests at once; extra requests just queue, so a small pool is enough.
MAX_WORKERS = max(1, int(os.getenv("MAX_PARALLEL_TASKS", "4")))


def run_parallel(func: Callable[[T], R], items: Sequence[T]) -> list[R]:
    """Apply func to every item concurrently; results keep the input order.

    One item runs inline. An exception from any task is raised after all
    tasks finish, so no work is left running in the background.
    """
    if len(items) <= 1 or MAX_WORKERS == 1:
        return [func(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(items))) as pool:
        futures = [pool.submit(contextvars.copy_context().run, func, item) for item in items]
        return [future.result() for future in futures]
