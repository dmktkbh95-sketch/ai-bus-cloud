"""Bounded, offline inspection of incoming ZIPs without extracting code."""
import hashlib
import os
import stat
import unicodedata
import zipfile
from contextlib import nullcontext


def inspect_archive(path, max_bytes=50_000_000, max_files=2000, *,
                    max_archive_bytes=20_000_000, max_member_bytes=2_000_000):
    """Validate ZIP structure and compile Python without running it."""
    source = nullcontext(path) if hasattr(path, "read") else open(path, "rb")
    results = []
    names = {}
    explicit = set()
    total = 0
    with source as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() > max_archive_bytes:
            raise ValueError("compressed archive exceeds size limit")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            entries = archive.infolist()
            if len(entries) > max_files:
                raise ValueError("too many entries")
            for entry in entries:
                name = entry.orig_filename
                directory = entry.is_dir()
                parts = name.removesuffix("/").split("/")
                if (len(parts) > 32 or len(name.encode("utf-8")) > 512
                        or entry.filename != name or any(ord(c) < 32 or c in '\\:<>"|?*' for c in name)
                        or any(not p or p in (".", "..") or p.endswith((".", " ")) for p in parts)):
                    raise ValueError("unsafe archive path")
                mode = stat.S_IFMT(entry.external_attr >> 16) if entry.create_system == 3 else 0
                if mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
                    raise ValueError("unsupported archive entry type")
                unsupported_flags = 1 | (1 << 5) | (1 << 6)
                if (entry.flag_bits & unsupported_flags
                        or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("unsupported archive encoding")
                if directory and entry.file_size:
                    raise ValueError("directory contains file data")
                if entry.file_size > max_member_bytes:
                    raise ValueError("archive member exceeds size limit")
                total += entry.file_size
                if total > max_bytes:
                    raise ValueError("archive exceeds size limit")
                for depth in range(1, len(parts) + 1):
                    spelling = "/".join(parts[:depth])
                    key = unicodedata.normalize("NFC", spelling).casefold()
                    leaf = depth == len(parts)
                    kind = directory or not leaf
                    if names.setdefault(key, (spelling, kind)) != (spelling, kind) or (leaf and key in explicit):
                        raise ValueError("conflicting archive path")
                    if leaf:
                        explicit.add(key)
                with archive.open(entry) as member:
                    data = member.read(entry.file_size + 1)
                if len(data) != entry.file_size:
                    raise ValueError("size mismatch")
                if directory:
                    continue
                if name.casefold().endswith(".py"):
                    compile(data, filename=name, mode="exec", dont_inherit=True)
                results.append({"path": name, "bytes": len(data),
                                "sha256": hashlib.sha256(data).hexdigest()})
    return results
