"""Local dashboard: starts DeepSeek on your Colab units, connects it to this PC, and shows how it is doing.
Closing this window (or Ctrl+C) stops the Colab machine."""
import collections, ctypes, json, os, re, subprocess, sys, threading, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import bionic

HERE = Path(__file__).resolve().parent
SESSION = "deepseek"
WEB_PORT = 18100                # the dashboard
MODEL_PORT = 18123              # the model on this PC: http://127.0.0.1:18123/v1
REMOTE_PORT = 8123
KEY = Path.home() / ".deepseek-colab" / "colab_ed25519"
COLAB = [sys.executable, "-m", "colab_cli.cli"]
SIGNIN = [sys.executable, "-u", str(HERE / "signin.py")]
ADOPT = [sys.executable, str(HERE / "adopt.py")]
CONNECT_PAGE = "https://colab.research.google.com/github/mathieuderudder/deepseek-colab-bionic/blob/main/connect.ipynb"
MACHINES = {                    # asked in this order
    "G4": ["--gpu", "G4"],
    "A100 80 GB": ["--gpu", "A100", "--high-mem"],
    "H100": ["--gpu", "H100"],
}
WAIT_FOR_MACHINE = 3600
RETRY_PAUSE = 30
MAX_HOURS = 12
OPENSSH = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BUSY = re.compile(r"HTTP 50[234]|precondition failed|timed out", re.I)


class Stopped(Exception):
    """The user pressed stop, or the time was up."""


class Failed(Exception):
    """args: a code the page translates, and details."""


