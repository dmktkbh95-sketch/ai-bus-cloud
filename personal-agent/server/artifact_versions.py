"""UX-07: deterministic selection of an approved, verified artifact.

The caller supplies trusted metadata and the actual verified content digest.
No filesystem access, network, approval issuance or publication occurs here.
"""
import re
from collections.abc import Mapping

DIGEST = re.compile(r"[a-f0-9]{64}\Z")


def latest_approved(artifact_id, versions):
    """Return the latest verified approved version, or a fail-closed reason."""
    if not isinstance(artifact_id, str) or not artifact_id.strip():
        raise ValueError("artifact_id_required")
    approved = {}
    unconfirmed = set()
    for row in versions:
        if not isinstance(row, Mapping) or row.get("artifact_id") != artifact_id:
            continue
        version = row.get("version")
        if row.get("approved") is not True:
            if type(version) is not int or version < 1:
                # This scoped record could dispute the selected revision.
                return {"state": "unknown", "reason": "invalid_unconfirmed_version"}
            unconfirmed.add(version)
            continue
        sha = row.get("sha256")
        if (type(version) is not int or version < 1
                or not isinstance(sha, str) or not DIGEST.fullmatch(sha)
                or row.get("verified_sha256") != sha):
            return {"state": "unknown", "reason": "invalid_approved_version"}
        if version in approved and approved[version] != sha:
            return {"state": "unknown", "reason": "conflicting_approved_version"}
        approved[version] = sha
    if not approved:
        return {"state": "unknown", "reason": "no_approved_version"}
    version = max(approved)
    # Never fall back to an older file when the selected version is disputed.
    if version in unconfirmed:
        return {"state": "unknown", "reason": "conflicting_approval_state"}
    return {"state": "approved", "artifact_id": artifact_id,
            "version": version, "sha256": approved[version]}


def check_reference(artifact_id, version, sha256, versions):
    """Reject a stale or mismatched reference instead of silently switching."""
    selected = latest_approved(artifact_id, versions)
    if selected["state"] != "approved":
        return selected
    if type(version) is not int or version != selected["version"]:
        return {"state": "stale", "reason": "version_mismatch"}
    if sha256 != selected["sha256"]:
        return {"state": "unknown", "reason": "digest_mismatch"}
    return selected


# Local, explicitly invoked advisory check. The manifest must already be a
# trusted approval snapshot supplied by the operator; this CLI never issues
# authorizations, writes files, or permits later publication/dispatch.
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ARTIFACT_BYTES = 32 * 1024 * 1024


def _strict_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_manifest_key")
        result[key] = value
    return result


def _reject_json_constant(_):
    raise ValueError("invalid_manifest_constant")


def _file_digest(path):
    import hashlib
    import os
    import stat

    # The path is explicit CLI input, never a path supplied by the manifest.
    # Only a regular file is allowed; no final-component symlinks or FIFOs.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_ARTIFACT_BYTES:
            raise ValueError("invalid_artifact_file")
        digest = hashlib.sha256()
        count = 0
        while True:
            block = stream.read(65536)
            if not block:
                break
            count += len(block)
            if count > MAX_ARTIFACT_BYTES or count > before.st_size:
                raise ValueError("artifact_changed")
            digest.update(block)
        after = os.fstat(stream.fileno())
        if (count != before.st_size or
                (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError("artifact_changed")
        return digest.hexdigest()


def _cli():
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(
        description="Compare an explicit local file to a trusted approval snapshot on stdin. Advisory only; never authorizes sharing.")
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--version", required=True, type=int)
    parser.add_argument("--file", required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES or args.version < 1:
            raise ValueError("invalid_manifest_or_reference")
        rows = json.loads(raw.decode("utf-8", errors="strict"),
                          object_pairs_hook=_strict_json_object,
                          parse_constant=_reject_json_constant)
        if (type(rows) is not list or len(rows) > 1000 or
                any(type(row) is not dict or type(row.get("approved")) is not bool
                    or type(row.get("artifact_id")) is not str or not row["artifact_id"].strip()
                    for row in rows)):
            raise ValueError("invalid_manifest")
        selected = latest_approved(args.artifact_id, rows)
        if selected["state"] != "approved":
            result = selected
        elif args.version != selected["version"]:
            result = {"state": "stale", "reason": "version_mismatch"}
        else:
            digest = _file_digest(args.file)
            result = check_reference(args.artifact_id, args.version, digest, rows)
    except (ValueError, TypeError, OSError, AttributeError, RecursionError, OverflowError):
        result = {"state": "unknown", "reason": "invalid_manifest_or_file"}
    # Do not echo file content, paths, identifiers, or digests.
    matched = result["state"] == "approved"
    output = {"state": "match" if matched else result["state"], "advisory_only": True}
    if not matched:
        output["reason"] = result["reason"]
    print(json.dumps(output, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
