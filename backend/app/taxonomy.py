import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from .config import BACKEND_DIR

TAXONOMY_PATH: Path = BACKEND_DIR / "taxonomy.json"


def _clean_key(name: str) -> str:
    return " ".join(name.split()).lower()


@lru_cache(maxsize=1)
def _load_sector_map() -> dict[str, str]:
    raw = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    mapping: dict[str, str] = {}
    for sector in raw.get("sectors", []):
        canonical = str(sector).strip()
        if canonical:
            mapping[_clean_key(canonical)] = canonical
    for alias, target in raw.get("aliases", {}).items():
        canonical = str(target).strip()
        key = _clean_key(str(alias))
        if key and canonical:
            mapping[key] = canonical
    return mapping


@lru_cache(maxsize=1)
def canonical_sectors() -> tuple[str, ...]:
    """Return the ordered tuple of canonical sector names."""
    raw = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    return tuple(str(s).strip() for s in raw.get("sectors", []) if str(s).strip())


def normalize_sector(name: str) -> str | None:
    """Resolve a sector name or alias to its canonical sector, or None if unknown."""
    if not isinstance(name, str):
        return None
    key = _clean_key(name)
    if not key:
        return None
    return _load_sector_map().get(key)


def normalize_sectors(names: Iterable[str]) -> list[str]:
    """Normalize and deduplicate sector names while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for name in names:
        canonical = normalize_sector(name)
        if canonical is not None and canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    return result
