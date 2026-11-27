#!/usr/bin/env python3

import argparse
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import uproot

script_dir = Path(__file__).resolve().parent
if str(script_dir) not in sys.path:
    sys.path.insert(0, str(script_dir))

try:
    from region_definitions import get_cr_masks
except ImportError:
    try:
        from scripts.utilities.region_definitions import get_cr_masks
    except ImportError:
        get_cr_masks = None


LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}


def is_in_masked_cr(mass_val, unmask_cr_args=None, regions_config=None):
    """Check if mass falls in a CR that should be masked/skipped when plotting."""
    if unmask_cr_args is not None:
        norm_unmask = [str(x).strip().lower() for x in unmask_cr_args]
        if len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask:
            return False, None
    else:
        norm_unmask = []

    if get_cr_masks is None:
        raise RuntimeError("region_definitions.get_cr_masks could not be imported.")
    all_masks = get_cr_masks(regions_config)

    for cr in all_masks:
        cname = cr.get("name", "").lower()
        if cname not in norm_unmask:
            if float(cr["low"]) <= mass_val <= float(cr["high"]):
                return True, cr.get("name", "")
    return False, None


def parse_file_info(path):
    name = path.name
    mass_match = re.search(r"\.mH([0-9]+\.?[0-9]*)(?:\.[0-9]+)?\.root$", name)
    kind_match = re.search(r"_(region[0-9]+)_(obs|toys)\.GoodnessOfFit", name)
    if not mass_match or not kind_match:
        return None, None, None
    return float(mass_match.group(1)), kind_match.group(1), kind_match.group(2)


def read_limit_values(root_path):
    try:
        p = Path(root_path)
        if not p.exists() or p.stat().st_size < 1000:
            return np.array([])
        with uproot.open(root_path) as f:
            if "limit" in f:
                tree = f["limit"]
                if "limit" in tree:
                    return tree["limit"].array(library="np")
    except Exception as e:
        print(f"WARNING: Skipping unreadable/corrupted ROOT file {root_path}: {e}")
    return np.array([])


def collect_gof(outfolder, era, regions):
    obs_map = {}
    toys_map = {}
    root_files = list((Path(outfolder) / f"inclusive_{era}").rglob("higgsCombine*.GoodnessOfFit.mH*.root"))
    for root_path in root_files:
        mass, region, kind = parse_file_info(root_path)
        if region not in regions or kind is None:
            continue
        values = read_limit_values(root_path)
        if values.size == 0:
            continue
        key = (region, mass)
        if kind == "obs":
            obs_map[key] = float(values[0])
        else:
            toys_map[key] = values.astype(float)

    return obs_map, toys_map


def compute_pvalues(obs_map, toys_map, regions, unmask_cr=None, regions_config=None):
    pvals = {region: [] for region in regions}
    gof_obs = {region: [] for region in regions}

    for (region, mass), obs in obs_map.items():
        if region not in regions:
            continue
        in_cr, cr_name = is_in_masked_cr(mass, unmask_cr, regions_config)
        if in_cr:
            continue
        toys = toys_map.get((region, mass))
        if toys is None or toys.size == 0:
            continue
        print(f"DEBUG: Region: {region}, Mass: {mass}, Obs: {obs}, Number of toys: {toys.size}")
        print(f"DEBUG: obs vs toys: obs={obs}, toys mean={toys.mean()}, toys std={toys.std()}")
        n_exceed = int(np.sum(toys >= obs))
        # When 0 toys exceed obs, bound empirical p-value by toy statistics (e.g. 0.5 / N_toys)
        pval = float(n_exceed) / float(toys.size) if n_exceed > 0 else 0.5 / float(toys.size)
        pvals[region].append((mass, pval))
        gof_obs[region].append((mass, obs))
    
    print("DEBUG: p-values by region:")
    for region in regions:
        print(f"  {region}:")
        for mass, pval in pvals[region]:
            print(f"    Mass: {mass}, p-value: {pval}")

    for region in regions:
        pvals[region] = sorted(pvals[region], key=lambda x: x[0])
        gof_obs[region] = sorted(gof_obs[region], key=lambda x: x[0])

    return pvals, gof_obs


