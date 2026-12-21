"""Check three gated source briefs without printing account names, credentials or signed URLs."""

import argparse
import json
from pathlib import Path

from .catalog import CATALOG, COUNTS, EDITIONS, REVISION, check_file, validate

DATASET = "Einsia/FrontierCutBench"


def first_three(catalog, edition):
    validate(catalog)
    if edition not in EDITIONS:
        raise ValueError("Unknown task edition")
    for code in COUNTS:
        key = code + "-0001"
        meta = catalog["tasks"][key]
        for info in [meta["instructions"][edition], meta["media"]]:
            yield key, f"tasks/{edition}/{key}/" + info["path"], info


def inspect(info, meta):
    if info.commit_hash != REVISION or info.size != meta["size"]:
        return False
    return info.etag == meta.get("git_blob", meta.get("sha256"))


def probe(catalog, lang, hub):
    if not hub.get_token():
        return {"status": "login_required"}
    report = {}
    for key, rel, item in first_three(catalog, lang):
        link = hub.hf_hub_url(DATASET, rel, repo_type="dataset", revision=REVISION)
        info = hub.get_hf_file_metadata(link, token=True, timeout=20)
        if not inspect(info, item):
            return {"status": "revision_or_size_mismatch", "task": key}
        report[rel] = info.size
    return {"status": "readable", "edition": lang, "bytes": sum(report.values()), "files": len(report)}


def download(catalog, lang, root, hub):
    root = Path(root).resolve()
    for key, rel, meta in first_three(catalog, lang):
        folder = root / "tasks" / lang / key
        path = root / rel
        if path.resolve() != path:
            raise ValueError("Symlink in local dataset")
        if not path.exists():
            hub.hf_hub_download(
                DATASET, rel, repo_type="dataset", revision=REVISION, token=True, local_dir=str(root)
            )
        if check_file(root, folder, meta) != "ok":
            raise ValueError("Local content differs. Check the existing file before retrying.")
    return dict(status="verified", edition=lang, files=6)


def failure(exc):
    """An HF error message or redirected URL may contain private data."""
    code = getattr(getattr(exc, "response", None), "status_code", None)
    status = {
        401: "check_login_and_access",
        403: "check_dataset_and_token_permissions",
        429: "rate_limited",
    }.get(code, "access_or_download_error")
    return dict(status=status, error_type=type(exc).__name__, http_status=code)


def main():
    import huggingface_hub as hub

    p = argparse.ArgumentParser()
    p.add_argument("--edition", choices=EDITIONS, default="en")
    p.add_argument(
        "--fetch-pilot", type=Path, help="Explicitly fetch the first three briefs and their source videos"
    )
    args = p.parse_args()
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    try:
        verdict = probe(data, args.edition, hub)
        if verdict["status"] == "readable" and args.fetch_pilot is not None:
            verdict = download(data, args.edition, args.fetch_pilot, hub)
    except Exception as exc:
        verdict = failure(exc)
    print(json.dumps(verdict))
    return 0 if verdict["status"] in ("readable", "verified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
