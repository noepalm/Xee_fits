#!/usr/bin/env python3
"""
Best-fit r and uncertainty (sigma_r) Comparison Plotter across FitDiagnostics outputs.
Reads tree_fit_sb / fit_s from M*/fitDiagnostics_<cat>[_<fit_tag>]_<era>.root across multiple
folders/configurations using CLI syntax aligned with plot_limits_comparison.py.

Produces:
  1. Full-range summary (all regions): r/sigma_r, sigma_r (log), and sigma_r ratio
  2. Per-region plots (region0, region1, region2): best-fit r +- sigma_r (linear),
     sigma_r, and sigma_r ratio (so low/mid/high-mass scales are all cleanly readable).
"""

import argparse
import glob
import os
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import ROOT

ROOT.gROOT.SetBatch(True)
plt.style.use(hep.style.CMS)

BASE_SENSITIVITY_DIR = "/eos/home-n/npalmeri/www/DiElectron/sensitivity"

LUMI_MAP = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}

REGION_RANGES = {
    "region0": (0.3, 2.25),
    "region1": (2.25, 6.45),
    "region2": (6.45, 11.0),
}

COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b"]
MARKERS = ["o", "s", "^", "D", "v", "P"]

SCRIPT_DIR = Path(__file__).resolve().parent
UTILITIES_DIR = SCRIPT_DIR / "utilities"
for p in [str(SCRIPT_DIR), str(UTILITIES_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from region_definitions import get_cr_masks
except ImportError:
    try:
        from scripts.utilities.region_definitions import get_cr_masks
    except ImportError:
        get_cr_masks = None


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


def mass_is_selected(mass, selector):
    if not selector:
        return True
    if selector["mode"] == "range":
        return selector["min"] - 1e-6 <= mass <= selector["max"] + 1e-6
    return any(abs(mass - p) < 1e-6 for p in selector["points"])


def infer_cat_and_era(folder_path, cli_cat=None, cli_era=None):
    base = os.path.basename(os.path.normpath(folder_path))
    cat = cli_cat
    era = cli_era
    if "_" in base:
        parts = base.split("_", 1)
        if cat is None and parts[0] in ["inclusive", "etaCombination", "dRCombination", "eta", "dR"]:
            cat = parts[0]
        if era is None and parts[1] in LUMI_MAP:
            era = parts[1]
    if cat is None:
        cat = "inclusive"
    if era is None:
        for e in LUMI_MAP:
            if e in folder_path:
                era = e
                break
    if era is None:
        era = "allYears"
    return cat, era


def resolve_base_dir(folder):
    return folder if os.path.isabs(folder) else os.path.join(BASE_SENSITIVITY_DIR, folder)


def discover_masses_in_folder(base_dir):
    masses = set()
    if not os.path.isdir(base_dir):
        return []
    for entry in os.listdir(base_dir):
        full = os.path.join(base_dir, entry)
        if not os.path.isdir(full):
            continue
        m = re.match(r"^M([0-9]+(?:\.[0-9]+)?)$", entry)
        if m:
            masses.add(float(m.group(1)))
    if not masses and os.path.isdir(os.path.join(base_dir, "ee")):
        for entry in os.listdir(os.path.join(base_dir, "ee")):
            try:
                masses.add(float(entry))
            except ValueError:
                pass
    return sorted(masses)


def resolve_fit_file(folder, mass, fit_tag="", era=None, cat=None):
    base_dir = resolve_base_dir(folder)
    cat_name, era_name = infer_cat_and_era(base_dir, cat, era)
    tag_clean = "" if (fit_tag is None or str(fit_tag).strip().lower() in ["none", "nominal", "null", ""]) else str(fit_tag).strip()
    tag_label = "" if tag_clean == "" else f"_{tag_clean}"

    mass_names = []
    for fmt in [f"{mass:g}", f"{mass:.2f}", f"{mass:.1f}"]:
        if fmt not in mass_names:
            mass_names.append(fmt)

    for mn in mass_names:
        for mdir in [os.path.join(base_dir, f"M{mn}"), os.path.join(base_dir, "ee", mn)]:
            if not os.path.isdir(mdir):
                continue
            exact = os.path.join(mdir, f"fitDiagnostics_{cat_name}{tag_label}_{era_name}.root")
            if os.path.isfile(exact):
                return exact, cat_name, era_name
            if tag_label:
                pats = glob.glob(os.path.join(mdir, f"fitDiagnostics*{tag_label}*{era_name}*.root"))
            else:
                pats = glob.glob(os.path.join(mdir, f"fitDiagnostics_{cat_name}_{era_name}.root"))
            if pats:
                return sorted(pats)[0], cat_name, era_name
    return None, cat_name, era_name


def extract_r_from_fitdiag(fit_file):
    """
    Extract best-fit r, sigma_r_lo, sigma_r_hi, and flag if one-sided MINOS hit rMax/rMin.
    When MINOS fails on one side (e.g. fit_s asyErrHi == 0 -> tree rHiErr ~ 50), fall back to
    the valid side (or HESSE rErr) for plotting while preserving the symmetric fallback note.
    """
    f = ROOT.TFile.Open(str(fit_file), "READ")
    if not f or f.IsZombie():
        return None
    tree = f.Get("tree_fit_sb")
    if not tree or tree.GetEntries() <= 0:
        f.Close()
        return None
    tree.GetEntry(0)
    r_val = float(getattr(tree, "r", float("nan")))
    r_err = float(getattr(tree, "rErr", 0.0))
    r_lo = float(getattr(tree, "rLoErr", 0.0))
    r_hi = float(getattr(tree, "rHiErr", 0.0))

    fit_s = f.Get("fit_s")
    minos_lo_ok = r_lo > 0.0
    minos_hi_ok = r_hi > 0.0
    if fit_s:
        par = fit_s.floatParsFinal().find("r")
        if par:
            asym_lo = abs(float(par.getAsymErrorLo()))
            asym_hi = abs(float(par.getAsymErrorHi()))
            minos_lo_ok = asym_lo > 1e-6
            minos_hi_ok = asym_hi > 1e-6
            if asym_lo > 1e-6:
                r_lo = asym_lo
            if asym_hi > 1e-6:
                r_hi = asym_hi
            if float(par.getError()) > 1e-6 and r_err <= 0.0:
                r_err = float(par.getError())

    f.Close()

    one_sided_fallback = False
    if not minos_hi_ok:
        one_sided_fallback = True
        r_hi = r_lo if minos_lo_ok else r_err
    if not minos_lo_ok:
        one_sided_fallback = True
        r_lo = r_hi if minos_hi_ok else r_err

    if r_lo <= 0.0 and r_err > 0.0:
        r_lo = r_err
    if r_hi <= 0.0 and r_err > 0.0:
        r_hi = r_err

    sigma_avg = 0.5 * (r_lo + r_hi)
    return {
        "r": r_val,
        "r_lo": r_lo,
        "r_hi": r_hi,
        "sigma": sigma_avg,
        "fallback": one_sided_fallback,
    }


def split_contiguous_segments(masses, arrays_dict, max_step=0.15):
    if len(masses) == 0:
        return []
    segs = []
    start = 0
    for i in range(1, len(masses)):
        if masses[i] - masses[i - 1] > max_step:
            seg = {"masses": masses[start:i]}
            for k, arr in arrays_dict.items():
                seg[k] = arr[start:i]
            segs.append(seg)
            start = i
    seg = {"masses": masses[start:]}
    for k, arr in arrays_dict.items():
        seg[k] = arr[start:]
    segs.append(seg)
    return segs


def add_cr_shading(axes, x_min, x_max, regions_config=None):
    if get_cr_masks is None:
        return
    for cr in get_cr_masks(regions_config):
        lo, hi = float(cr["low"]), float(cr["high"])
        if lo <= x_max and hi >= x_min:
            for ax in axes:
                ax.axvspan(lo, hi, color="lightgray", alpha=0.6, zorder=1)


def make_r_comparison_plot(datasets, x_min, x_max, era, lumi_val, args, out_path, mode="allRegions", region_title=None):
    """
    mode='allRegions': 3 stacked pads: (1) r / sigma_r, (2) sigma_r [log], (3) sigma_r ratio
    mode='region':     3 stacked pads: (1) r +- sigma_r [linear], (2) sigma_r [log], (3) sigma_r ratio
    """
    fig, (ax_top, ax_mid, ax_bot) = plt.subplots(
        3, 1, figsize=(14, 13.5), sharex=True, gridspec_kw={"height_ratios": [2.2, 1.4, 1.0], "hspace": 0.08}
    )

    n_cfg = len(datasets)
    offsets = np.linspace(-0.008, 0.008, n_cfg) if n_cfg > 1 else [0.0]

    for idx, ds in enumerate(datasets):
        col = COLORS[idx % len(COLORS)]
        mk = MARKERS[idx % len(MARKERS)]
        m = ds["masses"]
        r = ds["r"]
        r_lo = ds["r_lo"]
        r_hi = ds["r_hi"]
        sig = ds["sigma"]

        in_win = (m >= x_min - 1e-4) & (m <= x_max + 1e-4)
        m = m[in_win]
        r = r[in_win]
        r_lo = r_lo[in_win]
        r_hi = r_hi[in_win]
        sig = sig[in_win]
        if len(m) == 0:
            continue

        segs = split_contiguous_segments(m, {"r": r, "r_lo": r_lo, "r_hi": r_hi, "sig": sig}, max_step=args.max_step)
        for s_idx, seg in enumerate(segs):
            sm = seg["masses"] + offsets[idx]
            lbl = ds["label"] if s_idx == 0 else None
            if mode == "allRegions":
                pull = np.where(seg["sig"] > 0, seg["r"] / seg["sig"], np.nan)
                ax_top.plot(sm, pull, marker=mk, markersize=5, linestyle="-", linewidth=1.6, color=col, label=lbl, zorder=5 + idx)
            else:
                ax_top.errorbar(
                    sm, seg["r"], yerr=[seg["r_lo"], seg["r_hi"]],
                    fmt=mk + "-", markersize=5, linewidth=1.4, capsize=3, elinewidth=1.3,
                    color=col, label=lbl, zorder=5 + idx,
                )
            ax_mid.plot(sm, seg["sig"], marker=mk, markersize=4.5, linestyle="-", linewidth=1.6, color=col, zorder=5 + idx)

    # Bottom pad: ratio of sigma_r (cfg[i] / cfg[0]) for i >= 1
    ref_m, ref_sig = datasets[0]["masses"], datasets[0]["sigma"]
    ax_bot.axhline(1.0, color="black", linestyle="--", linewidth=1.2)
    for idx in range(1, n_cfg):
        col = COLORS[idx % len(COLORS)]
        mk = MARKERS[idx % len(MARKERS)]
        m_i, sig_i = datasets[idx]["masses"], datasets[idx]["sigma"]
        cm, crat = [], []
        for mv, sv0 in zip(ref_m, ref_sig):
            if not (x_min - 1e-4 <= mv <= x_max + 1e-4) or sv0 <= 0:
                continue
            matches = np.where(np.abs(m_i - mv) < 1e-4)[0]
            if len(matches) > 0 and sig_i[matches[0]] > 0:
                cm.append(mv)
                crat.append(sig_i[matches[0]] / sv0)
        cm = np.array(cm)
        crat = np.array(crat)
        for s_idx, seg in enumerate(split_contiguous_segments(cm, {"rat": crat}, max_step=args.max_step)):
            lbl = f"{datasets[idx]['label']} / {datasets[0]['label']}" if s_idx == 0 else None
            ax_bot.plot(seg["masses"], seg["rat"], marker=mk, markersize=4.5, linestyle="-", linewidth=1.5, color=col, label=lbl, zorder=5)

    if args.sliding_window:
        add_cr_shading([ax_top, ax_mid, ax_bot], x_min, x_max, args.regions_config)

    ax_top.axhline(0.0, color="black", linestyle="--", linewidth=1.1, alpha=0.8)
    if mode == "allRegions":
        ax_top.set_ylabel(r"$\hat{r} / \sigma_r$")
        ax_top.set_ylim(-5.2, 5.2)
        for s_lvl in [-2, 2]:
            ax_top.axhline(s_lvl, color="gray", linestyle=":", linewidth=1.0, alpha=0.7)
    else:
        ax_top.set_ylabel(r"Best-fit $r \pm \sigma_r$")
        if args.ylim is not None:
            ax_top.set_ylim(args.ylim[0], args.ylim[1])
        elif args.ymin is not None or args.ymax is not None:
            ax_top.set_ylim(bottom=args.ymin, top=args.ymax)
        else:
            # Smart robust y-limits ignoring extreme edge blowups (e.g. M9.0 -9.6) when clipping
            vals_lo, vals_hi = [], []
            for ds in datasets:
                in_win = (ds["masses"] >= x_min - 1e-4) & (ds["masses"] <= x_max + 1e-4)
                if np.any(in_win):
                    vals_lo.extend((ds["r"][in_win] - ds["r_lo"][in_win]).tolist())
                    vals_hi.extend((ds["r"][in_win] + ds["r_hi"][in_win]).tolist())
            if vals_lo and vals_hi:
                lo_p = float(np.percentile(vals_lo, 3))
                hi_p = float(np.percentile(vals_hi, 97))
                lo_raw, hi_raw = float(np.min(vals_lo)), float(np.max(vals_hi))
                # Use full range unless extreme single-point blowup dominates >3x
                use_lo = lo_raw if abs(lo_raw) <= 2.5 * max(abs(lo_p), 0.5) else lo_p * 1.4
                use_hi = hi_raw if abs(hi_raw) <= 2.5 * max(abs(hi_p), 0.5) else hi_p * 1.4
                pad = 0.15 * max(use_hi - use_lo, 0.2)
                ax_top.set_ylim(use_lo - pad, use_hi + pad)

    ax_mid.set_yscale("log")
    ax_mid.set_ylabel(r"$\sigma_r$")
    ax_bot.set_ylabel(r"$\sigma_r$ Ratio")
    if args.ratio_ylim is not None:
        if len(args.ratio_ylim) == 1:
            ax_bot.set_ylim(0, abs(args.ratio_ylim[0]))
        else:
            ax_bot.set_ylim(args.ratio_ylim[0], args.ratio_ylim[1])
    else:
        ax_bot.set_ylim(0.5, 2.5)

    ax_bot.set_xlabel(r"$m_X$ [GeV]")
    ax_top.set_xlim(x_min, x_max)

    for ax in [ax_top, ax_mid, ax_bot]:
        ax.grid(alpha=0.35)

    ax_top.legend(loc="best", frameon=True)
    if n_cfg > 1:
        ax_bot.legend(loc="upper left", frameon=True, fontsize=12)

    label_kwargs = {"loc": 0, "data": True, "com": 13.6, "ax": ax_top, "lumi": lumi_val}
    if era == "allYears":
        label_kwargs["year"] = "2022+2023"
    hep.cms.label("Preliminary", **label_kwargs)
    if region_title:
        ax_mid.text(0.02, 0.85, region_title, transform=ax_mid.transAxes, fontsize=14, fontweight="bold")

    for ext in ["png", "pdf"]:
        p = Path(f"{out_path}.{ext}")
        p.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(p, bbox_inches="tight")
        print(f"Saved: {p}")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Compare best-fit r and sigma_r vs mass across FitDiagnostics outputs.")
    parser.add_argument("-i", "--input_folders", type=str, nargs="+", required=True, help="Input folders containing M*/fitDiagnostics_*.root")
    parser.add_argument("-f", "--fit_tags", type=str, nargs="*", default=[], help="Fit tags matching input_folders (use '' for nominal)")
    parser.add_argument("-l", "--labels", type=str, nargs="*", default=[], help="Legend labels matching input_folders")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output folder")
    parser.add_argument("-e", "--era", type=str, default=None, choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help="Era override")
    parser.add_argument("--cat", type=str, default=None, help="Category override")
    parser.add_argument("-r", "--regions", nargs="+", default=["region0", "region1", "region2"], choices=["region0", "region1", "region2"], help="Per-region plots to generate")
    parser.add_argument("-m", "--masses", "--mass", "--mass_select", "--mass_selector", "--points", dest="masses", type=str, default="", help="Optional mass selector ('min:max', 'm1,m2,m3', or 'm')")
    parser.add_argument("--mass_min", type=float, default=None, help="Minimum mass")
    parser.add_argument("--mass_max", type=float, default=None, help="Maximum mass")
    parser.add_argument("--max_step", type=float, default=0.15, help="Max mass step before breaking line segments")
    parser.add_argument("--ymin", type=float, default=None, help="Lower y-axis limit for r panel in per-region plots")
    parser.add_argument("--ymax", type=float, default=None, help="Upper y-axis limit for r panel in per-region plots")
    parser.add_argument("--ylim", type=float, nargs=2, default=None, metavar=("YMIN", "YMAX"), help="Y-axis limits for r panel in per-region plots")
    parser.add_argument("--ratio_ylim", type=float, nargs="+", default=None, help="Y-axis limits for bottom sigma_r ratio pad")
    parser.add_argument("--sliding_window", dest="sliding_window", action="store_true", default=True, help="Shade masked CRs (default: True)")
    parser.add_argument("--no_sliding_window", dest="sliding_window", action="store_false", help="Disable CR shading")
    parser.add_argument("--regions_config", type=str, default=None, help="Path to custom region definitions JSON")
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

    mass_selector = parse_mass_selector(args.masses)
    avail_masses = discover_masses_in_folder(resolve_base_dir(args.input_folders[0]))
    target_masses = [m for m in avail_masses if mass_is_selected(m, mass_selector)]
    if args.mass_min is not None:
        target_masses = [m for m in target_masses if m >= args.mass_min - 1e-6]
    if args.mass_max is not None:
        target_masses = [m for m in target_masses if m <= args.mass_max + 1e-6]

    datasets = []
    era_ref = None
    for folder, ftag, lbl in zip(args.input_folders, fit_tags, labels):
        ms, rs, r_los, r_his, sigs = [], [], [], [], []
        n_fallback = 0
        for mass in target_masses:
            fit_file, _, era_name = resolve_fit_file(folder, mass, ftag, era=args.era, cat=args.cat)
            if era_ref is None:
                era_ref = era_name
            if not fit_file:
                continue
            info = extract_r_from_fitdiag(fit_file)
            if not info:
                continue
            ms.append(mass)
            rs.append(info["r"])
            r_los.append(info["r_lo"])
            r_his.append(info["r_hi"])
            sigs.append(info["sigma"])
            if info["fallback"]:
                n_fallback += 1
        print(f">> [{lbl}] Loaded {len(ms)} mass points (one-sided MINOS fallback on {n_fallback} points)")
        datasets.append({
            "label": lbl,
            "masses": np.array(ms, dtype=float),
            "r": np.array(rs, dtype=float),
            "r_lo": np.array(r_los, dtype=float),
            "r_hi": np.array(r_his, dtype=float),
            "sigma": np.array(sigs, dtype=float),
        })

    if not any(len(d["masses"]) > 0 for d in datasets):
        raise RuntimeError("No valid FitDiagnostics points found.")

    era_ref = era_ref or "allYears"
    lumi_val = float(args.lumi) if args.lumi is not None else LUMI_MAP.get(era_ref, 58.6)
    tag_str = f"_{args.tag}" if args.tag else ""
    out_dir = Path(args.output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_m = np.concatenate([d["masses"] for d in datasets if len(d["masses"]) > 0])
    xmin_all = max(0.0, float(np.min(all_m)) - 0.25)
    xmax_all = float(np.max(all_m)) + 0.35

    # 1. Full-range summary (r/sigma_r, log sigma_r, ratio)
    make_r_comparison_plot(
        datasets, xmin_all, xmax_all, era_ref, lumi_val, args,
        out_dir / f"r_comparison_allRegions_{era_ref}{tag_str}",
        mode="allRegions",
    )

    # 2. Per-region plots (r +- sigma_r linear, log sigma_r, ratio)
    for reg in args.regions:
        r_lo, r_hi = REGION_RANGES[reg]
        reg_masses = [m for m in all_m if r_lo <= m <= r_hi]
        if not reg_masses:
            continue
        x_lo = max(0.2, min(reg_masses) - 0.15)
        x_hi = max(reg_masses) + 0.15
        make_r_comparison_plot(
            datasets, x_lo, x_hi, era_ref, lumi_val, args,
            out_dir / f"r_comparison_{reg}_{era_ref}{tag_str}",
            mode="region",
            region_title=reg,
        )


if __name__ == "__main__":
    main()
