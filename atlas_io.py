"""Best effort process I/O accounting, with no sampling of unrelated processes."""

from pathlib import Path
import sys, os, ctypes


def counters():
    try:
        if os.name == "nt":
            fields = (ctypes.c_ulonglong * 6)()
            if ctypes.windll.kernel32.GetProcessIoCounters(
                ctypes.c_void_p(-1), ctypes.byref(fields)
            ):
                return dict(
                    zip(
                        ("reads", "writes", "readBytes", "writtenBytes"),
                        [fields[n] for n in (0, 1, 3, 4)],
                    )
                )
        if sys.platform.startswith("linux"):
            raw = dict(
                line.split(": ")
                for line in Path("/proc/self/io").read_text().splitlines()
            )
            return {
                k: int(raw[v])
                for k, v in dict(
                    reads="syscr",
                    writes="syscw",
                    readBytes="rchar",
                    writtenBytes="wchar",
                ).items()
            }
        if sys.platform == "darwin":
            # RUSAGE_INFO_V2, counters are physical disk bytes.
            data = (ctypes.c_uint64 * 64)()
            if (
                ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 2, ctypes.byref(data))
                == 0
            ):
                return dict(diskReadBytes=data[18], diskWrittenBytes=data[19])
    except (ValueError, KeyError, OSError, AttributeError):
        pass
    return None


def delta(before):
    now = counters()
    if before and now:
        return {
            key: max(0, value - before[key])
            for key, value in now.items()
            if key in before
        }
    return None
