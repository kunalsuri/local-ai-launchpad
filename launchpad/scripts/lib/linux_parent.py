"""Linux only. Replace this short-lived interpreter with the exact server chosen by ChatServer.

Run after Popen, never in preexec_fn. The launching process reads status until exec closes the pipe.
"""
import os
import sys


def launch(parent, status, argv):
    try:
        import ctypes
        import signal

        os.set_inheritable(status, False)
        libc = ctypes.CDLL(None, use_errno=True)
        # PR_SET_PDEATHSIG covers the creating thread. ChatServer keeps it alive until this process exits.
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
            raise OSError(os.strerror(ctypes.get_errno()))
        if os.getppid() != parent:  # the launcher died before prctl could take effect
            raise OSError("the launcher has already stopped")
        os.write(status, b"ready")
        os.execvp(argv[0], argv)
    except Exception as exc:
        os.write(status, str(exc).encode("utf-8", "replace")[:1024] or b"launch failed")
        return 1


if __name__ == "__main__":
    sys.exit(launch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]))
