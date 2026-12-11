"""Collects PC stats with psutil (+ nvidia-smi for NVIDIA GPUs if present)."""
import platform
import shutil
import subprocess
import sys
import time

import psutil

from . import procs_fast

SKIP_FS = {"squashfs", "tmpfs", "devtmpfs", "overlay", "iso9660"}
NOWIN = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW: the agent runs without a console (#53)
GPU_POLL_S = 3       # how often nvidia-smi is asked while it works
GPU_RETRY_S = 60     # after it fails (driver installed but no usable GPU), wait this long before trying again


def _os_name() -> str:
    """'Windows 11' (platform.release() still says 10 on Windows 11; the build number tells them apart)."""
    if platform.system() == "Windows":
        try:
            return "Windows 11" if int(platform.version().split(".")[2]) >= 22000 else f"Windows {platform.release()}"
        except (IndexError, ValueError):
            pass
    return f"{platform.system()} {platform.release()}"


class Metrics:
    def __init__(self):
        self._net = psutil.net_io_counters()
        self._t = time.time()
        psutil.cpu_percent(percpu=True)  # prime the counters
        for p in psutil.process_iter():  # prime per-process CPU too, else the first list shows 0% everywhere
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        self._gpu_cache, self._gpu_t = None, 0.0
        self._proc_cache, self._proc_t = [], 0.0
        self._proc_mem = []
        self._disk_cache, self._disk_t = [], 0.0
        self._ncpu = psutil.cpu_count() or 1
        self._has_nvidia = shutil.which("nvidia-smi") is not None

    def _gpu(self):
        if not self._has_nvidia:
            return None
        wait = GPU_POLL_S if self._gpu_cache is not None or not self._gpu_t else GPU_RETRY_S
        if time.time() - self._gpu_t < wait:
            return self._gpu_cache
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, creationflags=NOWIN,
            ).stdout.strip().splitlines()[0]
            name, util, temp, used, total = [s.strip() for s in out.split(",")]
            self._gpu_cache = {"name": name, "percent": float(util), "temp": float(temp),
                               "mem_used_mb": float(used), "mem_total_mb": float(total)}
        except Exception:
            self._gpu_cache = None
        self._gpu_t = time.time()
        return self._gpu_cache

    def _processes(self):
        if time.time() - self._proc_t < 3:
            return self._proc_cache
        procs = None
        if procs_fast.AVAILABLE and not getattr(self, "_fast_broken", False):
            try:   # one system call (~10 ms) instead of opening every process one by one (over 1 s)
                procs = procs_fast.snapshot(self._ncpu, psutil.virtual_memory().total)
                procs = [p for p in procs if p["name"] not in ("System Idle Process", "Idle")]
            except Exception:
                self._fast_broken = True
                procs = None
        if procs is None:
            procs = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
                info = p.info
                if info["name"] in ("System Idle Process", "Idle"):
                    continue
                procs.append({"pid": info["pid"], "name": info["name"] or "?",
                              "cpu": round((info["cpu_percent"] or 0) / self._ncpu, 1),  # psutil: 100% = one core
                              "mem": round(info["memory_percent"] or 0, 1)})
        procs.sort(key=lambda x: x["cpu"], reverse=True)
        self._proc_mem = sorted(procs, key=lambda x: x["mem"], reverse=True)[:6]   # same pass, biggest memory users (System card)
        self._proc_cache, self._proc_t = procs[:6], time.time()
        return self._proc_cache

    def _disks(self):
        if time.time() - self._disk_t < 10:
            return self._disk_cache
        disks = []
        for part in psutil.disk_partitions(all=False):
            if part.fstype in SKIP_FS or "loop" in part.device:
                continue
            try:
                u = psutil.disk_usage(part.mountpoint)
            except (PermissionError, OSError):
                continue
            disks.append({"mount": part.mountpoint, "percent": u.percent,
                          "used_gb": round(u.used / 1e9, 1), "total_gb": round(u.total / 1e9, 1)})
        self._disk_cache, self._disk_t = disks[:4], time.time()
        return self._disk_cache

    def snapshot(self, want=None):
        """want: which optional groups to measure ("net", "gpu", "disks", "procs", "battery"); None = all. CPU and memory
        are always measured. psutil's network counters alone cost ~18 ms on Windows, so a page without a network card
        never pays for them."""
        now = time.time()
        up = down = 0
        if want is None or "net" in want:
            net = psutil.net_io_counters()
            dt = max(now - self._t, 1e-3)
            up = (net.bytes_sent - self._net.bytes_sent) / dt
            down = (net.bytes_recv - self._net.bytes_recv) / dt
            self._net, self._t = net, now

        per_core = psutil.cpu_percent(percpu=True)
        mem = psutil.virtual_memory()
        batt = psutil.sensors_battery() if (want is None or "battery" in want) and hasattr(psutil, "sensors_battery") else None
        try:
            freq = psutil.cpu_freq()       # missing on some macOS builds, and it can fail on virtual machines
        except (AttributeError, OSError, NotImplementedError):
            freq = None

        return {
            "ts": now,
            "host": platform.node(),
            "os": _os_name(),
            "cpu": {"percent": round(sum(per_core) / max(len(per_core), 1), 1),
                    "cores": per_core,
                    "freq_mhz": round(freq.current) if freq else None},
            "ram": {"percent": mem.percent, "used_gb": round(mem.used / 1e9, 1),
                    "total_gb": round(mem.total / 1e9, 1)},
            "net": {"up_bps": round(up), "down_bps": round(down)},
            "disks": self._disks() if want is None or "disks" in want else [],
            "gpu": self._gpu() if want is None or "gpu" in want else None,
            "battery": {"percent": batt.percent, "plugged": batt.power_plugged} if batt else None,
            "processes": self._processes() if want is None or "procs" in want else [],
            "processes_mem": self._proc_mem if want is None or "procs" in want else [],
            "uptime_s": round(now - psutil.boot_time()),
        }
