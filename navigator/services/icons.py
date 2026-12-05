"""Discover per-building avatar/icon images inside data/<building_folder>/."""
import json
from pathlib import Path

from django.conf import settings

ICON_CONTENT_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
ALLOWED_ICON_SUFFIXES = tuple(ICON_CONTENT_TYPES.keys())


def _resolve_building_folder(data_root: Path, building_id: str) -> Path | None:
    target = building_id.strip().lower()
    if not target:
        return None

    subdirs = [
        d for d in sorted(data_root.iterdir()) if d.is_dir() and d.name.lower() != "outdoor"
    ]

    # 1. Direct folder-name match (case-insensitive)
    for folder in subdirs:
        if folder.name.lower() == target:
            return folder

    # 2. Fallback: match against building_id declared inside child meta.json
    for folder in subdirs:
        for meta_path in sorted(folder.rglob("meta.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(meta, dict) and str(meta.get("building_id") or "").strip().lower() == target:
                return folder

    return None


def find_building_icon(building_id: str, data_dir: Path | None = None) -> Path | None:
    """
    Locate `/data/<building>/(icon).png` (or .svg/.webp/.jpg/.jpeg).
    Prefers a file named `icon.<ext>`, otherwise picks the first image file directly
    inside `data/<building>/`.
    """
    data_root = (Path(data_dir) if data_dir is not None else Path(settings.GRAPH_DATA_DIR)).resolve()
    if not data_root.is_dir():
        return None

    folder = _resolve_building_folder(data_root, building_id)
    if folder is None:
        return None

    # Priority 1: explicit icon.<ext>
    for ext in ALLOWED_ICON_SUFFIXES:
        candidate = (folder / f"icon{ext}").resolve()
        if candidate.is_relative_to(data_root) and candidate.is_file():
            return candidate

    # Priority 2: any image file placed directly inside data/<building>/
    image_files = [
        f.resolve()
        for f in sorted(folder.iterdir())
        if f.is_file() and f.suffix.lower() in ALLOWED_ICON_SUFFIXES
    ]
    for candidate in image_files:
        if candidate.is_relative_to(data_root):
            return candidate

    return None
