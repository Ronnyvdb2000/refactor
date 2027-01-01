"""Unwind normal runner contexts on cancellation; never checkpoint interrupted work."""
from contextlib import contextmanager
import signal


class RunnerCancelled(BaseException):
    def __init__(self, signum):
        self.exit_code = 128 + signum
        super().__init__('Project runner cancellation requested')


@contextmanager
def cancellation_signals():
    previous = {}
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        # Give rollback and conditional lease release a chance to finish even
        # when the runner escalates from SIGINT to SIGTERM during unwinding.
        if stopping:
            return
        stopping = True
        raise RunnerCancelled(signum)

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
