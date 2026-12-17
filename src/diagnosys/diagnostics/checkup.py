"""Instant, plain-language PC checkup.

Unlike baseline anomaly detection, a checkup needs no history. Its limits are
simple rules of thumb about the current moment, not universal health verdicts.
"""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

ACT, WATCH, OK = "act", "watch", "ok"
_GIB = 1024 ** 3
_IGNORED_PROCESSES = {"system idle process", "idle", "memcompression", "memory compression"}


@dataclass(frozen=True)
class AppUsage:
    """Resource use of every process that shares one program name."""

    name: str
    processes: int
    cpu_percent: float  # share of the whole machine, 0-100
    memory_bytes: int


@dataclass(frozen=True)
class CheckupFacts:
    cpu_percent: float | None = None
    memory_total: int | None = None
    memory_available: int | None = None
    disk_total: int | None = None
    disk_free: int | None = None
    disk_name: str = "system drive"
    uptime_seconds: float | None = None
    apps: tuple[AppUsage, ...] = ()


@dataclass(frozen=True)
class Finding:
    level: str
    title: str
    detail: str
    action: str | None = None  # "tasks", "storage" or "startup"


@dataclass(frozen=True)
class Checkup:
    headline: str
    level: str
    findings: tuple[Finding, ...]
    apps: tuple[AppUsage, ...] = field(default=())


def _size(byte_count: float) -> str:
    if byte_count >= _GIB:
        return f"{byte_count / _GIB:.1f} GB"
    return f"{byte_count / 1024 ** 2:.0f} MB"


def _storage_finding(facts: CheckupFacts) -> Finding | None:
    if not facts.disk_total or facts.disk_free is None:
        return None
    share = facts.disk_free / facts.disk_total
    summary = f"{_size(facts.disk_free)} free of {_size(facts.disk_total)} on {facts.disk_name}."
    if share < 0.10:
        return Finding(ACT, "Your drive is almost full",
                       f"{summary} Updates can fail and apps can slow down. Remove large files or apps you no longer use.", "storage")
    if share < 0.20:
        return Finding(WATCH, "Your drive is getting full", f"{summary} Worth clearing out before it becomes a problem.", "storage")
    return Finding(OK, "Plenty of storage space", summary)


def _memory_finding(facts: CheckupFacts) -> Finding | None:
    if not facts.memory_total or facts.memory_available is None:
        return None
    share = facts.memory_available / facts.memory_total
    summary = f"{_size(facts.memory_available)} of {_size(facts.memory_total)} is still available."
    biggest = max(facts.apps, key=lambda app: app.memory_bytes, default=None)
    culprit = f" {biggest.name} is the biggest user at about {_size(biggest.memory_bytes)}." if biggest else ""
    if share < 0.10:
        return Finding(ACT, "You are running out of memory",
                       f"{summary}{culprit} Closing apps you are not using should help right away.", "tasks")
    if share < 0.20:
        return Finding(WATCH, "Memory is getting tight", f"{summary}{culprit}", "tasks")
    return Finding(OK, "Memory looks comfortable", summary)


def _cpu_finding(facts: CheckupFacts) -> Finding | None:
    if facts.cpu_percent is None:
        return None
    busiest = max(facts.apps, key=lambda app: app.cpu_percent, default=None)
    if busiest and busiest.cpu_percent >= 25:
        level = ACT if facts.cpu_percent >= 85 else WATCH
        return Finding(level, f"{busiest.name} is working your processor hard",
                       f"It is using about {busiest.cpu_percent:.0f}% of the processor right now. "
                       "If you did not expect that, save your work and close it.", "tasks")
    if facts.cpu_percent >= 85:
        return Finding(ACT, "Your processor is maxed out",
                       f"It is {facts.cpu_percent:.0f}% busy, spread across several programs.", "tasks")
    if facts.cpu_percent >= 60:
        return Finding(WATCH, "Your processor is fairly busy", f"It is {facts.cpu_percent:.0f}% busy right now.", "tasks")
    return Finding(OK, "Processor is not under strain", f"{facts.cpu_percent:.0f}% busy during the check.")


