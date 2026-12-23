"""Runs on the Colab machine: downloads DeepSeek, loads it with Strata, and exits once it answers. Safe to run again."""
import fcntl, json, os, shutil, subprocess, sys, threading, time, urllib.request

PORT = 8123  # Colab itself uses 8080
# The A100 80 GB comes with an empty local SSD. The model looks up many small pieces, and Colab's normal disk is slow at that.
FAST = "/mnt/local-scratch"
DIR = FAST + "/deepseek" if os.path.ismount(FAST) and shutil.disk_usage(FAST).total > 300e9 else "/content/deepseek"
MODEL = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ1_M"
TOTAL_GB = 240.5
HOME = os.path.expanduser("~")
STRATA = f"{HOME}/.local/bin/strata"
RUN = f"{HOME}/.local/share/strata/install/run-deepseek-v4.1-flash-gsq-rco-iq1_m.sh"
LOG = "/content/strata.log"
# An SSH session lacks the paths a notebook has.
os.environ["PATH"] = f"{HOME}/.local/bin:/usr/local/bin:/opt/bin:" + os.environ.get("PATH", "/usr/bin:/bin")
os.environ["LD_LIBRARY_PATH"] = "/usr/lib64-nvidia:" + os.environ.get("LD_LIBRARY_PATH", "")
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["DS4_ENGRAM_THREADS"] = "64"  # keeps the SSD busy while the model looks things up
# Remember conversations, so a follow-up message is not read from the start again.
os.environ["STRATA_DS4_SLOT_KEEP"] = "1"
os.environ["STRATA_DS4_SLOT_DIR"] = os.path.dirname(DIR) + "/conversations"


def report(phase, **values):
    """The dashboard reads these lines."""
    print("@@" + json.dumps({"phase": phase, **values}), flush=True)


def fail(text):
    print(text, flush=True)
    sys.exit(3)


def sh(command):
    if subprocess.run(command, shell=True).returncode:
        fail("This step failed, see the lines above.")


def model():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/v1/models", timeout=10) as r:
            return json.load(r)["data"][0]["id"]
    except (OSError, ValueError, LookupError):
        return None


def server_runs():
    return subprocess.run(["pgrep", "-f", "run-deepseek|serve/server.py"], capture_output=True).returncode == 0


def downloaded_gb():
    total = 0
    for folder, _, files in os.walk(DIR):
        for f in files:
            try:
                total += os.stat(os.path.join(folder, f)).st_blocks * 512
            except OSError:  # renamed while we looked
                pass
    return total / 1e9


def engine_read_gb():
    """How much the engine has read from disk so far."""
    best = 0
    for pid in subprocess.run(["pgrep", "-f", "strata-dsv41"], capture_output=True, text=True).stdout.split():
        try:
            with open(f"/proc/{pid}/io") as f:
                best = max(best, int(dict(line.split(": ") for line in f.read().splitlines())["read_bytes"]))
        except (OSError, ValueError, KeyError):
            pass
    return best / 1e9


def prepare():
    gpu, mib = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                       text=True).strip().splitlines()[0].rsplit(",", 1)
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    report("prepare", gpu=gpu, vram_gb=round(int(mib) / 1024), ram_gb=round(ram))
    if int(mib) < 39_000 or int(mib) / 1024 + ram < 120:
        fail("This machine is too small for the model.")
    os.makedirs(DIR, exist_ok=True)
    if shutil.disk_usage(DIR).free / 1e9 + downloaded_gb() < 245:
        fail("Not enough disk space on this machine.")
    if not os.path.exists(STRATA):
        sh("curl -fsSL https://github.com/Niko1221/Strata/releases/latest/download/install.sh -o /tmp/strata.sh && sh /tmp/strata.sh")

    done = threading.Event()

    def watch():
        while not done.wait(3):
            report("download", done_gb=round(min(downloaded_gb(), TOTAL_GB), 1), total_gb=TOTAL_GB)
    threading.Thread(target=watch, daemon=True).start()
    # The uncensored model (AtomicChat), plus the speed-up and picture parts (ISTA-DASLab). Fixed versions.
    sh(f"hf download AtomicChat/DeepSeek-V4.1-Flash-1214-Uncensored-GSQ-RCO-GGUF --revision 53ad6e0c5b747e9e882e6855289c1d16af5b6812 --include '{MODEL}-*' --local-dir {DIR}")
    sh(f"hf download ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF dspark-DeepSeek-V4.1-Flash-1214-MXFP4.gguf mmproj-DeepSeek-V4.1-Flash-1214-Q8_0.gguf --revision 02631ea947c2548e52b520d72a8fe63d43804bf5 --local-dir {DIR}")
    done.set()
    report("load", read_gb=0)
    sh(f"{STRATA} install --family deepseek41 --gguf-dir {DIR}/{MODEL}-00001-of-00007.gguf --context 131072 --port {PORT} --yes --no-start --no-browser")
    subprocess.Popen(["sh", RUN], stdin=subprocess.DEVNULL, stdout=open(LOG, "w"), stderr=subprocess.STDOUT, start_new_session=True)


def main():
    lock = open("/tmp/deepseek.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)  # a second copy after a lost connection waits for the first one
    if not model():
        if not server_runs():
            prepare()
        end = time.time() + 1800
        while not model():
            if time.time() > end or not server_runs():
                print(open(LOG).read()[-3000:])
                fail("The model could not be loaded, see the lines above.")
            report("load", read_gb=round(engine_read_gb(), 1))
            time.sleep(4)
    report("ready", model=model())


main()
