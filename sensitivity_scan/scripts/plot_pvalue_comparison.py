#!/usr/bin/env python3
"""
Comparison Plotter for p-value and Significance Scans.
Compares pvalues_observed_*.pkl / significances_observed_*.pkl across multiple
folders / configurations with CLI syntax aligned with plot_limits_comparison.py.
"""

import argparse
import os
import pickle
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import ROOT

plt.style.use(hep.style.CMS)

BASE_SENSITIVITY_DIR = "/eos/home-n/npalmeri/www/DiElectron/sensitivity"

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


def is_in_masked_cr(mass_val, unmask_cr_args=None, regions_config=None):
    if unmask_cr_args is not None:
        norm_unmask = [str(x).strip().lower() for x in unmask_cr_args]
        if len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask:
            return False, None
    else:
        norm_unmask = []

    if get_cr_masks is None:
        return False, None
    all_masks = get_cr_masks(regions_config)
    for cr in all_masks:
        cname = cr.get("name", "").lower()
        if cname not in norm_unmask:
            if float(cr["low"]) <= mass_val <= float(cr["high"]):
                return True, cr.get("name", "")
    return False, None


def split_contiguous_segments(masses, values, max_step=0.15):
    if len(masses) == 0:
        return []
    segments = []
    start = 0
    for i in range(1, len(masses)):
        if masses[i] - masses[i - 1] > max_step:
            segments.append((masses[start:i], values[start:i]))
            start = i
    segments.append((masses[start:], values[start:]))
    return segments


def resolve_pvalue_pkl(folder, era, fit_tag="", signed=False, plot_type="pvalue"):
    """Locate pvalues_observed_*.pkl or significances_observed_*.pkl inside folder (or sibling pvalue/)."""
    base_dir = Path(folder) if os.path.isabs(folder) else (Path(BASE_SENSITIVITY_DIR) / folder)
    tag_clean = "" if (fit_tag is None or str(fit_tag).strip().lower() in ["none", "nominal", "null", ""]) else str(fit_tag).strip()
    tag_suffix = f"_{tag_clean}" if tag_clean else ""
    signed_str = "_signed" if signed else ""

    prefix = "significances" if plot_type == "significance" else "pvalues"
    alt_prefix = "pvalues" if plot_type == "significance" else "significances"

    search_dirs = [
        base_dir,
        base_dir / "pvalue",
        base_dir.parent / "pvalue",
    ]
    if tag_clean:
        search_dirs.insert(0, base_dir / f"pvalue_{tag_clean}")
        search_dirs.insert(1, base_dir.parent / f"pvalue_{tag_clean}")

    filenames = [
        f"{prefix}_observed{signed_str}{tag_suffix}_{era}.pkl",
        f"{prefix}_observed{signed_str}_{era}{tag_suffix}.pkl",
        f"{alt_prefix}_observed{signed_str}{tag_suffix}_{era}.pkl",
        f"{alt_prefix}_observed{signed_str}_{era}{tag_suffix}.pkl",
    ]

    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for fname in filenames:
            cand = sdir / fname
            if cand.is_file():
                return cand
    return None


def load_series(pkl_path, plot_type, max_sigma, sliding_window, unmask_cr, regions_config, mass_selector, mass_min, mass_max):
    with open(pkl_path, "rb") as f:
        data = pickle.load(f)

    masses = np.array(data["masses"], dtype=float)
    if plot_type == "significance":
        values = np.array(data.get("significances", data.get("pvalues")), dtype=float)
    else:
        values = np.array(data.get("pvalues", data.get("significances")), dtype=float)

    order = np.argsort(masses)
    masses = masses[order]
    values = values[order]

    # Mass range and selector filters
    mask = masses <= 10.0
    if mass_min is not None:
        mask &= masses >= mass_min - 1e-6
    if mass_max is not None:
        mask &= masses <= mass_max + 1e-6
    if mass_selector is not None:
        mask &= np.array([mass_is_selected(m, mass_selector) for m in masses], dtype=bool)
    masses = masses[mask]
    values = values[mask]

    # Outlier filtering
    if plot_type == "significance":
        valid = np.isfinite(values) & (np.abs(values) <= max_sigma)
    else:
        min_pval = float(ROOT.Math.normal_cdf_c(max_sigma))
        valid = np.isfinite(values) & (values >= min_pval) & (values <= 1.0)
    masses = masses[valid]
    values = values[valid]

    if sliding_window and len(masses) > 0:
        cr_keep = np.array([not is_in_masked_cr(m, unmask_cr, regions_config)[0] for m in masses], dtype=bool)
        masses = masses[cr_keep]
        values = values[cr_keep]

    return masses, values


