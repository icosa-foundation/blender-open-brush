"""Shares the work of building a big sketch's strokes between several copies of Python.

Each stroke is built on its own, but Blender's Python only uses one CPU core. If the other copies can't start
or they stop working, the strokes they didn't finish are left for the caller to build.
"""

import os
import pickle
import queue
import subprocess
import sys
import threading
from pathlib import Path

MIN_POINTS = 8000        # Smaller sketches are done before the other copies would be ready
POINTS_PER_WORKER = 2000
POINTS_PER_BATCH = 500
MAX_WORKERS = 8
WORKER = Path(__file__).with_name("stroke_worker.py")


def find_python():
    """Blender's own Python program, or None if this copy of Blender doesn't have one."""
    folder = Path(sys.prefix) / "bin"
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    names = ("python.exe",) if os.name == 'nt' else (f"python{version}", "python3")
    return next((str(folder / name) for name in names if (folder / name).is_file()), None)


class ParallelStrokes:
    """Builds strokes in the background. Call close() when finished, or to give up early."""

    def __init__(self, package, jobs, workers, python):
        """jobs: (brush GUID, positional arguments, options) for the render engine's replay_stroke."""
        self._package = package
        self._source = str(Path(sys.modules[f"{package}.openbrush"].__file__).parent.parent)
        self._python = python
        self._jobs = jobs
        self._results = {}
        self._changed = threading.Condition()
        self._closed = False
        self._processes = []
        self._batches = queue.SimpleQueue()
        for batch in _batches(jobs):
            self._batches.put(batch)
        self._running = workers
        self._threads = [threading.Thread(target=self._run, daemon=True) for _ in range(workers)]
        for thread in self._threads:
            thread.start()

    def wait(self, index, timeout) -> bool:
        """Whether take(index) is ready. Waits up to timeout seconds for it."""
        with self._changed:
            return self._changed.wait_for(lambda: index in self._results or not self._running, timeout)

    def take(self, index):
        """(whether it was built, the mesh or None or a description of what went wrong)."""
        with self._changed:
            if index in self._results:
                return True, self._results.pop(index)
            return False, None

    def close(self):
        with self._changed:
            self._closed = True
            processes = list(self._processes)
        for process in processes:
            process.kill()
        for thread in self._threads:
            thread.join()

    def _run(self):
        try:
            self._feed_worker()
        except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ImportError) as e:
            if not self._closed:
                print(f"Open Brush: building strokes without a background process, because one stopped: {e!r}")
        finally:
            with self._changed:
                self._running -= 1
                self._changed.notify_all()

    def _feed_worker(self):
        with self._changed:
            if self._closed:
                return
            process = subprocess.Popen(
                [self._python, "-I", "-B", str(WORKER), self._source],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._processes.append(process)
        try:
            while not self._closed:
                try:
                    batch = self._batches.get_nowait()
                except queue.Empty:
                    break
                pickle.dump([self._jobs[i] for i in batch], process.stdin, protocol=5)
                process.stdin.flush()
                meshes = _Unpickler(process.stdout, self._package).load()
                with self._changed:
                    self._results.update(zip(batch, meshes, strict=True))
                    self._changed.notify_all()
        finally:
            process.kill()
            process.wait()
            process.stdout.close()
            try:
                process.stdin.close()
            except OSError:
                pass  # It stopped before reading everything


class _Unpickler(pickle.Unpickler):
    """The other copies import openbrush directly, but here it's inside the render engine add-on."""

    def __init__(self, file, package):
        super().__init__(file)
        self._package = package

    def find_class(self, module, name):
        if module.partition(".")[0] == "openbrush":
            module = f"{self._package}.{module}"
        return super().find_class(module, name)


def _point_count(job):
    return len(job[1][0])


def _batches(jobs):
    """Lists of neighbouring jobs with roughly the same number of points in each."""
    batch, points = [], 0
    for i, job in enumerate(jobs):
        batch.append(i)
        points += _point_count(job)
        if points >= POINTS_PER_BATCH:
            yield batch
            batch, points = [], 0
    if batch:
        yield batch


def start(package, jobs):
    """A ParallelStrokes for these jobs, or None if they're better built one at a time."""
    points = sum(map(_point_count, jobs))
    workers = min(MAX_WORKERS, (os.cpu_count() or 1) - 1, points // POINTS_PER_WORKER, len(jobs))
    if points < MIN_POINTS or workers < 2:
        return None
    python = find_python()
    return ParallelStrokes(package, jobs, workers, python) if python else None
