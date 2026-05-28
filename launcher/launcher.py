from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List


def _get_root_dir() -> Path:
    # When frozen (.exe), the base is the folder where the exe lives
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # exe is in dist/, main.py sits in the parent (project root)
        if (exe_dir / "main.py").exists():
            return exe_dir
        if (exe_dir.parent / "main.py").exists():
            return exe_dir.parent
        return exe_dir
    # dev mode
    return Path(__file__).resolve().parents[1]


ROOT_DIR = _get_root_dir()
RUNTIME_DIR = ROOT_DIR / "runtime"
MAIN_PY = ROOT_DIR / "main.py"


def _ensure_runtime():
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT_DIR / ".env")
    except Exception:
        pass


def _get_slot_id() -> int:
    # 1) arg: --slot N
    args = sys.argv[1:]
    if "--slot" in args:
        i = args.index("--slot")
        if i + 1 < len(args):
            try:
                return int(args[i + 1])
            except Exception:
                pass

    # 2) infer from exe name: Crawler_01.exe -> 1
    exe_name = Path(sys.executable if getattr(sys, "frozen", False) else __file__).name
    m = re.search(r"(\d{1,2})", exe_name)
    if m:
        return int(m.group(1))

    # default
    return 1


SLOT_ID = _get_slot_id()
PID_FILE = RUNTIME_DIR / f"pids_slot{SLOT_ID}.json"


@dataclass
class WorkerProc:
    pid: int
    started_at: float


def _read_pids() -> List[WorkerProc]:
    _ensure_runtime()
    if not PID_FILE.exists():
        return []
    try:
        data = json.loads(PID_FILE.read_text(encoding="utf-8"))
        out: List[WorkerProc] = []
        for item in data:
            if isinstance(item, dict) and "pid" in item:
                out.append(WorkerProc(pid=int(item["pid"]), started_at=float(item.get("started_at", 0))))
        return out
    except Exception:
        return []


def _write_pids(pids: List[WorkerProc]) -> None:
    _ensure_runtime()
    data = [{"pid": p.pid, "started_at": p.started_at} for p in pids]
    PID_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _cleanup_dead_pids(pids: List[WorkerProc]) -> List[WorkerProc]:
    alive = [p for p in pids if _pid_alive(p.pid)]
    if len(alive) != len(pids):
        _write_pids(alive)
    return alive


def _python_executable() -> str:
    # 1) explicit override in .env
    env_py = os.getenv("WORKER_PYTHON")
    if env_py:
        p = Path(env_py)
        if p.exists():
            return str(p)

    # 2) auto-detect common venv layouts
    candidates = [
        ROOT_DIR / ".venv" / "Scripts" / "python.exe",
        ROOT_DIR / "venv" / "Scripts" / "python.exe",
        ROOT_DIR / "env" / "Scripts" / "python.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)

    return "python"


def start_one_worker() -> WorkerProc:
    if not MAIN_PY.exists():
        raise FileNotFoundError(f"main.py not found at: {MAIN_PY}")

    py = _python_executable()

    creationflags = 0
    if os.name == "nt":
        # NEW_CONSOLE => each worker gets its own terminal window
        # NEW_PROCESS_GROUP => so ctrl-break can be delivered if needed
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NEW_CONSOLE

    delay_s = float(os.getenv("WORKER_START_DELAY_S", "0.5") or "0.5")
    time.sleep(max(0.0, delay_s))

    proc = subprocess.Popen(
        [py, str(MAIN_PY)],
        cwd=str(ROOT_DIR),
        creationflags=creationflags,
        stdout=None,
        stderr=None,
        env=os.environ.copy(),
    )
    return WorkerProc(pid=proc.pid, started_at=time.time())


def main():
    _ensure_runtime()
    _load_env()

    args = sys.argv[1:]
    if "--stop" in args:
        # stop only this slot (optional)
        pids = _cleanup_dead_pids(_read_pids())
        for p in pids:
            if os.name == "nt":
                try:
                    os.kill(p.pid, signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
                except Exception:
                    pass
            else:
                try:
                    os.kill(p.pid, signal.SIGINT)
                except Exception:
                    pass
        _write_pids([])
        print(f"[LAUNCHER] Slot {SLOT_ID} stopped.")
        return

    # If this slot is already running, do not start a second worker
    current = _cleanup_dead_pids(_read_pids())
    if current:
        print(f"[LAUNCHER] Slot {SLOT_ID} already running. PID={current[0].pid}")
        time.sleep(1.0)
        return

    wp = start_one_worker()
    _write_pids([wp])
    print(f"[LAUNCHER] Started slot {SLOT_ID} worker PID={wp.pid}")
    # Fire-and-forget: the launcher exits; the worker console is what the operator watches.


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            _ensure_runtime()
            import traceback
            (RUNTIME_DIR / f"launcher_crash_slot{SLOT_ID}.log").write_text(
                traceback.format_exc(), encoding="utf-8"
            )
        finally:
            raise
