"""Background render jobs: detached processes with JSON state files,
polling, cancellation and crash-safe recovery.

Job state lives in <project>/.vibestudio/jobs/<id>.json:
    {id, pid, command, status: queued|running|done|failed|cancelled,
     created_at, started_at, finished_at, progress, stages_total,
     stages_done, output, error, log}
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from vibestudio.core.errors import InputError, ProjectError
from vibestudio.core.logs import get_logger
from vibestudio.core.platforms import pid_alive, terminate_pid, spawn_detached
from vibestudio.core.utils import atomic_write_json, load_json, unique_path

log = get_logger("vibestudio.jobs")


def jobs_dir(project) -> Path:
    d = project.workdir() / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_job(project, command: list[str], job_id: str | None = None) -> dict:
    d = jobs_dir(project)
    jid = job_id or f"job_{time.strftime('%Y%m%d_%H%M%S')}"
    f = d / f"{jid}.json"
    if f.exists():
        f = unique_path(f)
        jid = f.stem
    job = {
        "id": jid,
        "pid": None,
        "command": command,
        "status": "queued",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "started_at": None,
        "finished_at": None,
        "progress": 0.0,
        "stages_total": 0,
        "stages_done": 0,
        "output": None,
        "error": None,
        "log": str(d / f"{jid}.log"),
        "cancel_requested": False,
    }
    atomic_write_json(f, job)
    return job


def job_file(project, job_id: str) -> Path:
    f = jobs_dir(project) / f"{job_id}.json"
    if not f.is_file():
        raise InputError(f"Unknown job {job_id!r}",
                         hint="Run `vibe jobs list` to see job ids.")
    return f


def read_job(project, job_id: str) -> dict:
    return load_json(job_file(project, job_id))


def update_job(project, job_id: str, **fields) -> None:
    f = job_file(project, job_id)
    data = load_json(f)
    data.update(fields)
    atomic_write_json(f, data)


def start_job(project, job: dict) -> dict:
    """Spawn the detached worker process for a queued job."""
    import sys
    cmd = [sys.executable, "-m", "vibestudio.cli.main",
           "--internal-run-job", job["id"]]
    log_path = Path(job["log"])
    pid = spawn_detached(cmd, log_path, Path.cwd())
    job["pid"] = pid
    job["status"] = "running"
    job["started_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    update_job(project, job["id"], pid=pid, status="running",
               started_at=job["started_at"])
    return job


def request_cancel(project, job_id: str) -> dict:
    job = read_job(project, job_id)
    if job["status"] in ("done", "failed", "cancelled"):
        return job
    update_job(project, job_id, cancel_requested=True)
    # No SIGTERM here: the worker polls the flag between stages and records
    # status="cancelled" itself (a hard kill would lose the state transition).
    return read_job(project, job_id)


def refresh_status(project, job_id: str) -> dict:
    """Reconcile stored status with the real process state."""
    job = read_job(project, job_id)
    if job["status"] in ("done", "failed", "cancelled"):
        return job
    pid = job.get("pid")
    if pid and pid_alive(int(pid)):
        return job
    # process ended without updating state (crash or hard kill)
    log_path = Path(job["log"])
    tail = log_path.read_text(errors="replace")[-500:] if log_path.is_file() else ""
    if job.get("cancel_requested"):
        update_job(project, job_id, status="cancelled",
                   finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    elif job.get("output") and Path(job["output"]).is_file():
        update_job(project, job_id, status="done",
                   finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    else:
        update_job(project, job_id, status="failed", error="worker died",
                   error_detail=tail, finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    return read_job(project, job_id)


def list_jobs(project) -> list[dict]:
    out = []
    for f in sorted(jobs_dir(project).glob("job_*.json")):
        if f.name.endswith(".payload.json"):
            continue
        try:
            data = load_json(f)
            out.append(data)
        except Exception as e:
            log.debug("skipping unreadable job %s: %s", f.name, e)
    return out


def make_cancel_check(project, job_id: str):
    """Returns a closure the worker calls between frames/stages: re-reads the
    job file so an external `vibe jobs cancel` takes effect."""
    f = job_file(project, job_id)
    def check() -> bool:
        try:
            data = load_json(f)
            return bool(data.get("cancel_requested"))
        except Exception:
            return False
    return check
