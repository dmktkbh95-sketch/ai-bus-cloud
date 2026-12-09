"""Offline validation of incoming feature ZIPs; never extracts or executes code."""
import ast
import hashlib
import stat
import zipfile
from pathlib import PurePosixPath

def inspect_archive(path, max_bytes=50_000_000, max_files=2000):
    results = []
    seen = set()
    total = 0
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > max_files:
            raise ValueError("too many entries")
        for entry in entries:
            name = entry.filename
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith("/") or "\\" in name
                    or ":" in name or ".." in parts
                    or stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError("unsafe archive path")
            key = "/".join(parts).casefold()
            if key in seen:
                raise ValueError("duplicate archive path")
            seen.add(key)
            total += entry.file_size
            if total > max_bytes:
                raise ValueError("archive exceeds size limit")
            if entry.is_dir():
                continue
            with archive.open(entry) as stream:
                data = stream.read(entry.file_size + 1)
            if len(data) != entry.file_size:
                raise ValueError("size mismatch")
            if name.endswith(".py"):
                ast.parse(data, filename=name)
            results.append({"path": name, "bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest()})
    return results
