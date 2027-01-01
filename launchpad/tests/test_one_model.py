"""Tests for utils/one_model.py (the orphan llama-server of an unguarded `serve`, and who may start a model) and for
ChatServer's `mark`, which tells other programs that the setup page's chat holds a model. The operating system is
pinned: no port is opened and no program is asked."""
import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
sys.path.insert(0, str(HERE))
import chat_server  # noqa: E402
import model_setup  # noqa: E402
import one_model  # noqa: E402
import state  # noqa: E402
import test_chat_server as tcs  # noqa: E402  (module import: its test classes are not collected twice)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pinned = mock.patch.dict(os.environ, {"STATE_FILE": str(Path(folder.name) / "state")})
        pinned.start()
        self.addCleanup(pinned.stop)


class TestOrphan(Base):
    SS = 'LISTEN 0 5 127.0.0.1:8099 0.0.0.0:* users:(("llama-server",pid=%d,fd=3))'
    NETSTAT = "  TCP    127.0.0.1:8099     0.0.0.0:0    LISTENING    %d"

    def ask(self, busy=True, system="Linux", output="", tools=("ss", "netstat")):
        with mock.patch.object(chat_server, "port_in_use", return_value=busy), \
                mock.patch.object(chat_server, "http_probe", return_value=("", "HTTP: no answer")):
            return one_model.orphan(system, lambda n: n if n in tools else None, lambda *a, **kw: output)

    def test_no_record_and_a_free_port_are_no_orphan(self):
        self.assertEqual(self.ask(), "")
        one_model.record(4321, 8099)
        self.assertEqual(self.ask(busy=False), "")

    def test_only_the_recorded_process_on_the_recorded_port_is_an_orphan(self):
        one_model.record(4321, 8099)
        for system, line in (("Linux", self.SS), ("Windows", self.NETSTAT)):
            with self.subTest(system):
                self.assertIn("4321", self.ask(system=system, output=line % 4321))
                self.assertEqual(self.ask(system=system, output=line % 432), "", "another process")
                self.assertEqual(self.ask(system=system, output=line % 43210), "", "exact match only")

    def test_a_holder_that_cannot_be_identified_counts_and_is_said(self):
        one_model.record(4321, 8099)
        self.assertIn("could not tell", self.ask(tools=()))

    def test_forget_clears_only_its_own_record(self):
        one_model.record(4321, 8099)
        one_model.forget(1)
        self.assertEqual(state.get("serve_pid"), "4321")
        one_model.forget(4321)
        self.assertEqual((state.get("serve_pid"), state.get("serve_port")), ("", ""))


class TestSpeedTestAfterADownload(Base):
    """The test that ends a download loads the model: it is skipped, and said, while another model runs."""

    def install(self):
        """-> (the speed test ran, the state file, what was said)"""
        with state.model_download_lock(), mock.patch.object(model_setup, "check_model_speed", return_value=0) as run, \
                mock.patch.object(one_model, "say") as say:
            model_setup.installed_and_tested("m", "o/m", 5, Path("m.gguf"), None)
        return run.called, state.all(), " ".join(str(c.args[0]) for c in say.call_args_list)

    def test_it_runs_when_nothing_else_does(self):
        ran, saved, _ = self.install()
        self.assertTrue(ran)
        self.assertEqual((saved["dl_state"], saved["dl_bench"]), ("done", "ok"))

    def test_it_is_skipped_and_said_while_a_model_is_served(self):
        with state.serve_lock():
            ran, saved, said = self.install()
        self.assertFalse(ran)
        self.assertEqual((saved["installed"], saved["dl_active"], saved["dl_state"], saved["dl_bench"]),
                         ("m", "0", "done", "busy"))
        self.assertIn("speed test was skipped", said)
        self.assertIn("already running", said)


class TestChatServerMark(Base):
    """The mark is held from before the launch until the process has ended, and is free before the job says so."""

    def make(self, argv=None):
        self.events = []

        @contextlib.contextmanager
        def mark():
            self.events.append("in")
            try:
                yield True
            finally:
                self.events.append(("out", cs.proc is None or cs.proc.poll() is not None,
                                    cs.job.get("state")))
        cs = chat_server.ChatServer(lambda: list(argv or tcs.SERVER), environ={}, system="Linux", mark=mark)
        self.addCleanup(cs.stop)
        return cs

    def start(self, cs):
        port = tcs.free_port()
        return cs.start(Path("/m/a.gguf"), "A", port)[0]

    def settle(self, cs, *states):
        end = time.monotonic() + 60
        while cs.status()["state"] not in states and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIn(cs.status()["state"], states)

    def assert_released_once(self, busy):
        self.assertEqual([e if e == "in" else e[0] for e in self.events], ["in", "out"])
        _, ended, job = self.events[-1]
        self.assertTrue(ended, "the process has ended")
        self.assertIn(job, busy, "freed before the job leaves a busy state")

    def test_held_while_the_server_runs_and_freed_by_stop(self):
        cs = self.make()
        self.assertEqual(self.start(cs), 202)
        self.settle(cs, "running")
        self.assertEqual(self.events, ["in"])
        cs.stop()
        self.assert_released_once(("stopping",))

    def test_freed_when_the_server_ends_by_itself(self):
        with mock.patch.dict(os.environ, {"FAKE_LLAMA_EXIT": "1"}):
            cs = self.make()
            self.start(cs)
            self.settle(cs, "failed")
        self.assert_released_once(("starting", "running"))

    def test_freed_when_the_program_cannot_be_started(self):
        for error in (OSError("no"), RuntimeError("no thread")):
            with self.subTest(error=error):
                cs = self.make()
                with mock.patch.object(chat_server, "_start_process", side_effect=error):
                    self.assertEqual(self.start(cs), 500)
                self.assert_released_once(("reserved",))

    def test_freed_when_a_thread_cannot_be_started_after_the_launch(self):
        cs = self.make()
        cs.help_flags(patient=True)
        real = chat_server.threading.Thread.start

        def start(thread):
            if getattr(thread, "_target", None) == cs._watch:
                raise RuntimeError("no thread")
            real(thread)
        with mock.patch.object(chat_server.sys, "platform", "test"), \
                mock.patch.object(chat_server.threading.Thread, "start", start):
            self.assertEqual(cs.start(Path("/m/a.gguf"), "A", tcs.free_port(), flags_asked=True)[0], 500)
        self.assert_released_once(("starting",))

    def test_a_refused_start_takes_no_mark(self):
        cs = self.make()
        with mock.patch.object(chat_server, "port_in_use", return_value=True):
            self.assertEqual(self.start(cs), 409)
        self.assertEqual(self.events, [])

    def test_with_the_serve_lock_the_chat_counts_as_a_served_model(self):
        cs = chat_server.ChatServer(lambda: list(tcs.SERVER), environ={}, system="Linux", mark=state.serve_lock)
        self.addCleanup(cs.stop)
        self.assertEqual(self.start(cs), 202)
        self.assertTrue(state.serving())
        cs.stop()
        self.assertFalse(state.serving())


if __name__ == "__main__":
    unittest.main()
