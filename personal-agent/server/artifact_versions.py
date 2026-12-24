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
