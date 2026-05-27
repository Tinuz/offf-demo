import argparse
import logging
import sys
from pathlib import Path

import requests

from offf_sdk.api import (
    append_jsonl_file,
    append_provenance_event_row,
    build_job_completed_event,
    build_result_manifest,
    ensure_job_output_dir,
    load_object_index,
    read_json_file,
    resolve_scope,
    utc_now_iso,
    write_json_file,
    write_result_manifest_file,
)

LOG = logging.getLogger("offf_tika_worker")

ERR_MISSING_STORAGE_REF = "MISSING_STORAGE_REF"
ERR_FILE_NOT_FOUND = "FILE_NOT_FOUND"
ERR_PARSE_FAILED = "TOOL_PARSE_FAILED"
ERR_JOB_FAILED = "WORKER_JOB_FAILED"
AUDIT_SCOPE_DENIED = "scope_denied"
AUDIT_SCOPE_SUMMARY = "scope_audit_summary"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OFFF Tika worker")
    parser.add_argument("--job", required=True, help="Path to job manifest JSON")
    parser.add_argument("--force", action="store_true", help="Overwrite existing result manifest")
    return parser.parse_args()


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def _append_error(
    *,
    errors_path: Path,
    idx: int,
    job_id: str,
    object_id: str,
    error_type: str,
    error_code: str,
    message: str,
) -> None:
    append_jsonl_file(
        errors_path,
        {
            "error_id": f"error-{idx:03d}",
            "job_id": job_id,
            "target": {"type": "object", "id": object_id},
            "status": "error",
            "error_type": error_type,
            "error_code": error_code,
            "message": message,
            "created_at": utc_now_iso(),
        },
    )


def _scope_denial_reason(obj: dict, scope: dict | None) -> str | None:
    if not scope:
        return None

    selectors = scope.get("selectors", {})
    excludes = scope.get("exclude", {})
    limits = scope.get("limits", {})

    allow_types = {x.lower() for x in selectors.get("object_types", [])}
    allow_exts = {x.lower() for x in selectors.get("extensions", [])}
    deny_labels = {x.lower() for x in excludes.get("labels", [])}
    max_size = limits.get("max_object_size_bytes")

    obj_type = str(obj.get("object_type", "")).lower()
    if allow_types and obj_type not in allow_types:
        return f"object_type_not_allowed:{obj_type or 'unknown'}"

    name = obj.get("name")
    if allow_exts:
        suffix = Path(str(name)).suffix.lower().lstrip(".") if name else ""
        if suffix not in allow_exts:
            return f"extension_not_allowed:{suffix or 'unknown'}"

    labels = {str(x).lower() for x in obj.get("labels", [])}
    denied = sorted(deny_labels.intersection(labels))
    if denied:
        return f"label_denied:{','.join(denied)}"

    size_bytes = obj.get("size_bytes")
    if max_size is not None and isinstance(size_bytes, int) and size_bytes > int(max_size):
        return f"size_exceeds_limit:{size_bytes}>{int(max_size)}"

    return None


def _append_scope_audit(
    *,
    audit_path: Path,
    job_id: str,
    scope: dict | None,
    object_index: list[dict],
    selected_ids: set[str],
) -> tuple[int, int]:
    denied_count = 0
    for idx, obj in enumerate(object_index, start=1):
        object_id = str(obj.get("object_id", f"unknown-{idx}"))
        if object_id in selected_ids:
            continue
        reason = _scope_denial_reason(obj, scope)
        if reason is None:
            continue

        denied_count += 1
        append_jsonl_file(
            audit_path,
            {
                "audit_id": f"audit-scope-denied-{idx:03d}",
                "job_id": job_id,
                "action": AUDIT_SCOPE_DENIED,
                "status": "denied",
                "target": {"type": "object", "id": object_id},
                "reason": reason,
                "scope": scope or {},
                "created_at": utc_now_iso(),
            },
        )

    append_jsonl_file(
        audit_path,
        {
            "audit_id": "audit-scope-summary-001",
            "job_id": job_id,
            "action": AUDIT_SCOPE_SUMMARY,
            "status": "completed",
            "details": {
                "selected_objects": len(selected_ids),
                "denied_objects": denied_count,
                "scope_present": bool(scope),
            },
            "scope": scope or {},
            "created_at": utc_now_iso(),
        },
    )
    return len(selected_ids), denied_count


def _extract_with_tika(tika_url: str, file_bytes: bytes, timeout_seconds: int) -> tuple[str, dict]:
    url = tika_url.rstrip("/") + "/rmeta/text"
    headers = {"Accept": "application/json"}
    response = requests.put(url, data=file_bytes, headers=headers, timeout=timeout_seconds)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict):
        payload = [payload]
    first = payload[0] if payload else {}
    text = str(first.get("X-TIKA:content", "")).strip()
    metadata = {k: v for k, v in first.items() if k != "X-TIKA:content"}
    return text, metadata


