"""Tests for utils/opencode_web.py: OpenCode 2's browser mode (`opencode pair`, `opencode service stop`).

Nothing real is started: every test passes a fake `run(argv, timeout, env) -> (exit code, output)` (rule 2). The
output texts below are what OpenCode 2.5.1 and 1.19.6 printed when they were run (December 2026).
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import opencode_web as ow  # noqa: E402

OC = "/usr/local/bin/opencode"
CODE = "AbCdEfGhIjKlMnOpQrStUv"
LINK = f"http://127.0.0.1:49374/auth/connect/{CODE}"
PAIR_OUT = ("Open a link to connect. Links work once and expire in 5 minutes.\n"
            f"{LINK}\n"
            "To connect from another computer over SSH, run: ssh -L 49374:127.0.0.1:49374 user@host\n"
            "To connect from other devices, run opencode service set hostname 0.0.0.0\n")


class Fake:
    """A fake run(): answers by the arguments, and remembers every call."""

    def __init__(self, answers=None, default=(0, "")):
        self.answers, self.default, self.calls = answers or {}, default, []

    def __call__(self, argv, timeout, env):
        self.calls.append((list(argv), timeout, env))
        r = self.answers.get(tuple(argv[1:]), self.default)
        if isinstance(r, Exception):
            raise r
        return r


class TestMajorVersion(unittest.TestCase):
    def test_version_two_with_a_v(self):
        f = Fake({("--version",): (0, "opencode v2.5.1\n")})
        self.assertEqual(ow.major_version(OC, f), (2, "opencode v2.5.1"))
        self.assertEqual(f.calls[0][0], [OC, "--version"])
        self.assertEqual(f.calls[0][1], 10)

    def test_version_one_without_a_v(self):
        self.assertEqual(ow.major_version(OC, Fake({("--version",): (0, "1.19.6\n")}))[0], 1)

    def test_garbage_failure_and_a_missing_program_are_unknown(self):
        for r in ((0, "hello world"), (1, ""), (127, "no such thing 2.0"), OSError("gone")):
            with self.subTest(r=r):
                self.assertEqual(ow.major_version(OC, Fake({("--version",): r}))[0], 0)


class TestPair(unittest.TestCase):
    def test_it_finds_the_link_in_the_observed_output(self):
        f = Fake({("pair",): (0, PAIR_OUT)})
        self.assertEqual(ow.pair(OC, f, {"A": "1"}), {"url": LINK})
        argv, timeout, env = f.calls[0]
        self.assertEqual((argv, timeout, env), ([OC, "pair"], 30, {"A": "1"}))

    def test_localhost_and_crlf_are_fine(self):
        out = "Open a link.\r\nhttp://localhost:5000/auth/connect/abc_DEF-123\r\n"
        self.assertEqual(ow.pair(OC, Fake({("pair",): (0, out)}), {}), {"url": "http://localhost:5000/auth/connect/abc_DEF-123"})

    def test_a_link_to_another_host_is_refused_and_not_repeated(self):
        for url in (f"http://evil.example/auth/connect/{CODE}", f"http://127.0.0.1.evil.example:1/auth/connect/{CODE}",
                    f"https://127.0.0.1:49374/auth/connect/{CODE}", f"http://192.168.1.5:49374/auth/connect/{CODE}",
                    f"http://127.0.0.1:49374/other/{CODE}", f"http://127.0.0.1:49374/auth/connect/{CODE}?x=1"):
            with self.subTest(url=url):
                r = ow.pair(OC, Fake({("pair",): (0, "Open a link.\n" + url + "\n")}), {})
                self.assertEqual(list(r), ["error"])
                self.assertNotIn(CODE, r["error"])
                self.assertNotIn("evil", r["error"])

    def test_no_link_says_what_it_printed_trimmed_and_without_secrets(self):
        out = "something odd\n" + "x" * 2000 + f"\nsecret {CODE} http://evil.example/auth/connect/{CODE}\n"
        r = ow.pair(OC, Fake({("pair",): (0, out)}), {})
        self.assertEqual(list(r), ["error"])
        self.assertIn("something odd", r["error"])
        self.assertLess(len(r["error"]), 700)
        self.assertNotIn(CODE, r["error"])

    def test_a_failing_pair_is_an_error(self):
        r = ow.pair(OC, Fake({("pair",): (1, "boom\n")}), {})
        self.assertIn("error", r)
        self.assertNotIn("url", r)

    def test_a_failing_pair_never_hands_out_a_link_it_printed(self):
        r = ow.pair(OC, Fake({("pair",): (1, PAIR_OUT)}), {})
        self.assertEqual(list(r), ["error"])
        self.assertNotIn(CODE, r["error"])

    def test_a_timeout_or_a_missing_program_is_an_error(self):
        for exc in (TimeoutError("slow"), OSError("gone")):
            with self.subTest(exc=exc):
                r = ow.pair(OC, Fake({("pair",): exc}), {})
                self.assertEqual(list(r), ["error"])

    def test_the_link_is_never_logged(self):
        import io
        import contextlib
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ow.pair(OC, Fake({("pair",): (0, PAIR_OUT)}), {})
        self.assertNotIn(CODE, out.getvalue() + err.getvalue())


class TestStop(unittest.TestCase):
    def test_stop_runs_service_stop(self):
        f = Fake({("service", "stop"): (0, "stopped\n")})
        self.assertEqual(ow.stop(OC, f, {}), {"ok": True})
        self.assertEqual(f.calls[0][0], [OC, "service", "stop"])

    def test_failure_is_an_error_with_what_it_said(self):
        r = ow.stop(OC, Fake({("service", "stop"): (1, "not running\n")}), {})
        self.assertEqual(list(r), ["error"])
        self.assertIn("not running", r["error"])

    def test_a_timeout_is_an_error(self):
        self.assertIn("error", ow.stop(OC, Fake({("service", "stop"): TimeoutError("slow")}), {}))


class TestEnv(unittest.TestCase):
    def test_env_turns_off_the_updater_and_keeps_the_rest(self):
        env = ow.environment({"HOME": "/h", "X": "y"})
        self.assertEqual(env, {"HOME": "/h", "X": "y", "OPENCODE_DISABLE_AUTOUPDATE": "1"})


if __name__ == "__main__":
    unittest.main()
