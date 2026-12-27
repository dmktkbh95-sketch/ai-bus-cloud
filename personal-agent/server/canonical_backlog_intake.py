"""Read the canonical original backlog without creating or extending approvals."""
import json
from pathlib import Path

SOURCE_FILES = ("HARU_USER_WORKFLOWS.json", "HARU_BACKLOG_300.json")
PACKAGE_FILE = "HARU_FUNCTIONAL_PACKAGES_78.json"
MAX_BYTES = 2_000_000
FIELDS = ("id", "title", "text", "depends_on")


def _read(directory, filename):
    path = Path(directory) / filename
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("invalid_canonical_catalog_file")
    try:
        value = json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_canonical_catalog_json") from exc
    if not isinstance(value, dict):
        raise ValueError("invalid_canonical_catalog_json")
    return value


def canonical_tasks(directory):
    """Verify all 372 original IDs and their exact package mapping."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("invalid_canonical_catalog_directory")
    tasks = {}
    for filename, size in zip(SOURCE_FILES, (72, 300)):
        rows = _read(directory, filename).get("items")
        if not isinstance(rows, list) or len(rows) != size:
            raise ValueError("canonical_catalog_count_mismatch")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise ValueError("invalid_canonical_task")
            ident = row["id"]
            if ident in tasks:
                raise ValueError("duplicate_canonical_task")
            if (row.get("state") != "candidate"
                    or not all(isinstance(row.get(k), str) and row[k] for k in ("title", "text"))
                    or not isinstance(row.get("depends_on"), list)
                    or any(not isinstance(d, str) or not d for d in row["depends_on"])
                    or len(set(row["depends_on"])) != len(row["depends_on"])):
                raise ValueError("invalid_canonical_task")
            tasks[ident] = row
    mapping = _read(directory, PACKAGE_FILE)
    packages = mapping.get("packages")
    if (mapping.get("source_task_count") != 372 or mapping.get("package_count") != 78
            or not isinstance(packages, list) or len(packages) != 78):
        raise ValueError("canonical_package_count_mismatch")
    covered, package_ids = set(), set()
    for package in packages:
        if (not isinstance(package, dict) or not isinstance(package.get("package_id"), str)
                or not package["package_id"] or not isinstance(package.get("items"), list)):
            raise ValueError("invalid_canonical_package")
        ident = package["package_id"]
        if ident in package_ids:
            raise ValueError("duplicate_canonical_package")
        package_ids.add(ident)
        for row in package["items"]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise ValueError("canonical_package_mapping_mismatch")
            ident = row["id"]
            if ident not in tasks or ident in covered or any(
                row.get(field) != tasks[ident].get(field) for field in FIELDS
            ):
                raise ValueError("canonical_package_mapping_mismatch")
            covered.add(ident)
    if covered != set(tasks):
        raise ValueError("canonical_package_coverage_mismatch")
    # A cycle or missing prerequisite cannot enter the executable catalog.
    visited, visiting = set(), set()
    def visit(ident):
        if ident in visiting or ident not in tasks:
            raise ValueError("canonical_dependency_invalid")
        if ident in visited:
            return
        visiting.add(ident)
        for dep in tasks[ident]["depends_on"]:
            visit(dep)
        visiting.remove(ident)
        visited.add(ident)
    for ident in tasks:
        visit(ident)
    return tasks