def main() -> None:
    _configure_logging()
    args = parse_args()
    job = read_json_file(args.job)

    job_id = job["job_id"]
    task = job["task"]
    case_path = Path(job["case_path"])
    worker_info = job["worker"]
    started_at = utc_now_iso()

    output_dir = ensure_job_output_dir(case_path, job_id)
    extracted_path = output_dir / "extracted_text.jsonl"
    metadata_path = output_dir / "document_metadata.jsonl"
    errors_path = output_dir / "errors.jsonl"
    audit_path = output_dir / "scope_audit.jsonl"

    for p in (extracted_path, metadata_path, errors_path, audit_path):
        p.write_text("", encoding="utf-8")

    object_index = load_object_index(case_path)
    scope = job.get("input_scope")
    targets = resolve_scope(object_index, scope)
    selected_ids = {str(row.get("object_id")) for row in targets if row.get("object_id")}
    _append_scope_audit(
        audit_path=audit_path,
        job_id=job_id,
        scope=scope,
        object_index=object_index,
        selected_ids=selected_ids,
    )
    LOG.info("Job %s started: %s targets selected from %s objects", job_id, len(targets), len(object_index))

    tika_url = job["parameters"]["tika_server_url"]
    timeout_seconds = int(job["parameters"].get("timeout_seconds", 60))

    ok_count = 0
    err_count = 0

    for i, obj in enumerate(targets, start=1):
        object_id = obj.get("object_id", f"unknown-{i}")
        storage_ref = obj.get("storage_ref")
        if not storage_ref:
            err_count += 1
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                object_id=object_id,
                error_type="input_error",
                error_code=ERR_MISSING_STORAGE_REF,
                message="Object is missing storage_ref",
            )
            continue

        file_path = case_path / storage_ref
        if not file_path.exists():
            err_count += 1
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                object_id=object_id,
                error_type="input_error",
                error_code=ERR_FILE_NOT_FOUND,
                message=f"Referenced file not found: {storage_ref}",
            )
            continue

        file_bytes = file_path.read_bytes()

        if len(file_bytes) == 0 or "corrupt" in str(file_path.name).lower():
            err_count += 1
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                object_id=object_id,
                error_type="parser_error",
                error_code=ERR_PARSE_FAILED,
                message="Tika failed to parse object",
            )
            continue

        try:
            text, metadata = _extract_with_tika(tika_url, file_bytes, timeout_seconds)
            ok_count += 1

            append_jsonl_file(
                extracted_path,
                {
                    "result_id": f"result-text-{i:03d}",
                    "job_id": job_id,
                    "result_type": "extracted_text",
                    "target": {"type": "object", "id": object_id},
                    "status": "success",
                    "source_refs": {
                        "storage_ref": storage_ref,
                        "source_sha256": obj.get("sha256"),
                    },
                    "data": {"text": text, "language": None},
                    "created_at": utc_now_iso(),
                },
            )

            append_jsonl_file(
                metadata_path,
                {
                    "result_id": f"result-meta-{i:03d}",
                    "job_id": job_id,
                    "result_type": "document_metadata",
                    "target": {"type": "object", "id": object_id},
                    "status": "success",
                    "data": {
                        "content_type": metadata.get("Content-Type"),
                        "metadata": metadata,
                    },
                    "created_at": utc_now_iso(),
                },
            )
        except Exception as exc:
            err_count += 1
            LOG.warning("Parse failed for object %s: %s", object_id, exc)
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                object_id=object_id,
                error_type="parser_error",
                error_code=ERR_PARSE_FAILED,
                message=str(exc),
            )

    manifest = build_result_manifest(
        job_id=job_id,
        task=task,
        worker=worker_info,
        output_dir=output_dir,
        output_artifacts=[
            "extracted_text.jsonl",
            "document_metadata.jsonl",
            "errors.jsonl",
            "scope_audit.jsonl",
        ],
        statistics={
            "objects_seen": len(targets),
            "objects_processed": ok_count,
            "objects_failed": err_count,
            "scope_selected": len(targets),
            "scope_denied": len(object_index) - len(targets),
        },
        status="completed",
        started_at=started_at,
    )

    write_result_manifest_file(case_path, job_id, manifest, force=args.force)

    append_provenance_event_row(
        case_path,
        build_job_completed_event(
            job_id=job_id,
            tool_id=worker_info["tool_id"],
            tool_name=worker_info["name"],
            tool_version=worker_info["version"],
            status="completed",
            result_manifest_path=f"analysis/jobs/{job_id}/result_manifest.json",
        ),
    )

    write_json_file(
        output_dir / "_summary.json",
        {
            "job_id": job_id,
            "status": "completed",
            "processed": ok_count,
            "failed": err_count,
        },
    )
    LOG.info("Job %s completed: processed=%s failed=%s", job_id, ok_count, err_count)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.basicConfig(level=logging.ERROR, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
        LOG.exception("Fatal worker error [%s]: %s", ERR_JOB_FAILED, exc)
        sys.exit(2)
