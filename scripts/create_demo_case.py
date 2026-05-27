#!/usr/bin/env python3
import shutil
import sys
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_PYTHON_ROOT = ROOT / "sdk" / "python"
if str(SDK_PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_PYTHON_ROOT))

try:
    from offf_sdk.api import append_jsonl_file, sha256_bytes, sha256_file, write_json_file
except ModuleNotFoundError as exc:
    if exc.name != "pyarrow":
        raise
    api_path = SDK_PYTHON_ROOT / "offf_sdk" / "api.py"
    spec = importlib.util.spec_from_file_location("offf_sdk_api", api_path)
    if spec is None or spec.loader is None:
        raise
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    append_jsonl_file = module.append_jsonl_file
    sha256_bytes = module.sha256_bytes
    sha256_file = module.sha256_file
    write_json_file = module.write_json_file

DEMO_DATA = ROOT / "demo-data"
CASE_PATH = DEMO_DATA / "case.offf"
JOBS_PATH = DEMO_DATA / "jobs"
SOURCE_IMAGE = ROOT / "tests" / "samples" / "4orensics.case2" / "4orensics.001"


def _write_demo_docs(evidence_dir: Path) -> list[dict]:
    docs: list[tuple[str, bytes, str]] = [
        (
            "contract_falcon.docx",
            b"Contract Falcon\nCounterparty: Falcon Holdings\nPayment terms net 30.\n",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "invoice_alpha.pdf",
            b"Invoice Alpha\nAmount: EUR 14320\nWire transfer requested.\n",
            "application/pdf",
        ),
        (
            "meeting_notes.txt",
            b"Meeting notes:\n- discuss wallet migration\n- verify invoice chain\n",
            "text/plain",
        ),
        (
            "crypto_wallet_note.docx",
            b"Wallet seed handling note\nDo not share private key material.\n",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "travel_receipt.pdf",
            b"Travel receipt\nFlight AMS-LHR\nTotal EUR 420\n",
            "application/pdf",
        ),
        (
            "empty_or_corrupt.docx",
            b"",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
    ]

    object_rows: list[dict] = [
        {
            "object_id": "obj-source-001",
            "object_type": "disk_image",
            "name": "4orensics.001",
            "logical_path": "/",
            "media_type": "application/octet-stream",
            "size_bytes": SOURCE_IMAGE.stat().st_size,
            "sha256": f"sha256:{sha256_file(SOURCE_IMAGE)}",
            "source_layer": "source",
            "storage_ref": None,
            "root_source_ref": "source-image:4orensics.001",
            "created_by_job_id": None,
            "parser_status": "success",
            "provenance_ref": None,
            "schema_version": "0.2.0",
            "labels": ["root"],
        },
        {
            "object_id": "obj-archive-001",
            "object_type": "archive",
            "name": "archive_bundle.zip",
            "logical_path": "/archives/archive_bundle.zip",
            "media_type": "application/zip",
            "size_bytes": 0,
            "sha256": None,
            "source_layer": "derived",
            "storage_ref": None,
            "root_source_ref": "source-image:4orensics.001",
            "created_by_job_id": "job-parser-mock-001",
            "parser_status": "success",
            "provenance_ref": None,
            "schema_version": "0.2.0",
            "labels": ["container"],
        },
        {
            "object_id": "obj-email-001",
            "object_type": "email_message",
            "name": "message_001.eml",
            "logical_path": "/archives/archive_bundle.zip/message_001.eml",
            "media_type": "message/rfc822",
            "size_bytes": 0,
            "sha256": None,
            "source_layer": "derived",
            "storage_ref": None,
            "root_source_ref": "source-image:4orensics.001",
            "created_by_job_id": "job-parser-mock-001",
            "parser_status": "success",
            "provenance_ref": None,
            "schema_version": "0.2.0",
            "labels": ["nested"],
        },
        {
            "object_id": "obj-attachment-001",
            "object_type": "attachment",
            "name": "attachment_contract_falcon.docx",
            "logical_path": "/archives/archive_bundle.zip/message_001.eml/attachment_contract_falcon.docx",
            "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "size_bytes": 0,
            "sha256": None,
            "source_layer": "derived",
            "storage_ref": None,
            "root_source_ref": "source-image:4orensics.001",
            "created_by_job_id": "job-parser-mock-001",
            "parser_status": "success",
            "provenance_ref": None,
            "schema_version": "0.2.0",
            "labels": ["nested"],
        },
    ]

    for i, (name, data, media_type) in enumerate(docs, start=1):
        path = evidence_dir / name
        path.write_bytes(data)
        digest = sha256_bytes(data)
        labels: list[str] = []
        if name == "crypto_wallet_note.docx":
            labels = ["restricted"]
        if name == "travel_receipt.pdf":
            labels = ["excluded"]
        object_rows.append(
            {
                "object_id": f"obj-doc-{i:03d}",
                "object_type": "filesystem_file",
                "name": name,
                "logical_path": f"/Evidence/{name}",
                "media_type": media_type,
                "size_bytes": len(data),
                "sha256": f"sha256:{digest}",
                "source_layer": "evidence",
                "storage_ref": f"evidence_files/{name}",
                "root_source_ref": "source-image:4orensics.001",
                "created_by_job_id": None,
                "parser_status": "success",
                "provenance_ref": None,
                "schema_version": "0.2.0",
                "labels": labels,
            }
        )
    return object_rows


def _write_object_relationship_indexes(case_path: Path) -> None:
    edges = [
        {
            "edge_id": "edge-001",
            "parent_object_id": "obj-source-001",
            "child_object_id": "obj-archive-001",
            "relationship": "contains",
            "schema_version": "0.2.0",
        },
        {
            "edge_id": "edge-002",
            "parent_object_id": "obj-archive-001",
            "child_object_id": "obj-email-001",
            "relationship": "contains",
            "schema_version": "0.2.0",
        },
        {
            "edge_id": "edge-003",
            "parent_object_id": "obj-email-001",
            "child_object_id": "obj-attachment-001",
            "relationship": "contains",
            "schema_version": "0.2.0",
        },
        {
            "edge_id": "edge-004",
            "parent_object_id": "obj-attachment-001",
            "child_object_id": "obj-doc-001",
            "relationship": "represents",
            "schema_version": "0.2.0",
        },
    ]

    derivations = [
        {
            "derivation_id": "drv-001",
            "source_object_id": "obj-source-001",
            "derived_object_id": "obj-archive-001",
            "operation": "carve_archive",
            "created_by_job_id": "job-parser-mock-001",
            "schema_version": "0.2.0",
        },
        {
            "derivation_id": "drv-002",
            "source_object_id": "obj-archive-001",
            "derived_object_id": "obj-email-001",
            "operation": "extract_message",
            "created_by_job_id": "job-parser-mock-001",
            "schema_version": "0.2.0",
        },
        {
            "derivation_id": "drv-003",
            "source_object_id": "obj-email-001",
            "derived_object_id": "obj-attachment-001",
            "operation": "extract_attachment",
            "created_by_job_id": "job-parser-mock-001",
            "schema_version": "0.2.0",
        },
    ]

    edges_path = case_path / "indexes" / "objects" / "object_edges.jsonl"
    derivations_path = case_path / "indexes" / "objects" / "derivations.jsonl"

    edges_path.write_text("", encoding="utf-8")
    for edge in edges:
        append_jsonl_file(edges_path, edge)

    derivations_path.write_text("", encoding="utf-8")
    for derivation in derivations:
        append_jsonl_file(derivations_path, derivation)


def _create_manifest(source_sha256: str, source_size: int) -> None:
    manifest = {
        "offf_version": "0.2.0",
        "container_id": "urn:offf:case:demo-case-001",
        "created_at": "2026-05-27T00:00:00Z",
        "created_by_tool": {"name": "offf-demo-cli", "version": "0.1.0"},
        "source": {
            "type": "raw_image",
            "size_bytes": source_size,
            "sector_size": 512,
        },
        "hashes": {
            "source_sha256": source_sha256,
            "merkle_root_sha256": source_sha256,
        },
        "chunking": {
            "chunk_size": 0,
            "chunking_mode": "demo_mock",
            "compression": "none",
            "hash_algorithm": "sha256",
        },
        "indexes": {
            "physical_to_chunk": "maps/physical_to_chunk.parquet",
        },
        "extensions": {
            "offf-demo:note": {
                "message": "This demo container focuses on analysis worker contract; evidence chunking and Merkle validation are out of scope for this demo."
            }
        },
    }

    acquisition = {
        "container_id": "urn:offf:case:demo-case-001",
        "acquired_at": "2026-05-27T00:00:00Z",
        "tool": {"name": "offf-demo-cli", "version": "0.1.0"},
        "source": {
            "path": str(SOURCE_IMAGE),
            "size_bytes": source_size,
            "sha256": source_sha256,
        },
        "parameters": {
            "chunk_size": 0,
            "sector_size": 512,
            "compression": "none",
            "hash_algorithm": "sha256",
            "deterministic": True,
        },
    }

    write_json_file(CASE_PATH / "manifest.json", manifest)
    write_json_file(CASE_PATH / "acquisition.json", acquisition)


def _write_job_manifests() -> None:
    JOBS_PATH.mkdir(parents=True, exist_ok=True)

    jobs = {
        "job-tika-001.json": {
            "job_id": "job-tika-001",
            "task": "extract_text",
            "case_path": "/data/case.offf",
            "worker": {
                "tool_id": "offf-tika-worker",
                "name": "OFFF Tika Worker",
                "version": "0.1.0",
            },
            "input_scope": {
                "target_types": ["object"],
                "selectors": {
                    "object_types": ["filesystem_file"],
                    "extensions": ["docx", "pdf", "txt"],
                },
                "exclude": {"labels": ["restricted", "excluded"]},
                "limits": {"max_object_size_bytes": 104857600},
            },
            "parameters": {
                "tika_server_url": "http://tika:9998",
                "mode": "text_and_metadata",
                "timeout_seconds": 60,
            },
            "output": {"base_path": "analysis/jobs/job-tika-001"},
        },
        "job-elastic-index-001.json": {
            "job_id": "job-elastic-index-001",
            "task": "index_extracted_text",
            "case_path": "/data/case.offf",
            "worker": {
                "tool_id": "offf-elastic-index-worker",
                "name": "OFFF Elasticsearch Index Worker",
                "version": "0.1.0",
            },
            "input": {
                "source_job_id": "job-tika-001",
                "source_artifact": "extracted_text.jsonl",
            },
            "parameters": {
                "elasticsearch_url": "http://elasticsearch:9200",
                "index_name": "offf-documents",
            },
            "output": {"base_path": "analysis/jobs/job-elastic-index-001"},
        },
        "job-unsupervised-classify-001.json": {
            "job_id": "job-unsupervised-classify-001",
            "task": "unsupervised_classification",
            "case_path": "/data/case.offf",
            "worker": {
                "tool_id": "offf-unsupervised-classifier-worker",
                "name": "OFFF Unsupervised Classifier Worker",
                "version": "0.1.0",
            },
            "input": {
                "source_job_id": "job-tika-001",
                "source_artifact": "extracted_text.jsonl",
            },
            "parameters": {
                "method": "tfidf_kmeans",
                "n_clusters": 3,
                "max_features": 5000,
            },
            "output": {"base_path": "analysis/jobs/job-unsupervised-classify-001"},
        },
    }

    for filename, payload in jobs.items():
        write_json_file(JOBS_PATH / filename, payload)


def main() -> None:
    DEMO_DATA.mkdir(parents=True, exist_ok=True)
    if CASE_PATH.exists():
        shutil.rmtree(CASE_PATH)

    (CASE_PATH / "indexes" / "objects").mkdir(parents=True, exist_ok=True)
    (CASE_PATH / "analysis" / "jobs").mkdir(parents=True, exist_ok=True)
    (CASE_PATH / "provenance").mkdir(parents=True, exist_ok=True)
    (CASE_PATH / "audit").mkdir(parents=True, exist_ok=True)
    (CASE_PATH / "evidence_files").mkdir(parents=True, exist_ok=True)

    if not SOURCE_IMAGE.exists():
        raise FileNotFoundError(
            f"Required demo source image not found: {SOURCE_IMAGE}"
        )

    source_sha256 = sha256_file(SOURCE_IMAGE)
    source_size = SOURCE_IMAGE.stat().st_size

    object_rows = _write_demo_docs(CASE_PATH / "evidence_files")
    obj_index_path = CASE_PATH / "indexes" / "objects" / "object_index.jsonl"
    obj_index_path.write_text("", encoding="utf-8")
    for row in object_rows:
        append_jsonl_file(obj_index_path, row)
    _write_object_relationship_indexes(CASE_PATH)

    _create_manifest(source_sha256, source_size)
    _write_job_manifests()

    append_jsonl_file(
        CASE_PATH / "provenance" / "chain_of_custody.jsonl",
        {
            "event_id": "evt-demo-case-create-001",
            "timestamp": "2026-05-27T00:00:00Z",
            "actor": "worker:offf-demo-cli",
            "action": "demo_case_created",
            "tool": {
                "tool_id": "offf-demo-cli",
                "name": "OFFF Demo Case Creator",
                "version": "0.1.0",
            },
            "details": {
                "source_image": str(SOURCE_IMAGE),
                "source_sha256": source_sha256,
                "note": "Demo container for analysis worker contract; evidence chunking and Merkle verification are out of scope.",
            },
        },
    )

    write_json_file(
        DEMO_DATA / "output" / "source-image-info.json",
        {
            "source_image": str(SOURCE_IMAGE),
            "source_sha256": source_sha256,
            "size_bytes": source_size,
        },
    )

    print("Demo OFFF case created at", CASE_PATH)


if __name__ == "__main__":
    main()