def _uptime_finding(facts: CheckupFacts) -> Finding | None:
    if not facts.uptime_seconds:
        return None
    days = int(facts.uptime_seconds // 86400)
    if days >= 7:
        return Finding(WATCH, f"Not restarted for {days} days",
                       "A restart is a quick way to clear stuck programs and finish pending updates. "
                       "On Windows, choose Restart: Shut down may not fully reset it.", "startup")
    return None


def evaluate(facts: CheckupFacts) -> Checkup:
    findings = [
        item for item in (
            _storage_finding(facts), _memory_finding(facts), _cpu_finding(facts), _uptime_finding(facts)
        ) if item
    ]
    order = {ACT: 0, WATCH: 1, OK: 2}
    findings.sort(key=lambda item: order[item.level])
    urgent = sum(item.level == ACT for item in findings)
    minor = sum(item.level == WATCH for item in findings)
    if urgent:
        headline, level = (f"{urgent} thing{'s' if urgent > 1 else ''} to fix now", ACT)
    elif minor:
        headline, level = (f"{minor} thing{'s' if minor > 1 else ''} worth a look", WATCH)
    elif findings:
        headline, level = ("Nothing stands out right now", OK)
    else:
        headline, level = ("The checkup could not read this device", WATCH)
    top = sorted(facts.apps, key=lambda app: (app.memory_bytes, app.cpu_percent), reverse=True)[:5]
    return Checkup(headline, level, tuple(findings), tuple(top))


def _app_name(raw: str) -> str:
    return raw[:-4] if raw.lower().endswith(".exe") else raw


def _collect_apps(sample_seconds: float) -> tuple[AppUsage, ...]:
    handles = []
    for process in psutil.process_iter():
        try:
            if process.pid in (0, os.getpid()):
                continue
            process.cpu_percent(None)  # first call only starts the measurement
            handles.append(process)
        except psutil.Error:
            continue
    time.sleep(sample_seconds)
    cores = psutil.cpu_count() or 1
    totals: dict[str, list[float]] = {}
    for process in handles:
        try:
            name = process.name()
            if not name or name.lower() in _IGNORED_PROCESSES:
                continue
            cpu = process.cpu_percent(None) / cores
            memory = process.memory_info().rss
        except psutil.Error:
            continue
        entry = totals.setdefault(_app_name(name), [0, 0.0, 0])
        entry[0] += 1
        entry[1] += cpu
        entry[2] += memory
    return tuple(AppUsage(name, int(count), min(cpu, 100.0), int(memory)) for name, (count, cpu, memory) in totals.items())


def gather(sample_seconds: float = 1.0) -> CheckupFacts:
    """Read the current state of this device. Blocks for about `sample_seconds`."""
    values: dict[str, object] = {}
    psutil.cpu_percent(None)
    try:
        values["apps"] = _collect_apps(sample_seconds)
        values["cpu_percent"] = psutil.cpu_percent(None)
    except (psutil.Error, OSError):
        pass
    try:
        memory = psutil.virtual_memory()
        values["memory_total"], values["memory_available"] = memory.total, memory.available
    except (psutil.Error, OSError):
        pass
    try:
        windows = platform.system() == "Windows"
        root = os.environ.get("SystemDrive", "C:") + "\\" if windows else str(Path.home().anchor)
        usage = psutil.disk_usage(root)
        values["disk_total"], values["disk_free"] = usage.total, usage.free
        values["disk_name"] = root.rstrip("\\") if windows else "the system drive"
    except (psutil.Error, OSError):
        pass
    try:
        values["uptime_seconds"] = max(0.0, time.time() - psutil.boot_time())
    except (psutil.Error, OSError):
        pass
    return CheckupFacts(**values)


def run_checkup() -> Checkup:
    return evaluate(gather())


def as_text(checkup: Checkup) -> str:
    """A short summary a user can paste to whoever helps them with their PC."""
    labels = {ACT: "Fix now", WATCH: "Worth a look", OK: "OK"}
    lines = [f"Diagnosys checkup: {checkup.headline}", ""]
    lines += [f"[{labels[item.level]}] {item.title}. {item.detail}" for item in checkup.findings]
    if checkup.apps:
        lines += ["", "Using the most memory:"]
        lines += [f"- {app.name}: {_size(app.memory_bytes)}, CPU {app.cpu_percent:.0f}%" for app in checkup.apps]
    return "\n".join(lines)
