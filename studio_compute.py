"""One machine-local slot shared by the render server and Applio training."""
import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def compute_slot(check=None, *, wait=True):
    path = Path(__file__).resolve().parent / ".studio-compute.lock"
    with path.open("a+b") as handle:
        if not handle.seek(0, os.SEEK_END):
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        while True:
            if check:
                check()
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if not wait:
                    yield False
                    return
                time.sleep(.25)
        yield True
        # Closing the descriptor releases the lock, including on process exit.
