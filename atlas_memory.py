"""Process RSS telemetry and conservative frame admission, using only OS interfaces."""

import ctypes
import os
from pathlib import Path
import sys
import threading
import time


def _windows_memory():
    # MEMORYSTATUSEX (two DWORDs followed by eight-byte counters).
    state = (ctypes.c_ulonglong * 8)()
    state[0] = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        return None
    return state[2]


def _windows_process():
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32),
            ("faults", ctypes.c_uint32),
            ("peak", ctypes.c_size_t),
            ("rss", ctypes.c_size_t),
            ("other", ctypes.c_size_t * 6),
        ]

    data = Counters()
    data.cb = ctypes.sizeof(data)
    # The documented current-process pseudo-handle is (HANDLE)-1.
    if ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(data), data.cb
    ):
        return data.rss, data.peak
    return None, None


def _linux_available():
    available = next(
        int(line.split()[1]) * 1024
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith("MemAvailable:")
    )
    # A container may have a much smaller allowance than its host.
    for base, limit, used in (
        ("/sys/fs/cgroup", "memory.max", "memory.current"),
        ("/sys/fs/cgroup/memory", "memory.limit_in_bytes", "memory.usage_in_bytes"),
    ):
        try:
            left = int((Path(base) / limit).read_text()) - int((Path(base) / used).read_text())
            available = min(available, max(0, left))
        except (OSError, ValueError):
            continue
    return available


def _mac_available():
    lib = ctypes.CDLL(None)
    # HOST_VM_INFO starts with free, active, and inactive page counts.
    values = (ctypes.c_uint32 * 64)()
    count = ctypes.c_uint32(len(values))
    host = lib.mach_host_self()
    try:
        if lib.host_statistics(host, 2, values, ctypes.byref(count)) == 0 and count.value >= 3:
            return (values[0] + values[2]) * os.sysconf("SC_PAGE_SIZE")
    finally:
        task = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
        lib.mach_port_deallocate(task, host)
    return None


def available_bytes():
    try:
        if os.name == "nt":
            return _windows_memory()
        if sys.platform == "darwin":
            return _mac_available()
        if sys.platform.startswith("linux"):
            return _linux_available()
    except (AttributeError, OSError, StopIteration, ValueError):
        pass
    return None


def process_bytes():
    """Return current RSS and process-lifetime maximum RSS, both in bytes."""
    try:
        if os.name == "nt":
            return _windows_process()
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            lib = ctypes.CDLL(None)
            task = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
            # MACH_TASK_BASIC_INFO includes 64-bit virtual and resident sizes.
            values = (ctypes.c_uint64 * 16)()
            count = ctypes.c_uint32(ctypes.sizeof(values) // 4)
            ok = lib.task_info(task, 20, values, ctypes.byref(count)) == 0
            return values[1] if ok else None, peak
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE"), peak * 1024
    except (AttributeError, OSError, ImportError, IndexError, ValueError):
        return None, None


class MemoryBudget:
    """Throttle before allocating the next frame. Do not change render settings."""
    def __init__(self, workers):
        self.workers = workers
        self.minimum = None
        self.available = None
        self.last_poll = None
        self.minimum_limit = workers
        self.serial = 0
        self.polls = 0

    def limit(self, pixels, compare=False):
        now = time.monotonic()
        if self.last_poll is None or now - self.last_poll >= 0.2:
            self.available = available_bytes()
            self.last_poll = now
            self.polls += 1
            if self.available is not None:
                self.minimum = (self.available if self.minimum is None
                                else min(self.minimum, self.available))
        # Account for render layers, masks, encoding and optional comparison
        # arrays. Leave half of available memory to the OS and project caches.
        estimate = 16 * 1024**2 + pixels * (112 if compare else 48)
        byte_limit = (self.available or 0) // (2 * estimate)
        cap = max(1, min(self.workers, byte_limit, 12_000_000 // max(1, pixels)))
        self.minimum_limit = min(self.minimum_limit, cap)
        self.serial += int(cap == 1)
        return cap

    def report(self):
        return dict(requestedWorkers=self.workers, minimumLimit=self.minimum_limit,
                    minimumAvailableBytes=self.minimum, serialFrames=self.serial,
                    samples=self.polls, peakProcessBytes=process_bytes()[1])


class RssSampler:
    """Sample the current process during one phase, separate from its lifetime peak."""
    interval = 0.01

    def __init__(self):
        self.peak = None
        self.stop = threading.Event()

    def sample(self):
        current, _ = process_bytes()
        if current is not None:
            self.peak = max(self.peak or 0, current)

    def poll(self):
        while not self.stop.wait(self.interval):
            self.sample()

    def __enter__(self):
        self.sample()
        self.worker = threading.Thread(target=self.poll, daemon=True)
        self.worker.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.worker.join()
        self.sample()
