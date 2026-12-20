from __future__ import annotations

import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def set_readonly_safe(path: Path) -> None:
    if os.name != "nt":
        try:
            os.chmod(path, 0o444)
        except OSError:
            pass


def set_writable_safe(path: Path) -> None:
    if os.name != "nt":
        try:
            os.chmod(path, 0o644)
        except OSError:
            pass


def ensure_workspace(work_root: Path) -> dict[str, Path]:
    dirs = {
        "root": work_root,
        "ori": work_root / "ori",
        "revisi": work_root / "revisi",
        "snapshots": work_root / "snapshots",
        "xdf": work_root / "xdf",
        "logs": work_root / "logs",
    }
    for p in dirs.values():
        p.mkdir(parents=True, exist_ok=True)
    return dirs


def prepare_bin_session(work_root: Path, src_bin: Path) -> tuple[Path, Path]:
    dirs = ensure_workspace(work_root)
    ori_path = dirs["ori"] / f"{src_bin.stem}_ORI.bin"
    draft_path = dirs["revisi"] / f"{src_bin.stem}_DRAFT.bin"
    if not ori_path.exists():
        shutil.copy2(src_bin, ori_path)
        set_readonly_safe(ori_path)
    if not draft_path.exists():
        shutil.copy2(ori_path, draft_path)
        set_writable_safe(draft_path)
    return ori_path, draft_path


def save_snapshot(work_root: Path, draft_path: Path, tag: str = "snap") -> Path:
    dirs = ensure_workspace(work_root)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = dirs["snapshots"] / f"{draft_path.stem}_{ts}_{tag}.bin"
    shutil.copy2(draft_path, out)
    return out


def undo_snapshot(work_root: Path, draft_path: Path) -> Path | None:
    snaps = sorted((work_root / "snapshots").glob(f"{draft_path.stem}_*.bin"))
    if not snaps:
        return None
    last = snaps[-1]
    shutil.copy2(last, draft_path)
    return last


def diff_bins(ori_path: Path, draft_path: Path) -> tuple[int, int, list[tuple[int, int, int]]]:
    a, b = ori_path.read_bytes(), draft_path.read_bytes()
    diffs = [(i, a[i], b[i]) for i in range(min(len(a), len(b))) if a[i] != b[i]]
    return len(a), len(b), diffs


def export_bin(draft_path: Path, export_dir: Path) -> tuple[Path, str]:
    export_dir.mkdir(parents=True, exist_ok=True)
    out = export_dir / draft_path.name
    shutil.copy2(draft_path, out)
    digest = sha256_file(out)
    out.with_suffix(".sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    return out, digest
