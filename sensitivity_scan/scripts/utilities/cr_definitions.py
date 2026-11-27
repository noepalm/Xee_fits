"""
Centralized Control Region (CR) definitions and configuration for Xee analysis.

This module provides the single source of truth for all control region definitions,
boundaries, resonance parameters, and clipping intervals across:
  - scripts/utilities/fit_cr_regions.py (preliminary CR fits)
  - scripts/utilities/derive_sliding_window_sr.py (SR derivation & clipping)
  - make_combine_workspace_slidingWindow_v2.py (datacard and workspace creation)

All CR definitions are loaded dynamically from a JSON configuration file.
NO silent fallback dictionary is used. If the JSON file is missing, an explicit
FileNotFoundError is raised.
"""

import json
from pathlib import Path
from typing import Dict, Any, Tuple, List, Optional

LUMI_MAP = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
}

DEFAULT_JSON_PATH = Path(__file__).resolve().parent / "cr_definitions.json"
_ACTIVE_CONFIG_PATH: Path = None


def get_cr_definitions(config_path: Path = None) -> Dict[str, Dict[str, Any]]:
    """Return CR definitions dictionary from JSON.
    
    NO silent fallback dictionary is allowed.
    Raises FileNotFoundError if the JSON file cannot be found.
    """
    target = Path(config_path) if config_path is not None else (_ACTIVE_CONFIG_PATH or DEFAULT_JSON_PATH)
    if not target.exists():
        raise FileNotFoundError(
            f"CR configuration file does not exist: {target}. "
            f"No silent fallback dictionary is allowed; a valid JSON file must be provided."
        )
    with open(target, "r") as f:
        return json.load(f)


def set_cr_definitions_file(config_path: Path) -> Path:
    """Set the active CR definitions JSON path globally and refresh in-memory dictionary."""
    global _ACTIVE_CONFIG_PATH
    p = Path(config_path).resolve()
    if not p.exists():
        raise FileNotFoundError(
            f"CR configuration file does not exist: {p}. "
            f"Cannot set active CR definitions to a non-existent file."
        )
    _ACTIVE_CONFIG_PATH = p
    defs = get_cr_definitions(p)
    CR_DEFINITIONS.clear()
    CR_DEFINITIONS.update(defs)
    return _ACTIVE_CONFIG_PATH


def get_cr_ranges(config_path: Path = None) -> Dict[str, Tuple[float, float]]:
    """Return dictionary of {cr_name: (low, high)}."""
    defs = get_cr_definitions(config_path)
    return {k: (float(v["low"]), float(v["high"])) for k, v in defs.items()}


def get_clipping_intervals(config_path: Path = None) -> List[Tuple[float, float, str]]:
    """Return list of sorted (low, high, cr_name) intervals for SR clipping, derived directly from CR boundaries."""
    defs = get_cr_definitions(config_path)
    intervals = [(float(v["low"]), float(v["high"]), k) for k, v in defs.items()]
    intervals.sort(key=lambda x: x[0])
    return intervals


def get_cr_masks(config_path: Path = None) -> List[Dict[str, Any]]:
    """Return list of Control Region definitions used for plot masking, dynamically sourced from cr_definitions.json."""
    defs = get_cr_definitions(config_path)
    return [
        {
            "name": k,
            "low": float(v["low"]),
            "high": float(v["high"]),
            "description": v.get("label", f"{k} CR [{v['low']}, {v['high']}] GeV"),
        }
        for k, v in defs.items()
    ]


def is_in_cr(
    mass: float,
    config_path: Path = None,
    allowed_crs: Optional[List[str]] = None,
) -> Tuple[bool, Optional[str]]:
    """Check if mass falls in any active control region (from cr_definitions.json)."""
    masks = get_cr_masks(config_path)
    m = float(mass)
    for cr in masks:
        name = cr.get("name", "")
        if allowed_crs is not None and name not in allowed_crs:
            continue
        if float(cr["low"]) <= m <= float(cr["high"]):
            return True, name
    return False, None


# Dynamic module-level dictionary (populated directly from DEFAULT_JSON_PATH)
CR_DEFINITIONS: Dict[str, Dict[str, Any]] = get_cr_definitions()
CR_MASKS: List[Dict[str, Any]] = get_cr_masks()


if __name__ == "__main__":
    print(f"Active CR definitions loaded from: {_ACTIVE_CONFIG_PATH or DEFAULT_JSON_PATH}")
    for name, (lo, hi) in get_cr_ranges().items():
        print(f"  - {name}: [{lo:.3f}, {hi:.3f}] GeV (continuum: {CR_DEFINITIONS[name].get('continuum_type', 'unspecified')})")
