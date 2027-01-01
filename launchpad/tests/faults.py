"""Faults that Python only prints: in a background thread, in a finalizer, in the handler of a local server.

run.py watches the test process with watch(). The stand-in servers (fake_*.py) are programs of their own: each calls
watch_program() when it starts, which appends its faults to the file that LP_TEST_FAULTS names. run.py sets that
variable, reads the file after each test and fails the test. Without the variable a stand-in only prints them.

Nothing is taken away: Python still prints every fault as before."""
import atexit
import os
import signal
import socketserver
import sys
import threading
import traceback

VARIABLE = "LP_TEST_FAULTS"


def _said(args) -> str:
    return "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))


def watch(note):
    """Call note(text) for each fault from now on. -> a function that ends it."""
    before = threading.excepthook, sys.unraisablehook, socketserver.BaseServer.handle_error
    of_thread, of_finalizer, of_handler = before

    def thread(args) -> None:
        if args.exc_type is not SystemExit:
            note(f"thread {args.thread.name if args.thread else '?'} raised\n{_said(args)}")
        of_thread(args)

    def finalizer(args) -> None:
        note(f"an exception that Python could not raise, in {args.object!r}\n{_said(args)}")
        of_finalizer(args)

    def handler(server, request, client_address) -> None:
        # A handler that raises closes the connection without an answer. A client that went away or went quiet is no fault.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            note("a server's handler raised\n" + traceback.format_exc())
        of_handler(server, request, client_address)

    def undo() -> None:
        threading.excepthook, sys.unraisablehook, socketserver.BaseServer.handle_error = before

    threading.excepthook, sys.unraisablehook, socketserver.BaseServer.handle_error = thread, finalizer, handler
    return undo


def watch_program() -> None:
    """For a stand-in program: write its faults, and an exception that ends it, to the file that the test run reads."""
    path = os.environ.get(VARIABLE)
    if not path:
        return
    name = os.path.basename(sys.argv[0])

    def note(text: str) -> None:
        with open(path, "ab", buffering=0) as f:                # one write, so that two programs rarely mix their text
            f.write(f"{name} (pid {os.getpid()}): {text}\n".encode("utf-8", "backslashreplace"))

    def ended(kind, value, trace) -> None:
        if not issubclass(kind, KeyboardInterrupt):
            note("ended by an exception\n" + "".join(traceback.format_exception(kind, value, trace)))
        sys.__excepthook__(kind, value, trace)

    sys.excepthook = ended
    # Runs before the save of coverage, which registered first: a SIGTERM in that save starts a second one and breaks the file.
    atexit.register(signal.signal, signal.SIGTERM, signal.SIG_IGN)
    watch(note)
