"""Replay, end to end: the real engine against a fake TTS server and player."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "mod/engine/speak.py"


class ReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.spoken = spoken = []
        self.requests = requests = []

        class Kokoro(BaseHTTPRequestHandler):
            def do_POST(handler):
                body = handler.rfile.read(int(handler.headers["Content-Length"]))
                spoken.append(json.loads(body)["input"])
                requests.append({"model": json.loads(body)["model"],
                                 "auth": handler.headers.get("Authorization")})
                handler.send_response(200)
                handler.send_header("Content-Length", "2")
                handler.end_headers()
                handler.wfile.write(b"\0\0")

            def log_message(handler, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Kokoro)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        player = root / "bin/paplay"
        player.parent.mkdir()
        player.write_text("#!/bin/sh\nexec cat >/dev/null\n")
        player.chmod(0o755)
        (root / "conf").mkdir()
        (root / "conf/config.json").write_text(json.dumps(
            {"kokoro_url": f"http://127.0.0.1:{server.server_port}/v1/audio/speech"}))
        self.state = root / "state/claude-tts"
        self.state.mkdir(parents=True)
        (self.state / "last.txt").write_text("Reply from another session.")
        self.root = root
        self.env = dict(os.environ, CLAUDE_TTS_HOME=str(root / "conf"),
                        XDG_STATE_HOME=str(root / "state"),
                        PATH=f"{player.parent}{os.pathsep}{os.environ['PATH']}")

    def run_engine(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-B", str(ENGINE), *args], input=stdin,
                              env=self.env, capture_output=True, text=True, timeout=30)

    def heard(self):
        deadline = time.time() + 10
        while time.time() < deadline:
            if self.spoken and not (self.state / "player.pid").exists():
                break
            time.sleep(0.05)
        return self.spoken

    def test_replay_stdin_speaks_that_text_cleaned(self):
        r = self.run_engine("replay", "--stdin", stdin="**My** own reply.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.heard(), ["My own reply."])

    def test_replay_stdin_without_a_reply_does_not_fall_back(self):
        r = self.run_engine("replay", "--stdin")
        self.assertEqual((r.returncode, r.stderr.strip()), (2, "nothing to replay yet"))
        time.sleep(0.5)
        self.assertEqual(self.spoken, [])

    def test_stop_or_replay_stdin_replays_that_text_when_quiet(self):
        r = self.run_engine("stop-or-replay", "--stdin", stdin="My own reply.")
        self.assertEqual(r.stdout.strip(), "replaying", r.stderr)
        self.assertEqual(self.heard(), ["My own reply."])

    def test_stop_or_replay_stops_when_playing_even_without_a_reply(self):
        other = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(other.kill)
        (self.state / "player.pid").write_text(str(other.pid))
        r = self.run_engine("stop-or-replay", "--stdin")
        self.assertEqual(r.stdout.strip(), "stopped", r.stderr)
        self.assertNotEqual(other.wait(timeout=5), 0)

    def test_replay_in_a_terminal_reads_the_latest_reply(self):
        r = self.run_engine("replay")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.heard(), ["Reply from another session."])


if __name__ == "__main__":
    unittest.main()


class ServerWithKeyTest(ReplayTest):
    """A proxy such as a LiteLLM router: its own model name, and a key read from a file."""

    def setUp(self):
        super().setUp()
        conf = self.root / "conf/config.json"
        c = json.loads(conf.read_text())
        (self.root / "key").write_text("sk-test\n")
        c.update(model="local-first/kokoro", api_key_file=str(self.root / "key"))
        conf.write_text(json.dumps(c))

    def test_sends_the_model_name_and_the_key(self):
        r = self.run_engine("say", "Through the router.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.heard(), ["Through the router."])
        self.assertEqual(self.requests[0], {"model": "local-first/kokoro", "auth": "Bearer sk-test"})

