"""Match declared Gemini features to hashed source files and static test evidence."""
import ast
import json
import re
import zipfile
from functools import lru_cache
from pathlib import PurePosixPath

from archive_preflight import inspect_archive

FEATURE_ID = re.compile(r"GEM-(?:0[1-9]|[1-9][0-9]|1[0-7][0-9]|180)\Z")


def object_rows(rows):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("manifest or mapping must contain a list of objects")
    return rows


def audit_package(source):
    checked = {row["path"]: row for row in inspect_archive(source)}
    manifests = [p for p in checked if p.count("/") <= 1 and p.endswith("/MANIFEST.json")]
    if "MANIFEST.json" in checked:
        manifests.append("MANIFEST.json")
    if len(manifests) != 1:
        raise ValueError("one package manifest required")
    root = manifests[0].removesuffix("MANIFEST.json")
    if any(not p.startswith(root) for p in checked):
        raise ValueError("file outside package root")

    with zipfile.ZipFile(source) as archive:
        manifest = json.loads(archive.read(root + "MANIFEST.json"))
        mapping = json.loads(archive.read(root + "BACKLOG_MAPPING.json"))
        if not isinstance(manifest, dict) or not isinstance(mapping, dict):
            raise ValueError("manifest and mapping must be objects")
        mappings = object_rows(mapping["mappings"])
        declarations = object_rows(manifest["features"] if "features" in manifest else manifest["files"])
        declared_files = {}
        by_feature = {}
        for row in declarations:
            path = row.get("source_path") or row.get("file_path") or row["path"]
            match = checked.get(root + path)
            expected = row.get("file_size", row.get("size_bytes"))
            if (match is None or match["sha256"] != row["sha256"] or match["bytes"] != expected
                    or path in declared_files):
                raise ValueError("manifest member hash, size, or path mismatch")
            declared_files[path] = row
            feature_id = row.get("feature_id") or row.get("task_id")
            if feature_id and path.startswith("src/"):
                if feature_id in by_feature:
                    raise ValueError("duplicate feature declaration")
                by_feature[feature_id] = path
        evidence = []
        seen = set()

        def syntax(path):
            return ast.parse(archive.read(root + path), filename=path)

        @lru_cache(maxsize=64)
        def test_evidence(path):
            nodes = list(ast.walk(syntax(path)))
            has_test = any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and node.name.startswith("test_") for node in nodes)
            used = {node.id for node in nodes if isinstance(node, ast.Name)}
            modules = {node.module for node in nodes if isinstance(node, ast.ImportFrom)
                       and any((alias.asname or alias.name) in used for alias in node.names)}
            strings = [node.value for node in nodes
                       if isinstance(node, ast.Constant) and isinstance(node.value, str)]
            return has_test, modules, strings

        for row in mappings:
            feature = row["gem_id"]
            path = row.get("source_path") or row.get("module") or row["file"]
            declaration = declared_files.get(path)
            if not FEATURE_ID.fullmatch(feature) or feature in seen:
                raise ValueError("invalid or duplicate feature ID")
            seen.add(feature)
            if declaration is None or not path.startswith("src/") or (
                    by_feature and by_feature.get(feature) != path):
                evidence.append({"feature": feature, "path": path, "implemented": False,
                                 "declared_tests": [], "linked_tests": [],
                                 "blocker": "source_mapping_not_verified"})
                continue
            python = path.endswith(".py")
            if python:
                implemented = any(isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                                  for node in syntax(path).body)
            else:
                implemented = path.endswith(".html") and b"<html" in archive.read(root + path).lower()
            test_paths = declaration.get("test_paths") or (
                [declaration["test_file"]] if declaration.get("test_file") else
                ["tests/unit/test_" + row["team"] + ".py"]
            )
            if (not isinstance(test_paths, list) or len(test_paths) > 16
                    or any(not isinstance(p, str) for p in test_paths)):
                raise ValueError("test paths must be a list of strings")
            module = path[:-3].replace("/", ".")
            linked = []
            for test_path in dict.fromkeys(test_paths):
                if not test_path.startswith("tests/") or root + test_path not in checked:
                    continue
                has_test, modules, strings = test_evidence(test_path)
                # Some unittest suites initialize the subject in setUp.
                source_referenced = module in modules if python else any(
                    PurePosixPath(path).name in value for value in strings)
                if has_test and source_referenced:
                    linked.append(test_path)
            evidence.append({"feature": feature, "path": path, "implemented": implemented,
                             "declared_tests": test_paths, "linked_tests": linked,
                             "sha256": checked[root + path]["sha256"]})
        if by_feature and set(by_feature) != seen:
            raise ValueError("feature declarations and mappings disagree")
        extra = sorted(set(checked) - {root + p for p in declared_files} - {manifests[0]})
        if extra and "features" not in manifest:
            raise ValueError("unlisted package members")
        return {"member_count": len(checked), "features": evidence,
                "extra_member_count": len(extra)}
