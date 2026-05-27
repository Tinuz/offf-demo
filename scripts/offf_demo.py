#!/usr/bin/env python3
"""OFFF demo CLI for capability-first proofability checks.

Commands:
- verify-case
- verify-analysis
- lineage
- provenance
- report
- tamper
- tamper-scenario
- lineage-report
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SDK_PATH = ROOT / "sdk" / "python"
if str(SDK_PATH) not in sys.path:
    sys.path.insert(0, str(SDK_PATH))

try:
    from offf_sdk.api import read_json_file, read_jsonl_file, utc_now_iso, write_json_file
except ModuleNotFoundError as exc:
    if exc.name != "pyarrow":
        raise
    api_path = SDK_PATH / "offf_sdk" / "api.py"
    spec = importlib.util.spec_from_file_location("offf_sdk_api", api_path)
    if spec is None or spec.loader is None:
        raise
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read_json_file = module.read_json_file
    read_jsonl_file = module.read_jsonl_file
    utc_now_iso = module.utc_now_iso
    write_json_file = module.write_json_file


@dataclass
class CheckResult:
    ok: bool
    issues: list[str]


def _normalize_sha256(value: str | None) -> str | None:
    if not value:
        return value
    if value.startswith("sha256:"):
        return value.split(":", 1)[1]
    return value


def _load_object_index(case_path: Path) -> list[dict[str, Any]]:
    object_index_path = case_path / "indexes" / "objects" / "object_index.jsonl"
    return read_jsonl_file(object_index_path)


def _load_provenance(case_path: Path) -> list[dict[str, Any]]:
    provenance_path = case_path / "provenance" / "chain_of_custody.jsonl"
    if not provenance_path.exists():
        return []
    return read_jsonl_file(provenance_path)


def _load_object_graph(case_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    objects = _load_object_index(case_path)
    edges_path = case_path / "indexes" / "objects" / "object_edges.jsonl"
    derivations_path = case_path / "indexes" / "objects" / "derivations.jsonl"
    edges = read_jsonl_file(edges_path) if edges_path.exists() else []
    derivations = read_jsonl_file(derivations_path) if derivations_path.exists() else []
    return objects, edges, derivations


def _build_parent_map(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    parent_of: dict[str, list[str]] = {}
    for edge in edges:
        parent = edge.get("parent_object_id")
        child = edge.get("child_object_id")
        if parent and child:
            parent_of.setdefault(str(child), []).append(str(parent))
    return parent_of


def _build_lineage_path(object_id: str, parent_of: dict[str, list[str]]) -> list[str]:
    path = [object_id]
    visited = {object_id}
    current = object_id
    while True:
        parents = parent_of.get(current, [])
        if not parents:
            break
        current = parents[0]
        if current in visited:
            break
        visited.add(current)
        path.append(current)
    path.reverse()
    return path


def export_lineage_report(case_path: Path, output_path: Path | None = None) -> CheckResult:
    issues: list[str] = []
    objects, edges, derivations = _load_object_graph(case_path)
    object_map = {str(o.get("object_id")): o for o in objects if o.get("object_id")}
    parent_of = _build_parent_map(edges)

    child_ids = {str(edge.get("child_object_id")) for edge in edges if edge.get("child_object_id")}
    parent_ids = {str(edge.get("parent_object_id")) for edge in edges if edge.get("parent_object_id")}
    roots = sorted([object_id for object_id in object_map if object_id not in child_ids])
    leaves = sorted([object_id for object_id in object_map if object_id not in parent_ids])

    lineage_paths = [
        {
            "leaf_object_id": leaf_id,
            "path": _build_lineage_path(leaf_id, parent_of),
        }
        for leaf_id in leaves
    ]

    report = {
        "case_id": read_json_file(case_path / "manifest.json").get("container_id", case_path.name),
        "generated_at": utc_now_iso(),
        "object_count": len(objects),
        "edge_count": len(edges),
        "derivation_count": len(derivations),
        "root_objects": roots,
        "leaf_objects": leaves,
        "objects": [
            {
                "object_id": obj.get("object_id"),
                "object_type": obj.get("object_type"),
                "name": obj.get("name"),
                "logical_path": obj.get("logical_path"),
                "labels": obj.get("labels", []),
                "source_layer": obj.get("source_layer"),
                "created_by_job_id": obj.get("created_by_job_id"),
            }
            for obj in objects
        ],
        "edges": edges,
        "derivations": derivations,
        "lineage_paths": lineage_paths,
    }

    try:
        from datetime import datetime, timezone

        report["generated_at"] = datetime.now(timezone.utc).isoformat()
    except Exception:
        report["generated_at"] = utc_now_iso()

    if output_path is None:
        output_path = case_path / "reports" / "lineage_report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_json_file(output_path, report)

    print(f"lineage report exported: {output_path}")
    print(f"  roots={len(roots)} leaves={len(leaves)} objects={len(objects)}")

    return CheckResult(ok=len(issues) == 0, issues=issues)


def verify_case(case_path: Path) -> CheckResult:
    issues: list[str] = []
    objects = _load_object_index(case_path)

    if not objects:
        issues.append("object_index is empty")

    for obj in objects:
        object_id = obj.get("object_id", "<unknown>")
        storage_ref = obj.get("storage_ref")
        expected_hash = _normalize_sha256(obj.get("sha256"))
        if not storage_ref:
            continue

        object_path = case_path / storage_ref
        if not object_path.exists():
            issues.append(f"missing file for {object_id}: {storage_ref}")
            continue

        if expected_hash:
            h = hashlib.sha256()
            h.update(object_path.read_bytes())
            actual_hash = h.hexdigest()
            if actual_hash != expected_hash:
                issues.append(f"hash mismatch for {object_id}: {actual_hash} != {expected_hash}")

    return CheckResult(ok=len(issues) == 0, issues=issues)


def verify_analysis(case_path: Path) -> CheckResult:
    issues: list[str] = []
    jobs_root = case_path / "analysis" / "jobs"
    if not jobs_root.exists():
        return CheckResult(ok=False, issues=["analysis/jobs folder is missing"])

    job_dirs = sorted([p for p in jobs_root.iterdir() if p.is_dir()])
    if not job_dirs:
        return CheckResult(ok=False, issues=["no analysis job outputs found"])

    provenance_events = _load_provenance(case_path)
    completed_jobs = {
        ev.get("details", {}).get("job_id")
        for ev in provenance_events
        if ev.get("event_type") in ("job_completed", "job_completed_with_errors")
        or ev.get("action") in ("analysis_job_completed", "analysis_job_completed_with_errors")
    }

    for job_dir in job_dirs:
        result_manifest_path = job_dir / "result_manifest.json"
        if not result_manifest_path.exists():
            issues.append(f"missing result manifest for job {job_dir.name}")
            continue

        manifest = read_json_file(result_manifest_path)
        if manifest.get("job_id") != job_dir.name:
            issues.append(
                f"job id mismatch in result manifest: {manifest.get('job_id')} != {job_dir.name}"
            )

        artifacts = manifest.get("artifacts", [])
        for artifact in artifacts:
            rel = artifact.get("path")
            expected_hash = _normalize_sha256(artifact.get("sha256"))
            if not rel:
                issues.append(f"job {job_dir.name}: artifact without path")
                continue

            artifact_path = case_path / rel
            if not artifact_path.exists():
                issues.append(f"job {job_dir.name}: missing artifact {rel}")
                continue

            if expected_hash:
                h = hashlib.sha256()
                h.update(artifact_path.read_bytes())
                actual_hash = h.hexdigest()
                if actual_hash != expected_hash:
                    issues.append(
                        f"job {job_dir.name}: hash mismatch for {rel}: {actual_hash} != {expected_hash}"
                    )

        if job_dir.name not in completed_jobs:
            issues.append(f"job {job_dir.name}: no completion event in provenance chain")

    return CheckResult(ok=len(issues) == 0, issues=issues)


def show_lineage(case_path: Path, object_id: str) -> CheckResult:
    issues: list[str] = []
    objects = _load_object_index(case_path)
    object_map = {o.get("object_id"): o for o in objects}

    edges_path = case_path / "indexes" / "objects" / "object_edges.jsonl"
    derivations_path = case_path / "indexes" / "objects" / "derivations.jsonl"

    edges = read_jsonl_file(edges_path) if edges_path.exists() else []
    derivations = read_jsonl_file(derivations_path) if derivations_path.exists() else []

    if object_id not in object_map:
        issues.append(f"object_id not found: {object_id}")
        return CheckResult(ok=False, issues=issues)

    parent_of: dict[str, list[str]] = {}
    for edge in edges:
        parent = edge.get("parent_object_id")
        child = edge.get("child_object_id")
        if parent and child:
            parent_of.setdefault(child, []).append(parent)

    print(f"lineage for {object_id}")
    current = object_id
    visited: set[str] = set()
    depth = 0
    while True:
        if current in visited:
            issues.append(f"cycle detected at {current}")
            break
        visited.add(current)
        print(f"  depth={depth} object={current}")
        parents = parent_of.get(current, [])
        if not parents:
            break
        if len(parents) > 1:
            issues.append(f"multiple parents for {current}: {parents}")
        current = parents[0]
        depth += 1

    object_derivations = [
        d
        for d in derivations
        if d.get("source_object_id") == object_id or d.get("derived_object_id") == object_id
    ]
    if object_derivations:
        print("derivations:")
        for d in object_derivations:
            print(
                "  "
                + json.dumps(
                    {
                        "source": d.get("source_object_id"),
                        "derived": d.get("derived_object_id"),
                        "operation": d.get("operation"),
                    },
                    ensure_ascii=True,
                )
            )

    return CheckResult(ok=len(issues) == 0, issues=issues)


def show_provenance(case_path: Path) -> CheckResult:
    issues: list[str] = []
    events = _load_provenance(case_path)
    if not events:
        issues.append("no provenance events found")
        return CheckResult(ok=False, issues=issues)

    events_sorted = sorted(events, key=lambda e: e.get("timestamp", ""))
    print("provenance timeline")
    for ev in events_sorted:
        event_type = ev.get("event_type") or ev.get("action")
        timestamp = ev.get("timestamp")
        details = ev.get("details", {})
        job_id = details.get("job_id", "-")
        print(f"  {timestamp} | {event_type} | job={job_id}")

    return CheckResult(ok=True, issues=[])


def report(case_path: Path) -> CheckResult:
    issues: list[str] = []
    case_check = verify_case(case_path)
    analysis_check = verify_analysis(case_path)

    objects = _load_object_index(case_path)
    events = _load_provenance(case_path)
    jobs_root = case_path / "analysis" / "jobs"
    job_count = len([p for p in jobs_root.iterdir() if p.is_dir()]) if jobs_root.exists() else 0

    print("OFFF demo report")
    print(f"  objects: {len(objects)}")
    print(f"  jobs: {job_count}")
    print(f"  provenance_events: {len(events)}")
    print(f"  verify_case: {'ok' if case_check.ok else 'failed'}")
    print(f"  verify_analysis: {'ok' if analysis_check.ok else 'failed'}")

    if not case_check.ok:
        issues.extend(case_check.issues)
    if not analysis_check.ok:
        issues.extend(analysis_check.issues)

    return CheckResult(ok=len(issues) == 0, issues=issues)


def tamper(case_path: Path, target: str, job_id: str | None) -> CheckResult:
    issues: list[str] = []

    if target == "evidence":
        candidates = sorted((case_path / "evidence_files").glob("**/*.txt"))
        if not candidates:
            return CheckResult(ok=False, issues=["no evidence txt files found to tamper with"])
        target_file = candidates[0]
    else:
        if not job_id:
            return CheckResult(ok=False, issues=["--job-id is required for analysis tamper"]) 
        target_file = case_path / "analysis" / "jobs" / job_id / "result_manifest.json"
        if not target_file.exists():
            return CheckResult(ok=False, issues=[f"analysis target not found: {target_file}"])

    payload = "\nTAMPER_DEMO_MARKER\n"
    target_file.write_text(target_file.read_text(encoding="utf-8") + payload, encoding="utf-8")
    print(f"tampered: {target_file}")

    audit_path = case_path / "audit" / "tamper_events.json"
    history = []
    if audit_path.exists():
        history = read_json_file(audit_path)
        if not isinstance(history, list):
            history = []
    history.append({"target": str(target_file.relative_to(case_path)), "mode": target})
    write_json_file(audit_path, history)

    return CheckResult(ok=True, issues=[])


def tamper_scenario(case_path: Path, target: str, job_id: str | None) -> CheckResult:
    scenario_root = case_path.parent / f"{case_path.name}.tamper-scenario"
    if scenario_root.exists():
        shutil.rmtree(scenario_root)
    shutil.copytree(case_path, scenario_root)

    baseline_case = verify_case(scenario_root)
    baseline_analysis = verify_analysis(scenario_root)

    tamper_result = tamper(scenario_root, target, job_id)
    if not tamper_result.ok:
        return tamper_result

    post_case = verify_case(scenario_root)
    post_analysis = verify_analysis(scenario_root)

    print("tamper scenario baseline")
    print(f"  verify_case: {'ok' if baseline_case.ok else 'failed'}")
    print(f"  verify_analysis: {'ok' if baseline_analysis.ok else 'failed'}")
    print("tamper scenario after mutation")
    print(f"  verify_case: {'ok' if post_case.ok else 'failed'}")
    print(f"  verify_analysis: {'ok' if post_analysis.ok else 'failed'}")

    expected_case_failure = target == "evidence"
    expected_analysis_failure = target == "analysis"

    issues: list[str] = []
    if expected_case_failure and post_case.ok:
        issues.append("tamper did not break verify_case as expected")
    if expected_analysis_failure and post_analysis.ok:
        issues.append("tamper did not break verify_analysis as expected")
    if not expected_case_failure and not baseline_case.ok:
        issues.append("baseline verify_case failed unexpectedly")
    if not expected_analysis_failure and not baseline_analysis.ok:
        issues.append("baseline verify_analysis failed unexpectedly")

    shutil.rmtree(scenario_root, ignore_errors=True)
    return CheckResult(ok=len(issues) == 0, issues=issues)


def _emit_result(result: CheckResult) -> int:
    if result.ok:
        print("status: ok")
        return 0
    print("status: failed")
    for issue in result.issues:
        print(f"issue: {issue}")
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="OFFF demo helper CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_case = sub.add_parser("verify-case", help="Verify object files and hashes")
    p_case.add_argument("--case", dest="case_path", required=True)

    p_analysis = sub.add_parser("verify-analysis", help="Verify result manifests and artifacts")
    p_analysis.add_argument("--case", dest="case_path", required=True)

    p_lineage = sub.add_parser("lineage", help="Show object lineage chain")
    p_lineage.add_argument("--case", dest="case_path", required=True)
    p_lineage.add_argument("--object-id", required=True)

    p_provenance = sub.add_parser("provenance", help="Show provenance timeline")
    p_provenance.add_argument("--case", dest="case_path", required=True)

    p_report = sub.add_parser("report", help="Generate compact verification report")
    p_report.add_argument("--case", dest="case_path", required=True)

    p_lineage_report = sub.add_parser(
        "lineage-report", help="Export a machine-readable lineage graph report"
    )
    p_lineage_report.add_argument("--case", dest="case_path", required=True)
    p_lineage_report.add_argument(
        "--output",
        required=False,
        help="Path to write the report JSON (defaults to case/reports/lineage_report.json)",
    )

    p_tamper = sub.add_parser("tamper", help="Mutate a target to prove verification catches it")
    p_tamper.add_argument("--case", dest="case_path", required=True)
    p_tamper.add_argument("--target", choices=["evidence", "analysis"], required=True)
    p_tamper.add_argument("--job-id", required=False)

    p_tamper_scenario = sub.add_parser(
        "tamper-scenario", help="Run baseline verification, tamper a copy, then re-verify"
    )
    p_tamper_scenario.add_argument("--case", dest="case_path", required=True)
    p_tamper_scenario.add_argument("--target", choices=["evidence", "analysis"], required=True)
    p_tamper_scenario.add_argument("--job-id", required=False)

    args = parser.parse_args()
    case_path = Path(args.case_path)

    if args.command == "verify-case":
        return _emit_result(verify_case(case_path))
    if args.command == "verify-analysis":
        return _emit_result(verify_analysis(case_path))
    if args.command == "lineage":
        return _emit_result(show_lineage(case_path, args.object_id))
    if args.command == "provenance":
        return _emit_result(show_provenance(case_path))
    if args.command == "report":
        return _emit_result(report(case_path))
    if args.command == "lineage-report":
        output_path = Path(args.output) if getattr(args, "output", None) else None
        return _emit_result(export_lineage_report(case_path, output_path))
    if args.command == "tamper":
        return _emit_result(tamper(case_path, args.target, args.job_id))
    if args.command == "tamper-scenario":
        return _emit_result(tamper_scenario(case_path, args.target, args.job_id))

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
