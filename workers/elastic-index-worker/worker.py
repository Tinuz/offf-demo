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
    read_json_file,
    read_jsonl_file,
    utc_now_iso,
    write_json_file,
    write_result_manifest_file,
)

LOG = logging.getLogger("offf_elastic_index_worker")

ERR_INVALID_INPUT_ROW = "INVALID_INPUT_ROW"
ERR_INDEX_FAILED = "ELASTIC_INDEX_FAILED"
ERR_INDEX_SETUP_FAILED = "ELASTIC_INDEX_SETUP_FAILED"
ERR_JOB_FAILED = "WORKER_JOB_FAILED"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OFFF Elasticsearch index worker")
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
    error_type: str,
    error_code: str,
    message: str,
    object_id: str | None = None,
) -> None:
    row = {
        "error_id": f"error-{idx:03d}",
        "job_id": job_id,
        "status": "error",
        "error_type": error_type,
        "error_code": error_code,
        "message": message,
        "created_at": utc_now_iso(),
    }
    if object_id:
        row["target"] = {"type": "object", "id": object_id}
    append_jsonl_file(errors_path, row)


def _ensure_index(es_url: str, index_name: str) -> None:
    mapping = {
        "mappings": {
            "properties": {
                "case_id": {"type": "keyword"},
                "object_id": {"type": "keyword"},
                "job_id": {"type": "keyword"},
                "text": {"type": "text"},
                "source_sha256": {"type": "keyword"},
                "storage_ref": {"type": "keyword"},
                "created_at": {"type": "date"},
            }
        }
    }
    resp = requests.put(
        f"{es_url.rstrip('/')}/{index_name}",
        json=mapping,
        timeout=30,
    )
    if resp.status_code >= 300 and resp.status_code != 400:
        raise RuntimeError(f"failed to ensure index {index_name}: {resp.status_code} {resp.text}")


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
    report_path = output_dir / "index_report.json"
    errors_path = output_dir / "errors.jsonl"
    errors_path.write_text("", encoding="utf-8")

    source_job_id = job["input"]["source_job_id"]
    source_artifact = job["input"]["source_artifact"]
    source_path = case_path / "analysis" / "jobs" / source_job_id / source_artifact

    rows = read_jsonl_file(source_path)
    manifest = read_json_file(case_path / "manifest.json")
    case_id = manifest.get("container_id", "demo-case")
    LOG.info("Job %s started: %s input rows", job_id, len(rows))

    es_url = job["parameters"]["elasticsearch_url"]
    index_name = job["parameters"]["index_name"]

    try:
        _ensure_index(es_url, index_name)
    except Exception as exc:
        _append_error(
            errors_path=errors_path,
            idx=1,
            job_id=job_id,
            error_type="index_setup_error",
            error_code=ERR_INDEX_SETUP_FAILED,
            message=str(exc),
        )
        raise

    docs_seen = 0
    docs_indexed = 0
    docs_failed = 0

    for i, row in enumerate(rows, start=1):
        docs_seen += 1
        if row.get("status") != "success":
            docs_failed += 1
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                error_type="input_error",
                error_code=ERR_INVALID_INPUT_ROW,
                message="Input row status is not success",
            )
            continue

        object_id = row.get("target", {}).get("id", f"unknown-{i}")
        text = row.get("data", {}).get("text", "")
        source_refs = row.get("source_refs", {})
        es_doc = {
            "case_id": case_id,
            "object_id": object_id,
            "job_id": row.get("job_id", source_job_id),
            "text": text,
            "source_sha256": source_refs.get("source_sha256"),
            "storage_ref": source_refs.get("storage_ref"),
            "created_at": row.get("created_at", utc_now_iso()),
        }

        doc_id = f"{case_id}:{object_id}:{source_job_id}"
        try:
            resp = requests.put(
                f"{es_url.rstrip('/')}/{index_name}/_doc/{doc_id}",
                json=es_doc,
                timeout=30,
            )
            if resp.status_code >= 300:
                raise RuntimeError(resp.text)
            docs_indexed += 1
        except Exception as exc:
            docs_failed += 1
            LOG.warning("Index failed for object %s: %s", object_id, exc)
            _append_error(
                errors_path=errors_path,
                idx=i,
                job_id=job_id,
                object_id=object_id,
                error_type="index_error",
                error_code=ERR_INDEX_FAILED,
                message=str(exc),
            )

    write_json_file(
        report_path,
        {
            "job_id": job_id,
            "task": task,
            "index_name": index_name,
            "documents_seen": docs_seen,
            "documents_indexed": docs_indexed,
            "documents_failed": docs_failed,
        },
    )

    result_manifest = build_result_manifest(
        job_id=job_id,
        task=task,
        worker=worker_info,
        output_dir=output_dir,
        output_artifacts=["index_report.json", "errors.jsonl"],
        statistics={
            "documents_seen": docs_seen,
            "documents_indexed": docs_indexed,
            "documents_failed": docs_failed,
        },
        status="completed",
        input_ref={"source_job_id": source_job_id, "source_artifact": source_artifact},
        started_at=started_at,
    )

    write_result_manifest_file(case_path, job_id, result_manifest, force=args.force)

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
    LOG.info("Job %s completed: seen=%s indexed=%s failed=%s", job_id, docs_seen, docs_indexed, docs_failed)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.basicConfig(level=logging.ERROR, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
        LOG.exception("Fatal worker error [%s]: %s", ERR_JOB_FAILED, exc)
        sys.exit(2)