def plot_curves(ax, data_by_region, regions, ylabel, region_boundaries, colors, unmask_cr=None, regions_config=None):
    for idx, region in enumerate(regions):
        pts = data_by_region.get(region, [])
        if not pts:
            continue
        masses = [m for m, _ in pts]
        values = [v for _, v in pts]

        # Break lines across gaps (e.g. CR gaps or step > 0.15 GeV)
        segments = []
        curr_m = [masses[0]]
        curr_v = [values[0]]
        for m, v in zip(masses[1:], values[1:]):
            if m - curr_m[-1] > 0.15:
                segments.append((curr_m, curr_v))
                curr_m = [m]
                curr_v = [v]
            else:
                curr_m.append(m)
                curr_v.append(v)
        if curr_m:
            segments.append((curr_m, curr_v))

        for s_idx, (seg_m, seg_v) in enumerate(segments):
            lbl = f"Region {region.split('region')[-1]}" if s_idx == 0 else None
            ax.plot(
                seg_m,
                seg_v,
                marker="o",
                linestyle="-",
                linewidth=1.5,
                markersize=4,
                color=colors[idx % len(colors)],
                label=lbl,
                zorder=5,
            )

    # Draw vertical region boundaries
    for boundary in region_boundaries:
        ax.axvline(boundary, color="#666666", linestyle="--", linewidth=1.0, zorder=3)

    # Draw gray bands for masked CRs
    norm_unmask = [str(x).strip().lower() for x in (unmask_cr or [])] if unmask_cr is not None else []
    unmask_all = (unmask_cr is not None and (len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask))
    if not unmask_all:
        if get_cr_masks is None:
            raise RuntimeError("region_definitions.get_cr_masks could not be imported.")
        all_masks = get_cr_masks(regions_config)
        for cr in all_masks:
            cname = cr.get("name", "").lower()
            if cname not in norm_unmask:
                ax.axvspan(float(cr["low"]), float(cr["high"]), color="lightgray", alpha=0.8, zorder=2)

    ax.set_axisbelow(False)
    ax.spines["bottom"].set_zorder(999)
    ax.spines["left"].set_zorder(999)
    ax.spines["top"].set_zorder(999)
    ax.spines["right"].set_zorder(999)

    ax.set_xlabel(r"$m_X$ [GeV]")
    ax.set_ylabel(ylabel)
    ax.legend(frameon=False)


def main():
    parser = argparse.ArgumentParser(description="Plot GoF p-values and observed GoF vs mass")
    parser.add_argument("--outfolder", required=True, help="Output folder for a single cat+era")
    parser.add_argument("--era", required=True, help="Era label")
    parser.add_argument("--cat", required=True, help="Category label")
    parser.add_argument("--regions", nargs="+", required=True, help="Regions to include")
    parser.add_argument("--fit-tag", default="", help="Optional fit tag for output name")
    parser.add_argument(
        "--region-boundaries",
        nargs="*",
        type=float,
        default=[],
        help="Optional mass boundaries between regions",
    )
    parser.add_argument(
        "--unmask_cr",
        "--unmask_crs",
        dest="unmask_cr",
        nargs="*",
        default=None,
        help="Do not mask/skip mass points in control regions when plotting.",
    )
    parser.add_argument(
        "--regions_config",
        type=str,
        default=None,
        help="Path to custom region definitions JSON (default: scripts/utilities/region_definitions.json)",
    )
    parser.add_argument(
        "--cr_definitions",
        "--cr_config",
        dest="cr_definitions",
        type=str,
        default=None,
        help="Path to custom CR definitions JSON (default: auto-detected from cards folder or scripts/utilities/cr_definitions.json)",
    )
    args = parser.parse_args()

    # Auto-resolve CR config path if not provided
    cr_cfg_resolved = args.cr_definitions
    if cr_cfg_resolved is None:
        cand = Path(args.outfolder).parent / "cr_definitions.json"
        if cand.exists():
            cr_cfg_resolved = str(cand)

    hep.style.use("CMS")
    obs_map, toys_map = collect_gof(args.outfolder, args.era, args.regions)
    pvals, gof_obs = compute_pvalues(obs_map, toys_map, args.regions, args.unmask_cr, cr_cfg_resolved or args.regions_config)

    colors = ["#5790fc", "#f89c20", "#e42536"]

    fig, ax = plt.subplots(figsize=(10, 10))
    plot_curves(ax, gof_obs, args.regions, "Observed GoF", args.region_boundaries, colors, args.unmask_cr, cr_cfg_resolved or args.regions_config)
    hep.cms.label("Preliminary", data=True, loc=0, ax=ax, com=13.6, lumi=LUMI_BY_ERA.get(args.era, None))
    fig.tight_layout()

    out_dir = Path(args.outfolder)
    out_dir.mkdir(parents=True, exist_ok=True)
    fit_tag = f"_{args.fit_tag}" if args.fit_tag else ""
    for ext in ["png", "pdf"]:
        gof_path = out_dir / f"gof_vs_mass_{args.era}{fit_tag}.{ext}"
        fig.savefig(gof_path)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 10))
    plot_curves(ax, pvals, args.regions, "GoF p-value", args.region_boundaries, colors, args.unmask_cr, cr_cfg_resolved or args.regions_config)
    ax.set_ylim(1e-9, 1.0)
    ax.set_yscale("log")

    hep.cms.label("Preliminary", data=True, loc=0, ax=ax, com=13.6, lumi=LUMI_BY_ERA.get(args.era, None))
    ax.axhline(0.05, color="red", linestyle=":", linewidth=1.0, label="p-value = 5%")
    fig.tight_layout()

    for ext in ["png", "pdf"]:
        pval_path = out_dir / f"gof_pvalue_vs_mass_{args.era}{fit_tag}.{ext}"
        fig.savefig(pval_path)
    plt.close(fig)


if __name__ == "__main__":
    main()
