import subprocess
import sys
import threading
import unittest

from app.manual_run import ManualRunStream


class ManualRunStreamTests(unittest.TestCase):
    def _spawn(self, code):
        return subprocess.Popen(
            [sys.executable, "-u", "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            encoding="utf-8",
            bufsize=1,
        )

    def test_emits_keepalive_while_child_is_silent(self):
        process = self._spawn(
            "import time; print('start'); time.sleep(0.25); print('done')"
        )
        finalize_event = threading.Event()
        returncodes = []
        stream = ManualRunStream(
            process,
            "silent-task",
            lambda _line: None,
            lambda code: (returncodes.append(code), finalize_event.set()),
            heartbeat_seconds=0.05,
        )

        frames = list(stream.iter_sse())

        self.assertTrue(finalize_event.wait(2))
        self.assertEqual([0], returncodes)
        self.assertIn(": keepalive\n\n", frames)
        self.assertIn("data: done\n\n", frames)
        self.assertEqual("data: [DONE]\n\n", frames[-1])

    def test_client_disconnect_keeps_draining_child_to_normal_exit(self):
        process = self._spawn(
            "import time; print('start'); time.sleep(0.25); print('finished')"
        )
        finalize_event = threading.Event()
        returncodes = []
        stream = ManualRunStream(
            process,
            "disconnect-task",
            lambda _line: None,
            lambda code: (returncodes.append(code), finalize_event.set()),
            heartbeat_seconds=0.05,
        )
        output = stream.iter_sse()

        first_frame = next(output)
        self.assertEqual(": connected\n\n", first_frame)
        next(output)
        output.close()

        self.assertTrue(finalize_event.wait(2))
        self.assertEqual([0], returncodes)

    def test_nonzero_exit_is_reported_before_done(self):
        process = self._spawn("print('boom'); raise SystemExit(3)")
        finalize_event = threading.Event()
        returncodes = []
        stream = ManualRunStream(
            process,
            "failed-task",
            lambda _line: None,
            lambda code: (returncodes.append(code), finalize_event.set()),
            heartbeat_seconds=0.05,
        )

        frames = list(stream.iter_sse())

        self.assertTrue(finalize_event.wait(2))
        self.assertEqual([3], returncodes)
        self.assertTrue(any("返回非零退出码: 3" in frame for frame in frames))
        self.assertEqual("data: [DONE]\n\n", frames[-1])


if __name__ == "__main__":
    unittest.main()
