"""Read-only, bounded synchronization of existing GitHub Actions reports."""
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO = "Ronnyvdb2000/refactor"
MAX_BYTES = 20 * 1024 * 1024
MAX_FILES = 200
PATTERNS = ("pipeline-control-*", "project-r2-source-preflight-*", "backtest-comparison-*", "research-r2-*",
            "project-r2-*")

def destination(name):
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts) or "\\" in name:
        return None
    if parts[-1] in ("pipeline_control.json", "pipeline_alerts.json", "project_r2_health.json",
                     "project_r2_source_preflight.json"):
        return parts[-1]
    if len(parts) >= 2 and parts[-2] == "backtest-reports" and re.fullmatch(r"[A-Za-z0-9_.-]+\.json", parts[-1]):
        return "backtest-reports/" + parts[-1]
    return None

def extract(payload):
    if len(payload) > MAX_BYTES:
        raise ValueError("archive too large")
    result = {}
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = archive.infolist()
        if len(entries) > 2000 or sum(e.file_size for e in entries) > MAX_BYTES:
            raise ValueError("archive expansion limit")
        for entry in entries:
            target = destination(entry.filename)
            if not target or entry.is_dir():
                continue
            if target in result or len(result) >= MAX_FILES:
                raise ValueError("duplicate or excessive reports")
            data = json.loads(archive.read(entry))
            if not isinstance(data, dict):
                raise ValueError("report must be an object")
            result[target] = data
    return result

def gh(*args):
    return subprocess.check_output(["gh", "api", *args], timeout=60)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            json.dump(data, stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def sync(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    from fnmatch import fnmatch
    artifacts = []
    for page in range(1, 4):
        rows = json.loads(gh(f"repos/{REPO}/actions/artifacts?per_page=100&page={page}"))["artifacts"]
        artifacts.extend(rows)
        if len(rows) < 100:
            break
    chosen = []
    counts = {}
    for item in sorted(artifacts, key=lambda a: a["created_at"], reverse=True):
        run = item.get("workflow_run") or {}
        repository_id = run.get("repository_id")
        if (item.get("expired") or run.get("head_branch") != "main"
                or type(repository_id) is not int or repository_id <= 0
                or run.get("head_repository_id") != repository_id):
            continue
        group = next((p for p in PATTERNS if fnmatch(item["name"], p)), None)
        if not group or counts.get(group, 0) >= (2 if group in PATTERNS[:2] else 8):
            continue
        if not 0 < item["size_in_bytes"] <= MAX_BYTES:
            continue
        counts[group] = counts.get(group, 0) + 1
        chosen.append(item)
    seen = set()
    errors = []
    sources = {}
    for item in chosen:
        try:
            reports = extract(gh(f"repos/{REPO}/actions/artifacts/{int(item['id'])}/zip"))
            for name, data in reports.items():
                if name in seen:
                    continue
                write_json(root / name, data)
                seen.add(name)
                sources[name] = {"artifact": item["name"], "created_at": item["created_at"],
                                 "run_id": item["workflow_run"]["id"],
                                 "source_sha": item["workflow_run"]["head_sha"]}
        except (ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
            errors.append({"artifact": item["name"], "error": type(exc).__name__})
    manifest = {"sources": sources, "errors": errors, "searched_artifacts": len(artifacts),
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "status": "partial" if errors else ("collected" if sources else "no_reports")}
    write_json(root / "dashboard_sync.json", manifest)
    return manifest

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results")
    args = parser.parse_args()
    report = sync(args.output)
    print(json.dumps(report, indent=2))
    if report['status'] != 'collected':
        print('::warning::Dashboardverzameling '+report['status']+'; zie dashboard_sync.json')
