"""
Centralized Region and CR Masking Definitions for Xee Analysis.

Provides easily editable mass boundaries for:
  - make_combine_workspace_slidingWindow_v2.py (region partitioning)
  - run_diagnostics_parallel.py (mass range filtering)
  - run_limits_parallel.py (mass range filtering)
  - plot_limits_result.py (plotting bounds and CR masking)
"""

import os
import json
import shutil
from pathlib import Path
from typing import Dict, Any, Tuple, List, Optional, Union

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "region_definitions.json"
CR_CONFIG_PATH = Path(__file__).resolve().parent / "cr_definitions.json"

FALLBACK_REGIONS = {
    "region0": {"min": 0.3, "max": 2.25, "min_limit": 0.3, "max_limit": 2.25},
    "region1": {"min": 2.25, "max": 6.45, "min_limit": 2.25, "max_limit": 6.45},
    "region2": {"min": 6.45, "max": 10.5, "min_limit": 6.45, "max_limit": 10.5},
}


def resolve_config_path(
    config_path: Optional[Union[str, Path]] = None,
) -> Path:
    """
    Resolve the path to the region definitions JSON file.
    Returns config_path if explicitly provided, else default scripts/utilities/region_definitions.json.
    """
    if config_path:
        p = Path(config_path)
        if p.exists():
            return p
    return DEFAULT_CONFIG_PATH


def backup_region_config(
    dest_dir: Union[str, Path],
    config_path: Optional[Union[str, Path]] = None,
    include_cr_definitions: bool = True,
) -> List[Path]:
    """
    Back up the active region definitions JSON (and optionally cr_definitions.json)
    to the target destination folder (e.g. output EOS folder).
    Returns list of destination Path objects created.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    src_cfg = resolve_config_path(config_path)
    backed_up = []

    if src_cfg.exists():
        target_cfg = dest / "region_definitions.json"
        try:
            if src_cfg.resolve() != target_cfg.resolve():
                shutil.copy2(src_cfg, target_cfg)
                backed_up.append(target_cfg)
                print(f">> Backed up region definitions to: {target_cfg}")
            else:
                backed_up.append(target_cfg)
        except Exception as e:
            print(f"WARNING: Could not back up region definitions to {target_cfg}: {e}")

    if include_cr_definitions and CR_CONFIG_PATH.exists():
        target_cr = dest / "cr_definitions.json"
        try:
            if CR_CONFIG_PATH.resolve() != target_cr.resolve():
                shutil.copy2(CR_CONFIG_PATH, target_cr)
                backed_up.append(target_cr)
                print(f">> Backed up CR definitions to: {target_cr}")
            else:
                backed_up.append(target_cr)
        except Exception as e:
            print(f"WARNING: Could not back up CR definitions to {target_cr}: {e}")

    return backed_up


def load_region_config(
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Load configuration from JSON, falling back to defaults if not found."""
    cfg_path = resolve_config_path(config_path)
    if cfg_path.exists():
        try:
            with open(cfg_path, "r") as f:
                return json.load(f)
        except Exception as e:
            print(f"WARNING: Could not parse {cfg_path} ({e}), using fallback region definitions.")
    return {"regions": FALLBACK_REGIONS}


def get_region_mass_ranges(
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Dict[str, float]]:
    """Return dictionary of {region_name: {'min': ..., 'max': ...}} for workspace creation."""
    cfg = load_region_config(config_path)
    regions = cfg.get("regions", FALLBACK_REGIONS)
    return {r: {"min": float(v["min"]), "max": float(v["max"])} for r, v in regions.items()}


def get_mass_region(
    mass: float,
    config_path: Optional[Union[str, Path]] = None,
) -> str:
    """Determine which region (region0, region1, region2) a given mass belongs to."""
    m = round(float(mass), 4)
    ranges = get_region_mass_ranges(config_path)
    # Check regions in order
    sorted_regions = sorted(ranges.items(), key=lambda x: x[1]["min"])
    for i, (rname, bounds) in enumerate(sorted_regions):
        is_last = (i == len(sorted_regions) - 1)
        if is_last:
            if m >= bounds["min"] - 1e-6:
                return rname
        else:
            if bounds["min"] - 1e-6 <= m <= bounds["max"] + 1e-6:
                return rname
    # Fallback heuristic
    if m <= 2.25:
        return "region0"
    elif m <= 6.45:
        return "region1"
    else:
        return "region2"