class Starter:
    def __init__(self):
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        self.child = None           # the program that may be ended by a stop
        self.creating = False       # Google is being asked for a machine: never cut this off, or it may leave one running
        self.tunnel = None
        self.log = collections.deque(maxlen=300)
        self.speeds = collections.deque(maxlen=90)
        self.reset()
        self.balance = self.rate = self.assignments = None
        self.bionic = "missing"

    def reset(self):
        self.phase, self.error, self.detail = "idle", None, ""
        self.progress, self.machine, self.metrics = {}, {}, None
        self.since = self.deadline = self.start_balance = None
        self.notice = None
        self.refused = set()

    # ---- helpers

    def say(self, text):
        for line in str(text).splitlines():
            if line.strip():
                self.log.append(f"{time.strftime('%H:%M:%S')}  {line.rstrip()[:400]}")

    def check(self):
        if self.stop_event.is_set() or (self.deadline and time.time() > self.deadline):
            raise Stopped

    def pause(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.check()
            time.sleep(0.2)

    def run(self, args, on_line=None, stoppable=True):
        """Runs a program, passes its lines on and returns (exit code, output)."""
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", creationflags=HIDDEN,
                                 env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        if stoppable:
            self.child = child
            if self.stop_event.is_set():
                child.kill()
        lines = collections.deque(maxlen=200)
        for line in child.stdout:
            line = line.rstrip()
            if on_line and line.startswith("@@"):
                on_line(line[2:])
            elif line:
                lines.append(line)
                if on_line:
                    self.say(line)
        code = child.wait()
        if stoppable:
            self.child = None
            self.check()
        return code, "\n".join(lines)

    def colab(self, *args, **kw):
        return self.run([*COLAB, *args], **kw)

    def usage(self):
        code, out = self.colab("usage", stoppable=False)
        numbers = [re.search(p, out) for p in (r"balance:\s*([\d.]+)", r"rate:\s*([\d.]+)", r"assignments:\s*(\d+)")]
        if code or not all(numbers):
            return False
        self.balance, self.rate, self.assignments = float(numbers[0][1]), float(numbers[1][1]), int(numbers[2][1])
        return True

    def exists(self):
        return f"[{SESSION}]" in self.colab("sessions", stoppable=False)[1]

    # ---- the steps

    def start(self, hours, website=False):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return False
            self.reset()
            self.stop_event.clear()
            self.speeds.clear()
            self.phase = "signin"
            self.thread = threading.Thread(target=self.work, args=(hours, website), daemon=True)
            self.thread.start()
            return True

    def stop(self):
        with self.lock:
            if not (self.thread and self.thread.is_alive()):
                return
            self.stop_event.set()
            self.phase = "stopping"
            child = self.child
        if child and child.poll() is None:
            child.kill()

    def work(self, hours, website):
        try:
            self.prepare_pc()
            self.get_machine(hours, website)
            self.load_model()
            self.keep_connected()
        except Stopped:
            pass
        except Failed as e:
            self.error, self.detail = e.args[0], (e.args[1] if len(e.args) > 1 else "")
        except Exception as e:  # never leave a machine running because of a bug here
            self.error, self.detail = "unexpected", f"{type(e).__name__}: {e}"
        finally:
            self.finish()

    def prepare_pc(self):
        if not KEY.exists():
            KEY.parent.mkdir(exist_ok=True)
            subprocess.run([str(OPENSSH / "ssh-keygen.exe"), "-q", "-t", "ed25519", "-N", "", "-C", "colab-deepseek", "-f", str(KEY)],
                           check=True, creationflags=HIDDEN)
        code, out = self.run(SIGNIN, on_line=lambda mark: setattr(self, "notice", mark))
        self.notice = None
        if code or not self.usage():
            self.colab("logout", stoppable=False)
            raise Failed("signin", out[-300:])

    def get_machine(self, hours, website):
        self.phase = "machine"
        if not self.exists() and website:
            self.use_website_machine()
        elif not self.exists():
            end = time.time() + WAIT_FOR_MACHINE
            while not self.ask_google():
                if time.time() > end:
                    raise Failed("full")
                self.notice = "full"
                self.pause(RETRY_PAUSE)
        self.notice = None
        self.since = time.time()
        self.deadline = self.since + hours * 3600
        self.start_balance = self.balance
        self.usage()

    def use_website_machine(self):
        """You click Connect on the Colab website; that machine is taken over here. Machines that already ran are left alone."""
        self.notice = "website"
        code, out = self.run([*ADOPT, "list"])
        if code:
            raise Failed("connection", out[-300:])
        before = out.split()
        webbrowser.open(CONNECT_PAGE)
        self.say("Waiting for a machine from the Colab website")
        end = time.time() + WAIT_FOR_MACHINE
        while time.time() < end:
            out = self.run([*ADOPT, "take", SESSION, *before], stoppable=False)[1]
            if "SMALL" in out:
                self.notice = "small"
                self.say("Google gave the small 40 GB A100; it was given back")
            if "MACHINE " in out:
                self.machine = {"gpu": out.split("MACHINE ")[1].split()[0]}
                self.say(f"Using the {self.machine['gpu']} from the Colab website")
                return
            self.pause(5)
        raise Failed("full")

    def ask_google(self):
        for name, kind in MACHINES.items():
            if name in self.refused:
                continue
            self.check()
            self.machine = {"asked": name}
            self.say(f"Asking Google for: {name}")
            self.creating = True
            try:
                code, out = self.colab("new", "-s", SESSION, *kind, stoppable=False)
            finally:
                self.creating = False
            self.say(out)
            if code == 0:
                self.machine = {"gpu": name}
                return True
            if not BUSY.search(out):   # for example: not part of this subscription
                self.refused.add(name)
                if len(self.refused) == len(MACHINES):
                    raise Failed("refused", out[-300:])
        return False

    def load_model(self):
        self.phase = "prepare"
        code, out = self.colab("upload", "-s", SESSION, str(HERE / "remote.py"), "content/remote.py")
        if code:
            raise Failed("connection", out[-300:])
        for _ in range(4):
            code, out = self.colab("ssh", "-s", SESSION, "-i", str(KEY), "--", "python3 -u /content/remote.py", on_line=self.remote_line)
            if code == 0:
                return
            if code != 255:   # 255: the connection was lost; the script carries on where it was
                raise Failed("model", out[-600:])
            self.say("Connection lost, trying again")
            self.pause(5)
        raise Failed("connection", out[-300:])

    def remote_line(self, text):
        try:
            data = json.loads(text)
        except ValueError:
            return
        phase = data.pop("phase", None)
        if phase == "prepare":
            self.machine.update(data)
        elif phase in ("download", "load") and not self.stop_event.is_set():
            self.phase, self.progress = phase, data

    def open_tunnel(self):
        bridge = subprocess.list2cmdline([p.replace("\\", "/") for p in
                                          [*COLAB, "ssh", "--proxy-mode", "-s", SESSION, "-i", str(KEY)]])
        return subprocess.Popen(
            [str(OPENSSH / "ssh.exe"), "-N", "-L", f"127.0.0.1:{MODEL_PORT}:127.0.0.1:{REMOTE_PORT}", "-i", str(KEY),
             "-o", f"ProxyCommand={bridge}", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=nul",
             "-o", "LogLevel=ERROR", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30", "root@colab-runtime"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=HIDDEN)

    def model_api(self, path, body=None, timeout=15):
        request = urllib.request.Request(f"http://127.0.0.1:{MODEL_PORT}{path}", json.dumps(body).encode() if body else None,
                                         {"Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return json.load(r)

    def keep_connected(self):
        self.phase = "connect"
        opened = misses = 0
        next_usage = time.time() + 60
        while True:
            self.check()
            if self.tunnel is None or self.tunnel.poll() is not None:
                if opened >= 5 and self.phase != "ready" and not self.exists():
                    raise Failed("gone")
                self.tunnel = self.open_tunnel()
                opened += 1
                self.pause(4)
            try:
                self.metrics = self.model_api("/metrics")
                self.phase, misses, opened = "ready", 0, 0
                self.speeds.append(self.metrics.get("live", {}).get("tok_s") or 0)
            except (OSError, ValueError):
                misses += 1
                if misses >= 5:
                    self.phase = "connect"
                    if misses % 15 == 0 and not self.exists():
                        raise Failed("gone")
            if time.time() > next_usage:
                self.usage()
                next_usage = time.time() + 60
            self.pause(2)

    def finish(self):
        self.phase = "stopping"
        if self.tunnel and self.tunnel.poll() is None:
            self.tunnel.terminate()
        self.tunnel = None
        for _ in range(3):
            try:
                if not self.exists() or self.colab("stop", "-s", SESSION, stoppable=False)[0] == 0:
                    break
            except OSError:
                pass
            time.sleep(3)
        else:
            self.error = "notstopped"
        self.usage()
        self.metrics, self.since, self.deadline, self.progress = None, None, None, {}
        self.phase = "error" if self.error else "idle"

    # ---- what the page asks for

    def state(self):
        m = self.metrics or {}
        live, totals, hw, fixed = (m.get(k) or {} for k in ("live", "totals", "hardware", "hardware_static"))
        last = next((r for r in m.get("requests") or [] if r.get("decode_tok_s")), {})
        now = time.time()
        return {
            "phase": self.phase, "error": self.error, "detail": self.detail, "notice": self.notice, "progress": self.progress,
            "machine": self.machine, "bionic": self.bionic, "url": f"http://127.0.0.1:{MODEL_PORT}/v1",
            "running_s": now - self.since if self.since else None, "left_s": self.deadline - now if self.deadline else None,
            "balance": self.balance, "rate": self.rate,
            "used": max(0, self.start_balance - self.balance) if self.start_balance is not None and self.balance is not None and self.since else None,
            "other_machines": bool(self.assignments) and self.phase in ("idle", "error"),
            "live": {k: live.get(k) for k in ("state", "tok_s", "generated", "prompt_read", "prompt_total")},
            "last_tok_s": last.get("decode_tok_s"),
            "average_tok_s": totals["output_tokens"] / (totals["decode_ms"] / 1000) if totals.get("decode_ms") else None,
            "answers": totals.get("requests"), "tokens": totals.get("output_tokens"), "speeds": list(self.speeds),
            "gpu": {"util": hw.get("gpu_util"), "used": hw.get("gpu_mem_used"), "temp": hw.get("gpu_temp"),
                    "total": (fixed.get("gpu_vram_total_mib") or 0) * 2**20 or None},
            "ram": {"used": hw.get("ram_used"), "total": hw.get("ram_total")},
            "log": list(self.log)[-120:],
        }

    def extend(self, hours):
        if self.deadline and self.since:
            self.deadline = min(self.deadline + hours * 3600, self.since + MAX_HOURS * 3600)

    def test(self):
        started = time.time()
        out = self.model_api("/v1/chat/completions", {
            "model": "DeepSeek-V4.1-Flash-1214", "max_tokens": 700, "reasoning_effort": "none",
            "messages": [{"role": "user", "content": "Write a Python function is_prime(n). Code only."}]}, timeout=300)
        return {"text": out["choices"][0]["message"].get("content") or "", "seconds": time.time() - started,
                "tokens": (out.get("usage") or {}).get("completion_tokens")}


STARTER = Starter()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False   # on Windows, reuse would let two dashboards share the port
    daemon_threads = True


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def own_page(self):
        """Other websites in your browser must not be able to use this."""
        return self.headers.get("Host") in (f"127.0.0.1:{WEB_PORT}", f"localhost:{WEB_PORT}")

    def do_GET(self):
        if not self.own_page():
            return self.answer(403, {})
        if self.path == "/":
            return self.answer(200, (HERE / "page.html").read_bytes(), "text/html")
        if self.path == "/api/state":
            return self.answer(200, STARTER.state())
        self.answer(404, {})

    def do_POST(self):
        # a foreign page cannot send this header without permission, which is never given
        if not self.own_page() or self.headers.get("X-Dashboard") != "1":
            return self.answer(403, {})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000)) or b"{}")
            hours = min(max(float(body.get("hours", 3)), 0.5), MAX_HOURS)
        except (ValueError, TypeError, AttributeError):
            return self.answer(400, {})
        if self.path == "/api/start":
            STARTER.bionic = bionic.link(MODEL_PORT)
            return self.answer(200, {"ok": STARTER.start(hours, body.get("website") is True)})
        if self.path == "/api/stop":
            STARTER.stop()
            return self.answer(200, {"ok": True})
        if self.path == "/api/extend":
            STARTER.extend(1)
            return self.answer(200, {"ok": True})
        if self.path == "/api/test":
            try:
                return self.answer(200, STARTER.test())
            except (OSError, ValueError, LookupError) as e:
                return self.answer(502, {"error": str(e)})
        self.answer(404, {})


def clean_up():
    """Runs on its own after the window was closed: stops the machine, also one that Google was still creating."""
    end = time.time() + (300 if "--creating" in sys.argv else 0)
    while True:
        if STARTER.exists():
            for _ in range(3):
                if STARTER.colab("stop", "-s", SESSION, stoppable=False)[0] == 0:
                    return
                time.sleep(3)
        if time.time() > end:
            return
        time.sleep(5)


def on_close(kind):
    """Windows gives a closing window only seconds, so a separate program stops the machine."""
    if kind in (2, 5, 6) and STARTER.thread and STARTER.thread.is_alive():
        subprocess.Popen([sys.executable, str(HERE / "dashboard.py"), "--clean-up"] + (["--creating"] if STARTER.creating else []),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=HIDDEN | subprocess.CREATE_NEW_PROCESS_GROUP)
        for child in (STARTER.child, STARTER.tunnel):
            if child and child.poll() is None:
                child.kill()
    return False


def main():
    address = f"http://127.0.0.1:{WEB_PORT}"
    try:
        server = Server(("127.0.0.1", WEB_PORT), Page)
    except OSError:
        print("The dashboard is already open.")
        webbrowser.open(address)
        return
    STARTER.bionic = bionic.link(MODEL_PORT)
    handler = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(on_close)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    print(f"\n  Dashboard: {address}\n\n  Keep this window open. Closing it stops the Colab machine.\n", flush=True)
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    print("  Stopping...", flush=True)
    STARTER.stop()
    if STARTER.thread:
        STARTER.thread.join(300)
    if STARTER.error == "notstopped":
        print("  WARNING: the machine could not be stopped. Stop it in Colab: Runtime > Manage sessions.")


if __name__ == "__main__":
    clean_up() if "--clean-up" in sys.argv else main()
