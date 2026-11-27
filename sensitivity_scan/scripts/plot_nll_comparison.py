#!/usr/bin/env python3
"""
1D NLL Scan (-2 Delta ln L vs r) Comparison Plotter.
Overlays MultiDimFit grid NLL scans across multiple folders/configurations
separately for each requested mass point, using CLI syntax aligned with
plot_limits_comparison.py and plot_fit_debug_comparison__slidingWindow.py.
"""

import argparse
import glob
import math
import os
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import ROOT
from scipy.interpolate import PchipInterpolator

ROOT.gROOT.SetBatch(True)
plt.style.use(hep.style.CMS)

BASE_SENSITIVITY_DIR = "/eos/home-n/npalmeri/www/DiElectron/sensitivity"
BASE_CARDS_DIR = "/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/cards"

LUMI_MAP = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}

COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b"]
MARKERS = ["o", "s", "^", "D", "v", "P"]

SCRIPT_DIR = Path(__file__).resolve().parent
UTILITIES_DIR = SCRIPT_DIR / "utilities"
for p in [str(SCRIPT_DIR), str(UTILITIES_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from region_definitions import get_region_mass_ranges
except ImportError:
    try:
        from scripts.utilities.region_definitions import get_region_mass_ranges
    except ImportError:
        get_region_mass_ranges = None


def parse_mass_selector(selector):
    if not selector:
        return None
    s = selector.strip()
    if not s:
        return None
    if ":" in s:
        parts = [p.strip() for p in s.split(":")]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"Invalid mass range syntax: '{selector}'. Expected 'min:max'.")
        m_min, m_max = float(parts[0]), float(parts[1])
        if m_min > m_max:
            m_min, m_max = m_max, m_min
        return {"mode": "range", "min": m_min, "max": m_max}
    if "," in s:
        values = [v.strip() for v in s.split(",") if v.strip()]
        if not values:
            raise ValueError(f"Invalid mass list syntax: '{selector}'.")
        return {"mode": "list", "points": sorted({float(v) for v in values})}
    return {"mode": "list", "points": [float(s)]}


def infer_regions_for_mass(mass, regions_config=None):
    if get_region_mass_ranges is not None:
        ranges = get_region_mass_ranges(regions_config)
        matches = [
            reg for reg, cfg in ranges.items()
            if cfg.get("min_limit", cfg["min"]) - 1e-4 <= mass <= cfg.get("max_limit", cfg["max"]) + 1e-4
        ]
        if matches:
            return matches
    if mass <= 2.25:
        return ["region0"]
    if mass <= 6.45:
        return ["region1"]
    return ["region2"]


def infer_folder_metadata(folder, cli_era=None):
    """
    Parse folder inputs like:
      - '261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears'
      - '/eos/.../sensitivity/261123/fitDiagnostics_grid_data_.../mu0/inclusive_2022'
      - '261123/cards_region1_data_envelope_allCorrections_binned'
    Returns (folder_tag, card_tag, era, direct_cards_dir).
    """
    norm = os.path.normpath(folder)
    era = cli_era
    if era is None:
        for e in LUMI_MAP:
            if norm.endswith(f"_{e}") or f"_{e}/" in norm:
                era = e
                break
    if era is None:
        era = "allYears"

    if os.path.isdir(norm) and os.path.isdir(os.path.join(norm, "ee")):
        return None, None, era, norm

    parts = norm.split("/")
    folder_tag = None
    card_tag = None
    for i, part in enumerate(parts):
        if part.startswith("fitDiagnostics_grid_"):
            card_tag = part[len("fitDiagnostics_grid_"):]
            if card_tag.startswith("data_"):
                card_tag = card_tag[len("data_"):]
            if i > 0:
                folder_tag = parts[i - 1]
            break
        if part.startswith("cards_"):
            m = re.match(r"^cards_region\d+_(?:data_)?(.+)$", part)
            if m:
                card_tag = m.group(1)
            if i > 0:
                folder_tag = parts[i - 1]
            break

    return folder_tag, card_tag, era, None


def resolve_nll_root(folder, mass, scan_tag="", era=None, regions_config=None):
    """Find valid closed MultiDimFit NLL scan ROOT file for a given configuration and mass."""
    folder_tag, card_tag, era_name, direct_cards = infer_folder_metadata(folder, cli_era=era)
    mass_names = []
    for fmt in [f"{mass:g}", f"{mass:.2f}", f"{mass:.1f}"]:
        if fmt not in mass_names:
            mass_names.append(fmt)

    tag_clean = "" if (scan_tag is None or str(scan_tag).strip().lower() in ["none", "nominal", "null", ""]) else str(scan_tag).strip()
    tag_str = f"_{tag_clean}" if tag_clean else ""

    candidate_dirs = []
    if direct_cards:
        for mn in mass_names:
            candidate_dirs.append(os.path.join(direct_cards, "ee", mn))
    elif folder_tag and card_tag:
        regs = infer_regions_for_mass(mass, regions_config) + ["region0", "region1", "region2"]
        seen_regs = []
        for r in regs:
            if r not in seen_regs:
                seen_regs.append(r)
        for r in seen_regs:
            for ctag in ([card_tag, card_tag.replace("_binned", "")] if card_tag.endswith("_binned") else [f"{card_tag}_binned", card_tag]):
                for mn in mass_names:
                    candidate_dirs.append(os.path.join(BASE_CARDS_DIR, folder_tag, f"cards_{r}_data_{ctag}", "ee", mn))

    if era_name == "allYears":
        root_names = [
            f"higgsCombine.nll_scan_sb{tag_str}.MultiDimFit.mH120.root",
            f"higgsCombine.nll_scan_sb_allYears{tag_str}.MultiDimFit.mH120.root",
        ]
    else:
        root_names = [
            f"higgsCombine.nll_scan_sb_{era_name}{tag_str}.MultiDimFit.mH120.root",
        ]

    for mdir in candidate_dirs:
        if not os.path.isdir(mdir):
            continue
        for rname in root_names:
            cand = os.path.join(mdir, rname)
            if os.path.isfile(cand) and os.path.getsize(cand) > 500:
                f_chk = ROOT.TFile.Open(cand, "READ")
                ok = bool(f_chk and not f_chk.IsZombie() and not f_chk.TestBit(ROOT.TFile.kRecovered) and f_chk.Get("limit"))
                if f_chk:
                    f_chk.Close()
                if ok:
                    return cand, era_name
    return None, era_name


def read_nll_scan(root_path, poi="r", y_cut=25.0):
    """Extract sorted (r, 2*deltaNLL) points, best-fit r, and 1sigma/2sigma crossings."""
    f = ROOT.TFile.Open(str(root_path), "READ")
    if not f or f.IsZombie():
        raise RuntimeError(f"Cannot open {root_path}")
    tree = f.Get("limit")
    if not tree:
        f.Close()
        raise RuntimeError(f"No 'limit' tree in {root_path}")

    pts = []
    for i in range(tree.GetEntries()):
        tree.GetEntry(i)
        if getattr(tree, "quantileExpected", 0.0) <= -1.5:
            continue
        rx = float(getattr(tree, poi))
        dnll = 2.0 * float(getattr(tree, "deltaNLL", 0.0))
        if math.isfinite(rx) and math.isfinite(dnll):
            pts.append((rx, dnll))
    f.Close()

    if len(pts) < 3:
        raise RuntimeError(f"Insufficient points ({len(pts)}) in {root_path}")

    # Sort by r and deduplicate close x values (keeping smallest 2*deltaNLL)
    pts.sort(key=lambda p: p[0])
    dedup = []
    for rx, yv in pts:
        if dedup and abs(rx - dedup[-1][0]) < 1e-7:
            if yv < dedup[-1][1]:
                dedup[-1] = (rx, yv)
        else:
            dedup.append((rx, yv))

    x_arr = np.array([p[0] for p in dedup], dtype=float)
    y_arr = np.array([p[1] for p in dedup], dtype=float)

    # Shift minimum strictly to 0 if tiny numerical offset exists
    min_y = float(np.min(y_arr))
    if min_y < 0 or min_y > 1e-6:
        y_arr = y_arr - min_y

    best_idx = int(np.argmin(y_arr))
    best_r = float(x_arr[best_idx])

    # Remove extreme outliers for spline/display if requested
    if y_cut is not None:
        keep = y_arr <= y_cut
        x_plot = x_arr[keep]
        y_plot = y_arr[keep]
    else:
        x_plot, y_plot = x_arr, y_arr

    # Compute dense shape-preserving curve without cubic overshoot across gaps
    if len(x_plot) >= 4:
        cs = PchipInterpolator(x_plot, y_plot)
        x_dense = np.linspace(x_plot[0], x_plot[-1], 600)
        y_dense = np.maximum(cs(x_dense), 0.0)
    else:
        x_dense = x_plot
        y_dense = y_plot

    def find_crossings(level):
        crosses = []
        for k in range(len(x_dense) - 1):
            y1, y2 = y_dense[k] - level, y_dense[k + 1] - level
            if y1 == 0.0:
                crosses.append(float(x_dense[k]))
            elif y1 * y2 < 0.0:
                frac = -y1 / (y2 - y1)
                crosses.append(float(x_dense[k] + frac * (x_dense[k + 1] - x_dense[k])))
        lo_cands = [c for c in crosses if c < best_r]
        hi_cands = [c for c in crosses if c > best_r]
        err_lo = (best_r - lo_cands[-1]) if lo_cands else None
        err_hi = (hi_cands[0] - best_r) if hi_cands else None
        return err_lo, err_hi

    err1_lo, err1_hi = find_crossings(1.0)
    return {
        "x": x_plot,
        "y": y_plot,
        "x_dense": x_dense,
        "y_dense": y_dense,
        "best_r": best_r,
        "err_lo": err1_lo,
        "err_hi": err1_hi,
    }


def plot_nll_mass_overlay(mass, entries, era_ref, args, out_dir):
    mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"
    fig, ax = plt.subplots(figsize=(11, 8))

    all_x = np.concatenate([e["scan"]["x"] for e in entries])
    all_y = np.concatenate([e["scan"]["y"] for e in entries])

    for idx, e in enumerate(entries):
        col = COLORS[idx % len(COLORS)]
        mk = MARKERS[idx % len(MARKERS)]
        sc = e["scan"]

        if sc["err_lo"] is not None and sc["err_hi"] is not None:
            interval = f"$\\hat{{r}} = {sc['best_r']:+.2f}^{{+{sc['err_hi']:.2f}}}_{{-{sc['err_lo']:.2f}}}$"
        elif sc["err_lo"] is not None:
            interval = f"$\\hat{{r}} = {sc['best_r']:+.2f}_{{-{sc['err_lo']:.2f}}}$"
        elif sc["err_hi"] is not None:
            interval = f"$\\hat{{r}} = {sc['best_r']:+.2f}^{{+{sc['err_hi']:.2f}}}$"
        else:
            interval = f"$\\hat{{r}} = {sc['best_r']:+.2f}$"

        ax.plot(sc["x_dense"], sc["y_dense"], color=col, linewidth=2.2, label=f"{e['label']} ({interval})", zorder=4 + idx)
        ax.plot(sc["x"], sc["y"], marker=mk, markersize=4.5, linestyle="None", color=col, alpha=0.85, zorder=5 + idx)

    y_max = args.ymax if args.ymax is not None else min(max(float(np.max(all_y)) * 1.1, 6.0), 12.0)
    y_min = args.ymin if args.ymin is not None else 0.0
    ax.set_ylim(y_min, y_max)

    x_min = args.xmin if args.xmin is not None else float(np.min(all_x))
    x_max = args.xmax if args.xmax is not None else float(np.max(all_x))
    ax.set_xlim(x_min, x_max)

    # 1sigma, 2sigma, 3sigma reference lines
    for lvl, txt in [(1.0, r"1$\sigma$"), (4.0, r"2$\sigma$"), (9.0, r"3$\sigma$")]:
        if lvl < y_max:
            ax.axhline(lvl, color="gray", linestyle="--", linewidth=1.1, alpha=0.8)
            ax.text(x_max - 0.02 * (x_max - x_min), lvl + 0.018 * (y_max - y_min), txt, color="gray", ha="right", va="bottom", fontsize=13)

    ax.set_xlabel(r"Signal strength $\mu$", fontsize=16)
    ax.set_ylabel(r"$-2\Delta \ln L$", fontsize=16)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper center", frameon=True, fontsize=13)

    lumi_val = float(args.lumi) if args.lumi is not None else LUMI_MAP.get(era_ref, 58.6)
    label_kwargs = {"loc": 0, "data": True, "com": 13.6, "ax": ax, "lumi": lumi_val}
    if era_ref == "allYears":
        label_kwargs["year"] = "2022+2023"
    hep.cms.label("Preliminary", **label_kwargs)
    ax.text(0.03, 0.90, rf"$m_X = {mass_str}\ \mathrm{{GeV}}$", transform=ax.transAxes, fontsize=15, fontweight="bold")

    out_dir.mkdir(parents=True, exist_ok=True)
    tag_str = f"_{args.tag}" if args.tag else ""
    for ext in ["png", "pdf"]:
        out_path = out_dir / f"nll_comparison_M{mass_str}{tag_str}_{era_ref}.{ext}"
        fig.savefig(out_path, bbox_inches="tight")
        print(f"Saved: {out_path}")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Overlay 1D NLL scans across multiple configurations for selected mass points.")
    parser.add_argument("-i", "--input_folders", type=str, nargs="+", required=True, help="Input folders (www/.../inclusive_<era> or cards/...)")
    parser.add_argument("-f", "--fit_tags", type=str, nargs="*", default=[], help="Scan tags matching input_folders (e.g. '' 'freezeSysts' 'chebyshev')")
    parser.add_argument("-l", "--labels", type=str, nargs="*", default=[], help="Legend labels matching input_folders")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output folder")
    parser.add_argument("-m", "--masses", "--mass", "--mass_select", "--mass_selector", "--points", dest="masses", type=str, required=True, help="Mass list ('1.3,2.0,2.5') or single mass ('1.3')")
    parser.add_argument("-e", "--era", type=str, default=None, choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help="Era override")
    parser.add_argument("--regions_config", type=str, default=None, help="Optional custom region_definitions.json")
    parser.add_argument("--poi", type=str, default="r", help="POI branch name (default: r)")
    parser.add_argument("--xmin", type=float, default=None, help="Optional x-axis min")
    parser.add_argument("--xmax", type=float, default=None, help="Optional x-axis max")
    parser.add_argument("--ymin", type=float, default=None, help="Optional y-axis min")
    parser.add_argument("--ymax", type=float, default=None, help="Optional y-axis max")
    parser.add_argument("--y_cut", type=float, default=25.0, help="Drop scan points with 2*deltaNLL > y_cut (default: 25.0)")
    parser.add_argument("--lumi", type=str, default=None, help="Luminosity override in fb^-1")
    parser.add_argument("--tag", type=str, default="", help="Tag suffix for output filenames")

    args = parser.parse_args()
    n_in = len(args.input_folders)
    fit_tags = args.fit_tags if args.fit_tags else [""] * n_in
    if len(fit_tags) != n_in:
        raise ValueError("If --fit_tags is provided, its length must match --input_folders (use '' for nominal).")

    if args.labels:
        if len(args.labels) != n_in:
            raise ValueError("If --labels is provided, its length must match --input_folders.")
        labels = args.labels
    else:
        basenames = [os.path.basename(os.path.normpath(f)) for f in args.input_folders]
        labels = basenames if len(set(basenames)) == len(basenames) else [f.strip("/").split("/")[0] for f in args.input_folders]

    selector = parse_mass_selector(args.masses)
    if not selector or selector["mode"] != "list":
        raise ValueError("Please provide an explicit mass or comma-separated list of masses (e.g. -m 1.3,2.0,2.5).")
    target_masses = selector["points"]

    out_dir = Path(args.output_folder)
    for mass in target_masses:
        entries = []
        era_ref = None
        missing = False
        for folder, ftag, lbl in zip(args.input_folders, fit_tags, labels):
            rfile, era_name = resolve_nll_root(folder, mass, scan_tag=ftag, era=args.era, regions_config=args.regions_config)
            if era_ref is None:
                era_ref = era_name
            if not rfile:
                print(f"!! [M{mass:g}] Missing NLL scan ROOT file for '{lbl}' ({folder}, tag='{ftag}', era={era_name})")
                missing = True
                break
            try:
                scan = read_nll_scan(rfile, poi=args.poi, y_cut=args.y_cut)
            except Exception as exc:
                print(f"!! [M{mass:g}] Failed reading {rfile}: {exc}")
                missing = True
                break
            entries.append({"label": lbl, "file": rfile, "scan": scan})

        if missing or not entries:
            continue
        plot_nll_mass_overlay(mass, entries, era_ref or "allYears", args, out_dir)


if __name__ == "__main__":
    main()
