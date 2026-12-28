"""Lecture en direct de la sortie d'un outil."""
import sys
import threading

from supcleaner.core.stream import run_stream


def test_run_stream_reads_and_returns_code():
    out = []
    code = run_stream([sys.executable, "-c", "import sys; print('a'); sys.stdout.flush(); sys.exit(3)"], out.append)
    assert code == 3 and "a" in "".join(out)


def test_run_stream_can_be_cancelled():
    cancel = threading.Event()
    out = []

    def on_text(t):
        out.append(t)
        cancel.set()
    code = run_stream([sys.executable, "-u", "-c", "import time\nprint('go')\ntime.sleep(30)"], on_text, cancel)
    assert code == -1