def get_mass_range(
    region: str,
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, float]:
    """
    Get mass range dictionary for a given region (used by run_limits_parallel and run_diagnostics_parallel).
    Returns dict with keys: 'min', 'max', 'min_limit', 'max_limit'.
    """
    cfg = load_region_config(config_path)
    regions = cfg.get("regions", FALLBACK_REGIONS)
    if region in regions:
        rdata = regions[region]
        return {
            "min": float(rdata.get("min", 0.0)),
            "max": float(rdata.get("max", 15.0)),
            "min_limit": float(rdata.get("min_limit", rdata.get("min", 0.0))),
            "max_limit": float(rdata.get("max_limit", rdata.get("max", 15.0))),
        }
    return {}


def get_limit_bounds(
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Tuple[float, float]]:
    """
    Get (min_limit, max_limit) tuple per region for plotting limits in plot_limits_result.py.
    """
    cfg = load_region_config(config_path)
    regions = cfg.get("regions", FALLBACK_REGIONS)
    return {
        r: (float(v.get("min_limit", v.get("min", 0.0))), float(v.get("max_limit", v.get("max", 15.0))))
        for r, v in regions.items()
    }


def _masks_from_defs(defs: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "name": k,
            "low": float(v["low"]),
            "high": float(v["high"]),
            "description": v.get("label", f"{k} CR [{v['low']}, {v['high']}] GeV"),
        }
        for k, v in defs.items()
    ]


def get_cr_masks(
    config_path: Optional[Union[str, Path]] = None,
) -> List[Dict[str, Any]]:
    """Return list of Control Region definitions used for plot masking, dynamically sourced from cr_definitions.json."""
    from cr_definitions import get_cr_definitions

    if config_path is not None:
        p = Path(config_path)
        if not p.exists():
            raise FileNotFoundError(f"Specified configuration file does not exist: {p}")
        if p.is_dir():
            cand = p / "cr_definitions.json"
            if cand.exists():
                return _masks_from_defs(get_cr_definitions(cand))
        elif p.is_file():
            try:
                with open(p, "r") as f:
                    data = json.load(f)
                if isinstance(data, dict) and any("low" in v for v in data.values() if isinstance(v, dict)):
                    return _masks_from_defs(data)
            except Exception:
                pass
            sibling_cr = p.parent / "cr_definitions.json"
            if sibling_cr.exists():
                return _masks_from_defs(get_cr_definitions(sibling_cr))
            parent_cr = p.parent.parent / "cr_definitions.json"
            if parent_cr.exists():
                return _masks_from_defs(get_cr_definitions(parent_cr))

    return _masks_from_defs(get_cr_definitions())


def is_in_cr(
    mass: float,
    config_path: Optional[Union[str, Path]] = None,
    allowed_crs: Optional[List[str]] = None,
) -> Tuple[bool, Optional[str]]:
    """
    Check if a mass value falls inside a control region.
    If allowed_crs is provided, only CRs in allowed_crs are checked (or excluded from unmasking).
    """
    masks = get_cr_masks(config_path)
    m = float(mass)
    for cr in masks:
        name = cr.get("name", "")
        if allowed_crs is not None and name not in allowed_crs:
            continue
        if float(cr["low"]) <= m <= float(cr["high"]):
            return True, name
    return False, None


# Pre-instantiated module-level variables for direct import
REGION_MASS_RANGES = get_region_mass_ranges()
LIMIT_BOUNDS = get_limit_bounds()
CR_MASKS = get_cr_masks()

if __name__ == "__main__":
    print("Loaded Region Definitions:")
    for reg, b in get_region_mass_ranges().items():
        lims = get_mass_range(reg)
        print(f"  {reg}: min={b['min']}, max={b['max']} | limits=[{lims['min_limit']}, {lims['max_limit']}]")
    print("\nCR Masking Intervals (for limit plotting):")
    for cr in get_cr_masks():
        print(f"  {cr['name']}: [{cr['low']}, {cr['high']}] GeV")
