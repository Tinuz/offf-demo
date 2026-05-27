import argparse
import logging
import sys
from pathlib import Path

from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer

from offf_sdk.api import (
    append_jsonl_file,
    append_provenance_event_row,
    build_job_completed_event,
    build_result_manifest,
    ensure_job_output_dir,
    read_json_file,
    read_jsonl_file,
    utc_now_iso,
    write_result_manifest_file,
)

LOG = logging.getLogger("offf_unsupervised_classifier_worker")

ERR_NO_INPUT_DOCS = "NO_INPUT_DOCUMENTS"
ERR_EMPTY_VOCAB = "EMPTY_VOCABULARY"
ERR_CLUSTERING_FAILED = "CLUSTERING_FAILED"
ERR_JOB_FAILED = "WORKER_JOB_FAILED"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OFFF unsupervised classifier worker")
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
) -> None:
    append_jsonl_file(
        errors_path,
        {
            "error_id": f"error-{idx:03d}",
            "job_id": job_id,
            "status": "error",
            "error_type": error_type,
            "error_code": error_code,
            "message": message,
            "created_at": utc_now_iso(),
        },
    )


def _top_terms_per_cluster(model: KMeans, vectorizer: TfidfVectorizer, top_n: int = 6) -> dict[int, list[str]]:
    terms = vectorizer.get_feature_names_out()
    top: dict[int, list[str]] = {}
    for cluster_id, centroid in enumerate(model.cluster_centers_):
        best_idx = centroid.argsort()[::-1][:top_n]
        top[cluster_id] = [terms[i] for i in best_idx]
    return top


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
    cls_path = output_dir / "classification_results.jsonl"
    clusters_path = output_dir / "clusters.jsonl"
    errors_path = output_dir / "errors.jsonl"
    for p in (cls_path, clusters_path, errors_path):
        p.write_text("", encoding="utf-8")

    source_job_id = job["input"]["source_job_id"]
    source_artifact = job["input"]["source_artifact"]
    source_path = case_path / "analysis" / "jobs" / source_job_id / source_artifact

    rows = [r for r in read_jsonl_file(source_path) if r.get("status") == "success"]
    docs = [str(r.get("data", {}).get("text", "")) for r in rows]
    LOG.info("Job %s started: %s successful text rows", job_id, len(rows))

    if not docs:
        _append_error(
            errors_path=errors_path,
            idx=1,
            job_id=job_id,
            error_type="input_error",
            error_code=ERR_NO_INPUT_DOCS,
            message="No successful extracted_text rows available",
        )
        result_manifest = build_result_manifest(
            job_id=job_id,
            task=task,
            worker=worker_info,
            output_dir=output_dir,
            output_artifacts=["classification_results.jsonl", "clusters.jsonl", "errors.jsonl"],
            statistics={"documents_seen": 0, "documents_classified": 0, "clusters": 0},
            status="completed_with_errors",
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
                status="completed_with_errors",
                result_manifest_path=f"analysis/jobs/{job_id}/result_manifest.json",
            ),
        )
        return

    method = job["parameters"].get("method", "tfidf_kmeans")
    max_features = int(job["parameters"].get("max_features", 5000))
    requested_clusters = int(job["parameters"].get("n_clusters", 3))

    n_clusters = max(1, min(requested_clusters, len(docs)))

    try:
        vectorizer = TfidfVectorizer(max_features=max_features, stop_words="english")
        matrix = vectorizer.fit_transform(docs)
    except ValueError as exc:
        _append_error(
            errors_path=errors_path,
            idx=1,
            job_id=job_id,
            error_type="feature_error",
            error_code=ERR_EMPTY_VOCAB,
            message=str(exc),
        )
        result_manifest = build_result_manifest(
            job_id=job_id,
            task=task,
            worker=worker_info,
            output_dir=output_dir,
            output_artifacts=["classification_results.jsonl", "clusters.jsonl", "errors.jsonl"],
            statistics={"documents_seen": len(rows), "documents_classified": 0, "clusters": 0},
            status="completed_with_errors",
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
                status="completed_with_errors",
                result_manifest_path=f"analysis/jobs/{job_id}/result_manifest.json",
            ),
        )
        LOG.warning("Job %s completed_with_errors: empty vocabulary", job_id)
        return

    try:
        model = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
        labels = model.fit_predict(matrix)
    except Exception as exc:
        _append_error(
            errors_path=errors_path,
            idx=1,
            job_id=job_id,
            error_type="clustering_error",
            error_code=ERR_CLUSTERING_FAILED,
            message=str(exc),
        )
        raise

    top_terms = _top_terms_per_cluster(model, vectorizer)

    cluster_counts: dict[int, int] = {i: 0 for i in range(n_clusters)}
    for i, (row, cluster_id) in enumerate(zip(rows, labels), start=1):
        object_id = row.get("target", {}).get("id", f"unknown-{i}")
        cluster_id_int = int(cluster_id)
        cluster_counts[cluster_id_int] += 1
        append_jsonl_file(
            cls_path,
            {
                "result_id": f"classification-{i:03d}",
                "job_id": job_id,
                "result_type": "unsupervised_classification",
                "target": {"type": "object", "id": object_id},
                "status": "success",
                "data": {
                    "cluster_id": cluster_id_int,
                    "method": method,
                    "confidence": None,
                },
                "created_at": utc_now_iso(),
            },
        )

    for cluster_id in range(n_clusters):
        append_jsonl_file(
            clusters_path,
            {
                "cluster_id": cluster_id,
                "job_id": job_id,
                "method": method,
                "top_terms": top_terms.get(cluster_id, []),
                "document_count": cluster_counts.get(cluster_id, 0),
                "note": "Unsupervised classification is indicative only; investigator review required.",
            },
        )

    result_manifest = build_result_manifest(
        job_id=job_id,
        task=task,
        worker=worker_info,
        output_dir=output_dir,
        output_artifacts=["classification_results.jsonl", "clusters.jsonl", "errors.jsonl"],
        statistics={
            "documents_seen": len(rows),
            "documents_classified": len(rows),
            "clusters": n_clusters,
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
    LOG.info("Job %s completed: docs=%s clusters=%s", job_id, len(rows), n_clusters)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.basicConfig(level=logging.ERROR, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
        LOG.exception("Fatal worker error [%s]: %s", ERR_JOB_FAILED, exc)
        sys.exit(2)