def plot_comparison(plot_type, datasets, args, out_dir):
    if args.ratio and len(datasets) >= 2:
        fig, (ax, ratio_ax) = plt.subplots(
            2, 1, figsize=(14, 12.5), sharex=True, gridspec_kw={"height_ratios": [3, 1], "hspace": 0.08}
        )
    else:
        fig, ax = plt.subplots(figsize=(14, 10))
        ratio_ax = None

    all_masses = np.concatenate([d["masses"] for d in datasets if len(d["masses"]) > 0])
    if len(all_masses) == 0:
        print(f"!! No valid mass points to plot for {plot_type}.")
        plt.close(fig)
        return

    x_min = max(0.0, float(np.min(all_masses)) - 0.3) if args.mass_min is None else args.mass_min - 0.1
    x_max = float(np.max(all_masses)) + 0.5 if args.mass_max is None else args.mass_max + 0.1

    for idx, ds in enumerate(datasets):
        col = COLORS[idx % len(COLORS)]
        mk = MARKERS[idx % len(MARKERS)]
        segs = split_contiguous_segments(ds["masses"], ds["values"], max_step=args.max_step)
        for s_idx, (sm, sv) in enumerate(segs):
            ax.plot(
                sm, sv,
                marker=mk, markersize=5.5, linestyle="-", linewidth=1.8,
                color=col, label=(ds["label"] if s_idx == 0 else None), zorder=5 + idx,
            )

    # CR shading
    if args.sliding_window and get_cr_masks is not None:
        all_masks = get_cr_masks(args.regions_config)
        norm_unmask = [str(x).strip().lower() for x in (args.unmask_cr or [])] if args.unmask_cr is not None else []
        unmask_all = (args.unmask_cr is not None and (len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask))
        if not unmask_all:
            for cr in all_masks:
                if cr.get("name", "").lower() not in norm_unmask:
                    if float(cr["low"]) <= x_max and float(cr["high"]) >= x_min:
                        ax.axvspan(float(cr["low"]), float(cr["high"]), color="lightgray", alpha=0.8, zorder=2)
                        if ratio_ax is not None:
                            ratio_ax.axvspan(float(cr["low"]), float(cr["high"]), color="lightgray", alpha=0.8, zorder=2)

    ax.set_xlim(x_min, x_max)

    if plot_type == "pvalue":
        ax.set_ylabel("p-value")
        ax.set_yscale("log")
        min_pval = float(ROOT.Math.normal_cdf_c(args.max_sigma))
        ax.set_ylim(min_pval * 0.5, 1.2)
        for sigma in [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]:
            pval = float(ROOT.Math.normal_cdf_c(sigma))
            ax.axhline(pval, color="gray", linestyle="--", linewidth=1.0, alpha=0.7)
            ax.text(1.01, pval, f"{sigma}$\\sigma$", color="gray", va="center", transform=ax.get_yaxis_transform(), fontsize=13)
    else:
        ax.set_ylabel("Significance [$\\sigma$]")
        is_signed = args.signed or any(np.any(d["values"] < 0) for d in datasets if len(d["values"]) > 0)
        bound = args.max_sigma + 0.5
        if is_signed:
            ax.set_ylim(-bound, bound)
            ax.axhline(0, color="gray", linestyle="-", linewidth=1.2, alpha=0.8)
            for sigma in [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]:
                ax.axhline(sigma, color="gray", linestyle="--", linewidth=1.0, alpha=0.6)
                ax.text(1.01, sigma, f"+{sigma}$\\sigma$", color="gray", va="center", transform=ax.get_yaxis_transform(), fontsize=13)
                ax.axhline(-sigma, color="gray", linestyle="--", linewidth=1.0, alpha=0.6)
                ax.text(1.01, -sigma, f"-{sigma}$\\sigma$", color="gray", va="center", transform=ax.get_yaxis_transform(), fontsize=13)
        else:
            ax.set_ylim(0.0, bound)
            for sigma in [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]:
                ax.axhline(sigma, color="gray", linestyle="--", linewidth=1.0, alpha=0.6)
                ax.text(1.01, sigma, f"{sigma}$\\sigma$", color="gray", va="center", transform=ax.get_yaxis_transform(), fontsize=13)

    # Optional main-pad ylim override
    y_lo, y_hi = (args.ylim[0], args.ylim[1]) if args.ylim is not None else (None, None)
    if args.ymin is not None:
        y_lo = args.ymin
    if args.ymax is not None:
        y_hi = args.ymax
    if y_lo is not None or y_hi is not None:
        ax.set_ylim(bottom=y_lo, top=y_hi)

    ax.grid(alpha=0.35)
    ax.legend(loc="best", frameon=True)

    lumi_val = float(args.lumi) if args.lumi is not None else LUMI_MAP.get(args.era, 58.6)
    label_kwargs = {"loc": 0, "data": True, "com": 13.6, "ax": ax, "lumi": lumi_val}
    if args.era == "allYears":
        label_kwargs["year"] = "2022+2023"
    hep.cms.label("Preliminary", **label_kwargs)

    # Optional comparison bottom pad (cfg[1] / cfg[0] for pvalue; cfg[1] - cfg[0] for significance)
    if ratio_ax is not None:
        m0, v0 = datasets[0]["masses"], datasets[0]["values"]
        m1, v1 = datasets[1]["masses"], datasets[1]["values"]
        common_m = []
        comp_vals = []
        for mv, val0 in zip(m0, v0):
            matches = np.where(np.abs(m1 - mv) < 1e-4)[0]
            if len(matches) == 0:
                continue
            val1 = v1[matches[0]]
            if plot_type == "pvalue":
                if val0 > 0:
                    common_m.append(mv)
                    comp_vals.append(val1 / val0)
            else:
                common_m.append(mv)
                comp_vals.append(val1 - val0)

        common_m = np.array(common_m, dtype=float)
        comp_vals = np.array(comp_vals, dtype=float)

        ref_line = 1.0 if plot_type == "pvalue" else 0.0
        ratio_ax.axhline(ref_line, color="black", linestyle="--", linewidth=1.2)
        for sm, sv in split_contiguous_segments(common_m, comp_vals, max_step=args.max_step):
            ratio_ax.plot(sm, sv, marker="o", markersize=4.5, linestyle="-", color="black", zorder=5)

        if plot_type == "pvalue":
            ratio_ax.set_ylabel(f"{datasets[1]['label']} / {datasets[0]['label']}", fontsize=13)
            if args.ratio_ylim is None:
                ratio_ax.set_yscale("log")
        else:
            ratio_ax.set_ylabel(f"$\\Delta\\sigma$ ({datasets[1]['label']} - {datasets[0]['label']})", fontsize=13)

        if args.ratio_ylim is not None:
            if len(args.ratio_ylim) == 1:
                v = abs(args.ratio_ylim[0])
                ratio_ax.set_ylim(-v, v)
            else:
                ratio_ax.set_ylim(args.ratio_ylim[0], args.ratio_ylim[1])

        ratio_ax.set_xlabel("$m_X$ [GeV]")
        ratio_ax.set_xlim(x_min, x_max)
        ratio_ax.grid(alpha=0.35)
    else:
        ax.set_xlabel("$m_X$ [GeV]")

    out_dir = Path(args.output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag_str = f"_{args.tag}" if args.tag else ""
    signed_str = "_signed" if args.signed else ""
    prefix = "significance_comparison" if plot_type == "significance" else "pvalue_comparison"
    for ext in ["png", "pdf"]:
        out_path = out_dir / f"{prefix}{signed_str}_{args.era}{tag_str}.{ext}"
        fig.savefig(out_path, bbox_inches="tight")
        print(f"Saved: {out_path}")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Compare p-value and significance scans across folders/configurations.")
    parser.add_argument("-i", "--input_folders", type=str, nargs="+", required=True, help="Input folders (relative to sensitivity/ or absolute)")
    parser.add_argument("-f", "--fit_tags", type=str, nargs="*", default=[], help="Fit tags matching input_folders (use '' for nominal)")
    parser.add_argument("-l", "--labels", type=str, nargs="*", default=[], help="Legend labels matching input_folders")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output folder")
    parser.add_argument("-e", "--era", type=str, default="allYears", choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help="Era (default: allYears)")
    parser.add_argument("--plot_type", choices=["both", "pvalue", "significance"], default="both", help="Which comparison plot(s) to generate (default: both)")
    parser.add_argument("--signed", action="store_true", default=False, help="Use signed p-value/significance pickles")
    parser.add_argument("--ratio", action="store_true", default=False, help="Add bottom comparison pad (ratio for pvalue, delta-sigma for significance)")
    parser.add_argument("--ratio_ylim", type=float, nargs="+", default=None, help="Y-axis limits for bottom pad")
    parser.add_argument("--ymin", type=float, default=None, help="Lower y-axis limit for main pad")
    parser.add_argument("--ymax", type=float, default=None, help="Upper y-axis limit for main pad")
    parser.add_argument("--ylim", type=float, nargs=2, default=None, metavar=("YMIN", "YMAX"), help="Y-axis limits (ymin ymax) for main pad")
    parser.add_argument("--max_sigma", type=float, default=5.0, help="Maximum sigma bound/outlier cutoff (default: 5.0)")
    parser.add_argument("--max_step", type=float, default=0.15, help="Max mass step before splitting line segments (default: 0.15)")
    parser.add_argument("--mass_min", type=float, default=None, help="Minimum mass to plot")
    parser.add_argument("--mass_max", type=float, default=None, help="Maximum mass to plot")
    parser.add_argument("-m", "--masses", "--mass", "--mass_select", "--mass_selector", "--points", dest="masses", type=str, default="", help="Optional mass selector ('min:max', 'm1,m2,m3', or 'm')")
    parser.add_argument("--sliding_window", dest="sliding_window", action="store_true", default=True, help="Sliding-window CR masking & segmentation (default: True)")
    parser.add_argument("--no_sliding_window", dest="sliding_window", action="store_false", help="Disable CR masking")
    parser.add_argument("--unmask_cr", "--unmask_crs", dest="unmask_cr", nargs="*", default=None, help="CR names to unmask when sliding_window is active")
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
    types_to_run = ["pvalue", "significance"] if args.plot_type == "both" else [args.plot_type]

    for ptype in types_to_run:
        datasets = []
        for folder, ftag, lbl in zip(args.input_folders, fit_tags, labels):
            pkl_path = resolve_pvalue_pkl(folder, args.era, ftag, signed=args.signed, plot_type=ptype)
            if pkl_path is None:
                raise FileNotFoundError(f"Could not find {ptype} pickle for era={args.era}, fit_tag='{ftag}' in {folder}")
            masses, values = load_series(
                pkl_path, ptype, args.max_sigma, args.sliding_window,
                args.unmask_cr, args.regions_config, mass_selector, args.mass_min, args.mass_max
            )
            datasets.append({"label": lbl, "masses": masses, "values": values, "pkl": str(pkl_path)})
        plot_comparison(ptype, datasets, args, args.output_folder)


if __name__ == "__main__":
    main()
