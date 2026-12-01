"""Safe KCP Run Bundle v1 archive handling."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from klein.bundle.model import (
    RUN_BUNDLE_EXTENSION,
    RunBundle,
    RunBundleError,
    declared_entry_paths,
    validate_run_bundle_structure,
)
from klein.common.hashing import enforce_json_depth, parse_ijson

_MAX_BUNDLE_BYTES = 64 * 1024 * 1024
_MAX_BUNDLE_MEMBERS = 64
_MAX_MANIFEST_BYTES = 1024 * 1024


@dataclass
class BundleSource:
    """Prepared bundle files available as local paths."""

    root: Path
    bundle: RunBundle
    bundle_format: str
    cleanup: tempfile.TemporaryDirectory[str] | None = None

    def close(self) -> None:
        if self.cleanup is not None:
            self.cleanup.cleanup()


def bundle_format(path: Path) -> str:
    if path.is_dir():
        return "directory"
    if path.is_file() and path.suffix == RUN_BUNDLE_EXTENSION:
        return "zip"
    raise RunBundleError("RUN_BUNDLE_UNSUPPORTED_FORMAT", "bundle must be a directory or .kcprun file")


def load_bundle_source(path: Path) -> BundleSource:
    """Load a directory or .kcprun bundle without unsafe archive extraction."""
    fmt = bundle_format(path)
    if fmt == "directory":
        bundle = _load_directory_manifest(path)
        _validate_directory_members(path, bundle)
        return BundleSource(root=path, bundle=bundle, bundle_format=fmt)
    return _load_zip_bundle(path)


def write_zip_bundle(source_dir: Path, output_path: Path) -> None:
    """Write a canonical .kcprun zip from a prepared bundle directory."""
    files = sorted(p for p in source_dir.rglob("*") if p.is_file())
    with ZipFile(output_path, "w", compression=ZIP_DEFLATED) as archive:
        for file_path in files:
            archive.write(file_path, _portable_relative(file_path.relative_to(source_dir)))


def _load_directory_manifest(root: Path) -> RunBundle:
    bundle_path = root / "bundle.json"
    if not bundle_path.exists():
        raise RunBundleError("RUN_BUNDLE_MISSING_ENTRY", "bundle.json is required")
    if bundle_path.is_symlink() or not bundle_path.is_file():
        raise RunBundleError("RUN_BUNDLE_INVALID", "bundle.json must be a regular file")
    if bundle_path.stat().st_size > _MAX_MANIFEST_BYTES:
        raise RunBundleError("RUN_BUNDLE_INVALID", "bundle.json exceeds size limit")
    try:
        data = parse_ijson(bundle_path.read_text(encoding="utf-8"))
        enforce_json_depth(data)
    except (ValueError, RecursionError) as exc:
        raise RunBundleError("RUN_BUNDLE_INVALID", f"bundle.json parse failed: {exc}") from exc
    return validate_run_bundle_structure(data)


def _validate_directory_members(root: Path, bundle: RunBundle) -> None:
    expected = {"bundle.json"} | declared_entry_paths(bundle)
    count = size = 0
    pending = [root]
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            count += 1
            if count > _MAX_BUNDLE_MEMBERS:
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds member limit")
            if path.is_symlink():
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle contains a symbolic link")
            if path.is_dir():
                pending.append(path)
                continue
            if not path.is_file():
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle contains a nonregular member")
            if _portable_relative(path.relative_to(root)) not in expected:
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle contains an undeclared file")
            size += path.stat().st_size
            if size > _MAX_BUNDLE_BYTES:
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds uncompressed size limit")



def _load_zip_bundle(path: Path) -> BundleSource:
    if path.stat().st_size > _MAX_BUNDLE_BYTES:
        raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds archive size limit")
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > _MAX_BUNDLE_MEMBERS:
            raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds member limit")
        if sum(info.file_size for info in entries) > _MAX_BUNDLE_BYTES:
            raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds uncompressed size limit")
        if any(info.compress_type not in {ZIP_STORED, ZIP_DEFLATED} or info.flag_bits & 1 for info in entries):
            raise RunBundleError("RUN_BUNDLE_INVALID", "bundle uses unsupported compression or encryption")
        for info in entries:
            compressed = max(info.compress_size, 1)
            if info.file_size / compressed > 100:
                raise RunBundleError("RUN_BUNDLE_INVALID", "bundle exceeds the decompression limit")
        names = [info.filename for info in entries if not info.is_dir()]
        _validate_zip_member_names(names)
        if "bundle.json" not in names:
            raise RunBundleError("RUN_BUNDLE_MISSING_ENTRY", "bundle.json is required")
        if archive.getinfo("bundle.json").file_size > _MAX_MANIFEST_BYTES:
            raise RunBundleError("RUN_BUNDLE_INVALID", "bundle.json exceeds size limit")
        try:
            bundle_data = parse_ijson(archive.read("bundle.json").decode("utf-8"))
            enforce_json_depth(bundle_data)
        except (ValueError, RecursionError) as exc:
            raise RunBundleError("RUN_BUNDLE_INVALID", f"bundle.json parse failed: {exc}") from exc
        bundle = validate_run_bundle_structure(bundle_data)
        expected = {"bundle.json"} | declared_entry_paths(bundle)
        actual = set(names)
        extra = actual - expected
        if extra:
            raise RunBundleError(
                "RUN_BUNDLE_INVALID",
                f"bundle contains undeclared file(s): {', '.join(sorted(extra))}",
            )
        missing = expected - actual
        if missing:
            raise RunBundleError(
                "RUN_BUNDLE_MISSING_ENTRY",
                f"bundle is missing declared file(s): {', '.join(sorted(missing))}",
            )

        temp = tempfile.TemporaryDirectory(prefix="klein-bundle-")
        root = Path(temp.name)
        try:
            for name in sorted(expected):
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
        except BaseException:
            temp.cleanup()
            raise
        return BundleSource(root=root, bundle=bundle, bundle_format="zip", cleanup=temp)


def _validate_zip_member_names(names: list[str]) -> None:
    if len(names) != len(set(names)):
        raise RunBundleError("RUN_BUNDLE_INVALID", "zip bundle contains duplicate member names")
    for name in names:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise RunBundleError(
                "RUN_BUNDLE_PATH_TRAVERSAL",
                f"zip bundle contains unsafe member path: {name}",
            )


def _portable_relative(path: Path) -> str:
    return path.as_posix()


def copy_entry(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
