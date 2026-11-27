### COMMAND:
# python3 /eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/scripts/utilities/print_correlations.py \
#   --folder_tag 260828 \
#   --mass_selector 1.2,1.8,1.9,2.0,2.1,3.3,4.8,5.8,7.1,9.1,9.8 \
#   --eras 2022 2022EE 2023 2023BPix \
#   -o /eos/home-n/npalmeri/www/DiElectron/review/261007_UnblindingComments/correlation_check

#!/usr/bin/env python3
"""
Inspect, summarize, and plot correlation matrices and post-fit 'r' from robustHesse ROOT files.
Produces:
  1. Matrices per subera in separate subfolders
  2. Combined summary log with post-fit r and envelope background correlations
  3. Visualizations (PDF + PNG, CMS style, CMS color palette):
     - ONLY background envelope parameters are plotted
     - Two distinct batches: t*_envelope first, then a*_envelope starting on a clean new row
     - Fixed common x-axis limits and explicit axes for all panels
     - Reliable global legends across all eras
     - Normal font weight for titles (no bold)
"""

import argparse
import math
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np

import ROOT
ROOT.PyConfig.IgnoreCommandLineOptions = True
ROOT.gROOT.SetBatch(True)

# Apply CMS plotting style
plt.style.use(hep.style.CMS)

# Region boundaries (in GeV) for vertical guide lines
REGION_BOUNDARIES = [2.2, 5.5]

# Official CMS categorical color palette
ERA_COLORS = {
    "2022": "#5790fc",       # Blue
    "2022EE": "#f89c20",     # Orange
    "2023": "#e42536",   # Red
    "2023BPix": "#964a8b",       # Violet
}

ERA_MARKERS = {
    "2022": "o",
    "2022EE": "s",
    "2023": "^",
    "2023BPix": "D",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Print and summarize correlation matrices from robustHesse ROOT files."
    )
    parser.add_argument(
        "--folder_tag",
        type=str,
        default="260828",
        help="Folder tag (default: 260828)",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default="envelope_allCorrections_binned",
        help="Tag identifying cards directory (default: envelope_allCorrections_binned)",
    )
    parser.add_argument(
        "--base_dir",
        type=str,
        default="/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/cards",
        help="Base directory containing cards folder tags",
    )
    parser.add_argument(
        "--cat",
        type=str,
        default="inclusive",
        help="Category label (default: inclusive)",
    )
    parser.add_argument(
        "--channel",
        type=str,
        default="ee",
        help="Decay channel (default: ee)",
    )
    parser.add_argument(
        "--fit_type",
        type=str,
        default="SB",
        choices=["SB", "Bonly"],
        help="Fit type suffix: SB or Bonly (default: SB)",
    )
    parser.add_argument(
        "--mass_selector",
        type=str,
        default="1.2,1.8,1.9,2.0,2.1,3.3,4.8,5.8,7.1,9.1,9.8",
        help="Comma or space-separated list of mass points",
    )
    parser.add_argument(
        "--eras",
        nargs="+",
        default=["2022", "2022EE", "2023", "2023BPix"],
        help="List of eras to inspect (default: 2022 2022EE 2023 2023BPix)",
    )
    parser.add_argument(
        "--regions",
        nargs="+",
        default=["region0", "region1", "region2"],
        help="List of candidate regions to search for mass points (default: region0 region1 region2)",
    )
    parser.add_argument(
        "-o",
        "--output_dir",
        type=str,
        default="/eos/home-n/npalmeri/www/DiElectron/review/261007_UnblindingComments/correlation_check",
        help="Target output directory for logs, matrices and plots",
    )
    parser.add_argument(
        "--no_plots",
        action="store_true",
        help="Skip generating visualization plots",
    )
    return parser.parse_args()


def parse_mass_list(mass_arg):
    if not mass_arg:
        return []
    cleaned = mass_arg.replace(",", " ")
    parts = cleaned.split()
    masses = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        try:
            val = float(p)
            masses.append((val, p))
        except ValueError:
            masses.append((999.0, p))
    masses.sort(key=lambda x: x[0])
    return [p for _, p in masses]


def natural_sort_key(s):
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", s)]


def get_base_param_name(param):
    """
    Groups era-dependent background parameter variants under a common base name.
    e.g. a0_2022_envelope -> a0_envelope
         t1_2023BPix_envelope -> t1_envelope
    """
    p = re.sub(r"_(2022EE|2023BPix|2022|2023)(_envelope)?$", r"\2", param)
    return p


def get_grid_layout(param_names, n_cols=5):
    """
    Splits parameters into 't*' parameters first and 'a*' parameters second,
    ensuring 'a*' parameters start strictly on a fresh new row.
    Returns: (total_rows, n_cols, layout_dict) where layout_dict[p] = (row, col)
    """
    t_params = sorted([p for p in param_names if p.startswith("t")], key=natural_sort_key)
    a_params = sorted([p for p in param_names if p.startswith("a")], key=natural_sort_key)
    other_params = sorted([p for p in param_names if not (p.startswith("t") or p.startswith("a"))], key=natural_sort_key)

    layout = {}
    current_row = 0

    if t_params:
        for idx, p in enumerate(t_params):
            r = current_row + (idx // n_cols)
            c = idx % n_cols
            layout[p] = (r, c)
        current_row += math.ceil(len(t_params) / n_cols)

    if a_params:
        for idx, p in enumerate(a_params):
            r = current_row + (idx // n_cols)
            c = idx % n_cols
            layout[p] = (r, c)
        current_row += math.ceil(len(a_params) / n_cols)

    if other_params:
        for idx, p in enumerate(other_params):
            r = current_row + (idx // n_cols)
            c = idx % n_cols
            layout[p] = (r, c)
        current_row += math.ceil(len(other_params) / n_cols)

    return current_row, n_cols, layout


def find_file(base_dir, folder_tag, regions, tag, channel, mass, cat, era, fit_type):
    for region in regions:
        candidate_dir = os.path.join(
            base_dir,
            folder_tag,
            f"cards_{region}_data_{tag}",
            channel,
            str(mass),
        )
        if not os.path.isdir(candidate_dir):
            continue

        filename = f"robustHesse_{cat}_{era}_{fit_type}.root"
        filepath = os.path.join(candidate_dir, filename)
        if os.path.exists(filepath):
            return region, filepath

        files = os.listdir(candidate_dir)
        matched = [f for f in files if f.startswith(f"robustHesse_{cat}_{era}") and f.endswith(f"{fit_type}.root")]
        if matched:
            return region, os.path.join(candidate_dir, matched[0])

    return None, None


def colorize(val, text):
    abs_val = abs(val)
    if abs_val > 0.7:
        return f"\033[1;31m{text}\033[0m"
    elif abs_val > 0.4:
        return f"\033[1;33m{text}\033[0m"
    elif abs_val > 0.2:
        return f"\033[0;36m{text}\033[0m"
    return f"\033[90m{text}\033[0m"


def format_matrix_text(h_corr, mass, era, region, use_color=False):
    nx = h_corr.GetNbinsX()
    ny = h_corr.GetNbinsY()
    labels = [h_corr.GetXaxis().GetBinLabel(i) for i in range(1, nx + 1)]

    max_label_len = min(max((len(l) for l in labels), default=10), 45)
    row_hdr_len = max_label_len + 6
    col_w = 6

    lines = []
    lines.append("=" * 80)
    lines.append(f" Correlation matrix: Mass = {mass} GeV | Era = {era} | Region = {region}")
    lines.append(f" Nbins: {nx}x{ny}")
    lines.append("=" * 80)

    header = f"{'Idx Parameter':<{row_hdr_len}} | " + "".join(f"{i:>{col_w}}" for i in range(1, nx + 1))
    lines.append(header)
    lines.append("-" * len(header))

    for y in range(1, ny + 1):
        raw_name = labels[y - 1]
        name = raw_name if len(raw_name) <= max_label_len else raw_name[: max_label_len - 2] + ".."
        row_label = f"[{y:2d}] {name}"
        row_str = [f"{row_label:<{row_hdr_len}} | "]

        for x in range(1, nx + 1):
            val = h_corr.GetBinContent(x, y)
            val_fmt = f"{val:+5.2f}"
            if use_color:
                row_str.append(colorize(val, f"{val_fmt:>{col_w}}"))
            else:
                row_str.append(f"{val_fmt:>{col_w}}")
        lines.append("".join(row_str))

    lines.append("\nParameter index mapping:")
    for idx, name in enumerate(labels, start=1):
        lines.append(f"  [{idx:2d}] {name}")
    lines.append("")
    return "\n".join(lines)


def extract_fit_data(filepath):
    tfile = ROOT.TFile.Open(filepath)
    if not tfile or tfile.IsZombie():
        return None

    r_val, r_err = None, None
    float_pars = tfile.Get("floatParsFinal")
    if float_pars:
        r_arg = float_pars.find("r")
        if r_arg:
            r_val = r_arg.getVal()
            r_err = r_arg.getError()

    h_corr = tfile.Get("h_correlation")
    if not h_corr:
        tfile.Close()
        return None

    nx = h_corr.GetNbinsX()
    labels = [h_corr.GetXaxis().GetBinLabel(i) for i in range(1, nx + 1)]

    r_bin_idx = None
    for i, lbl in enumerate(labels, start=1):
        if lbl == "r":
            r_bin_idx = i
            break

    all_correlations = {}
    if r_bin_idx is not None:
        for i, lbl in enumerate(labels, start=1):
            if i == r_bin_idx:
                continue
            all_correlations[lbl] = h_corr.GetBinContent(i, r_bin_idx)

    bkg_env_pattern = re.compile(r"^[a-zA-Z]\d+.*envelope")
    bkg_params = []
    for lbl in labels:
        if bkg_env_pattern.search(lbl):
            bkg_params.append((lbl, all_correlations.get(lbl, 0.0)))
    bkg_params.sort(key=lambda item: natural_sort_key(item[0]))

    matrix_text = format_matrix_text(h_corr, mass="", era="", region="", use_color=False)
    tfile.Close()

    return {
        "r_val": r_val,
        "r_err": r_err,
        "all_correlations": all_correlations,
        "bkg_correlations": bkg_params,
        "labels": labels,
        "h_corr_text": matrix_text,
    }


# ==============================================================================
# Visualization Functions (CMS Style, PNG + PDF)
# ==============================================================================


def save_fig_both(fig, base_path):
    png_path = base_path.with_suffix(".png")
    pdf_path = base_path.with_suffix(".pdf")
    fig.savefig(png_path, dpi=300, bbox_inches="tight")
    fig.savefig(pdf_path, bbox_inches="tight")
    print(f"[PLOT] Saved: {png_path} and {pdf_path}")


def add_region_lines(ax, ymin=-1.0, ymax=1.0):
    for boundary in REGION_BOUNDARIES:
        ax.axvline(boundary, color="#9c9ca1", linestyle="--", linewidth=1.2, alpha=0.8)
    ax.text(1.3, ymax * 0.88, "Region 0", color="#555555", fontsize=9, ha="center")
    ax.text(3.8, ymax * 0.88, "Region 1", color="#555555", fontsize=9, ha="center")
    ax.text(8.0, ymax * 0.88, "Region 2", color="#555555", fontsize=9, ha="center")


def get_global_legend_handles(eras, mode="line"):
    handles = []
    labels = []
    for era in eras:
        color = ERA_COLORS.get(era, "black")
        marker = ERA_MARKERS.get(era, "o")
        if mode == "line":
            h = plt.Line2D([0], [0], color=color, marker=marker, linestyle="-", markersize=6, linewidth=1.5)
        elif mode == "scatter":
            h = plt.Line2D([0], [0], color=color, marker=marker, linestyle="", markersize=7)
        elif mode == "hist":
            h = plt.Line2D([0], [0], color=color, linestyle="-", linewidth=2.0)
        handles.append(h)
        labels.append(era)
    return handles, labels


def plot_correlation_vs_mass(records, mass_list, eras, plots_dir):
    """
    Plots correlation with 'r' vs mass for background envelope parameters across eras.
    Batches: t*_envelope first, then a*_envelope starting on a clean new row.
    """
    param_groups = defaultdict(lambda: defaultdict(list))
    for rec in records:
        base_p = rec["base_param"]
        param_groups[base_p][rec["era"]].append((rec["mass"], rec["corr"]))

    n_rows, n_cols, layout = get_grid_layout(list(param_groups.keys()), n_cols=5)

    float_masses = [float(m) for m in mass_list]
    min_m = min(float_masses) if float_masses else 1.0
    max_m = max(float_masses) if float_masses else 10.0
    x_range = (min_m - 0.4, max_m + 0.6)

    fig, axes = plt.subplots(n_rows, n_cols, figsize=(24, 3.4 * n_rows))
    axes_grid = np.array(axes).reshape(n_rows, n_cols)
    used_cells = set()

    first_ax = None
    for base_p, (r, c) in layout.items():
        ax = axes_grid[r, c]
        used_cells.add((r, c))
        if first_ax is None:
            first_ax = ax

        ax.axhline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.6)
        add_region_lines(ax, ymin=-1.0, ymax=1.0)

        for era in eras:
            pts = param_groups[base_p].get(era, [])
            if pts:
                pts.sort(key=lambda x: x[0])
                xs = [x for x, _ in pts]
                ys = [y for _, y in pts]
                color = ERA_COLORS.get(era, "black")
                marker = ERA_MARKERS.get(era, "o")
                ax.plot(xs, ys, marker=marker, linestyle="-", color=color, markersize=5, linewidth=1.2)

        ax.set_title(base_p, fontsize=11, fontweight="normal")
        ax.set_xlim(x_range)
        ax.set_ylim(-1.05, 1.05)
        ax.set_xlabel("Di-electron mass [GeV]", fontsize=10)
        ax.set_ylabel("Correlation with r", fontsize=10)
        ax.tick_params(axis="both", which="both", labelsize=9)
        ax.grid(True, linestyle=":", alpha=0.4)

    # Hide unused grid cells
    for r in range(n_rows):
        for c in range(n_cols):
            if (r, c) not in used_cells:
                axes_grid[r, c].set_visible(False)

    if first_ax is not None:
        hep.cms.label("Preliminary", data=True, rlabel="13.6 TeV", ax=first_ax, loc=0, fontsize=11)
    handles, labels = get_global_legend_handles(eras, mode="line")
    fig.legend(handles, labels, loc="upper right", bbox_to_anchor=(0.98, 0.99), ncol=4, frameon=True, fontsize=12)

    fig.suptitle("Correlation with r vs. mass for background parameters", fontsize=15, y=1.002)
    fig.tight_layout()
    save_fig_both(fig, plots_dir / "correlation_vs_mass_grid")
    plt.close(fig)


def plot_scatter_grids(records, eras, plots_dir):
    """
    2D scatter maps:
      1. Correlation vs. signal significance (z = r / sigma_r)
      2. Correlation vs. signal strength (r)
    Batches: t*_envelope first, then a*_envelope starting on a clean new row.
    """
    param_groups = defaultdict(lambda: defaultdict(list))
    for rec in records:
        base_p = rec["base_param"]
        param_groups[base_p][rec["era"]].append((rec["z_val"], rec["r_val"], rec["corr"], rec["mass"]))

    n_rows, n_cols, layout = get_grid_layout(list(param_groups.keys()), n_cols=5)

    all_zs = [r["z_val"] for r in records]
    all_rs = [r["r_val"] for r in records]
    z_min, z_max = (min(all_zs) - 0.3, max(all_zs) + 0.3) if all_zs else (-3.0, 3.0)
    r_min, r_max = (min(all_rs) - 1.0, max(all_rs) + 1.0) if all_rs else (-20.0, 15.0)

    # 1. Correlation vs. Signal Significance
    fig_sig, axes_sig = plt.subplots(n_rows, n_cols, figsize=(24, 3.4 * n_rows))
    axes_sig_grid = np.array(axes_sig).reshape(n_rows, n_cols)
    used_sig = set()
    first_sig = None

    for base_p, (r, c) in layout.items():
        ax = axes_sig_grid[r, c]
        used_sig.add((r, c))
        if first_sig is None:
            first_sig = ax

        ax.axhline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.6)
        ax.axvline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.6)

        for era in eras:
            pts = param_groups[base_p].get(era, [])
            if pts:
                zs = [p[0] for p in pts]
                corrs = [p[2] for p in pts]
                color = ERA_COLORS.get(era, "black")
                marker = ERA_MARKERS.get(era, "o")
                ax.scatter(zs, corrs, color=color, marker=marker, s=40, alpha=0.85, edgecolors="none")

        ax.set_title(base_p, fontsize=11, fontweight="normal")
        ax.set_xlim(z_min, z_max)
        ax.set_ylim(-1.05, 1.05)
        ax.set_xlabel("Significance z = r / $\sigma_r$", fontsize=10)
        ax.set_ylabel("Correlation with r", fontsize=10)
        ax.tick_params(axis="both", which="both", labelsize=9)
        ax.grid(True, linestyle=":", alpha=0.4)

    for r in range(n_rows):
        for c in range(n_cols):
            if (r, c) not in used_sig:
                axes_sig_grid[r, c].set_visible(False)

    if first_sig is not None:
        hep.cms.label("Preliminary", data=True, rlabel="13.6 TeV", ax=first_sig, loc=0, fontsize=11)
    handles, labels = get_global_legend_handles(eras, mode="scatter")
    fig_sig.legend(handles, labels, loc="upper right", bbox_to_anchor=(0.98, 0.99), ncol=4, frameon=True, fontsize=12)
    fig_sig.suptitle("Correlation with r vs. signal significance by background parameter", fontsize=15, y=1.002)
    fig_sig.tight_layout()
    save_fig_both(fig_sig, plots_dir / "correlation_vs_significance_grid")
    plt.close(fig_sig)

    # 2. Correlation vs. Signal Strength (r)
    fig_r, axes_r = plt.subplots(n_rows, n_cols, figsize=(24, 3.4 * n_rows))
    axes_r_grid = np.array(axes_r).reshape(n_rows, n_cols)
    used_r = set()
    first_r = None

    for base_p, (r, c) in layout.items():
        ax = axes_r_grid[r, c]
        used_r.add((r, c))
        if first_r is None:
            first_r = ax

        ax.axhline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.6)
        ax.axvline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.6)

        for era in eras:
            pts = param_groups[base_p].get(era, [])
            if pts:
                rs = [p[1] for p in pts]
                corrs = [p[2] for p in pts]
                color = ERA_COLORS.get(era, "black")
                marker = ERA_MARKERS.get(era, "o")
                ax.scatter(rs, corrs, color=color, marker=marker, s=40, alpha=0.85, edgecolors="none")

        ax.set_title(base_p, fontsize=11, fontweight="normal")
        ax.set_xlim(r_min, r_max)
        ax.set_ylim(-1.05, 1.05)
        ax.set_xlabel("Post-fit signal strength r", fontsize=10)
        ax.set_ylabel("Correlation with r", fontsize=10)
        ax.tick_params(axis="both", which="both", labelsize=9)
        ax.grid(True, linestyle=":", alpha=0.4)

    for r in range(n_rows):
        for c in range(n_cols):
            if (r, c) not in used_r:
                axes_r_grid[r, c].set_visible(False)

    if first_r is not None:
        hep.cms.label("Preliminary", data=True, rlabel="13.6 TeV", ax=first_r, loc=0, fontsize=11)
    handles, labels = get_global_legend_handles(eras, mode="scatter")
    fig_r.legend(handles, labels, loc="upper right", bbox_to_anchor=(0.98, 0.99), ncol=4, frameon=True, fontsize=12)
    fig_r.suptitle("Correlation with r vs. signal strength by background parameter", fontsize=15, y=1.002)
    fig_r.tight_layout()
    save_fig_both(fig_r, plots_dir / "correlation_vs_signal_strength_grid")
    plt.close(fig_r)


def plot_1d_distributions(records, eras, plots_dir):
    """
    1D correlation distributions:
      1. Combined all background parameters overlapped by era + cumulative
      2. Split by background parameter grid (5 columns wide, t* first then a* on new row)
         with mean and std for each era + cumulative printed
    """
    # 1. Combined by era (overlapped eras only, no cumulative)
    fig, ax = plt.subplots(figsize=(10.0, 6.5))
    bins = np.linspace(-1.0, 1.0, 41)

    for era in eras:
        color = ERA_COLORS.get(era, "black")
        corrs = [r["corr"] for r in records if r["era"] == era]
        if corrs:
            ax.hist(
                corrs,
                bins=bins,
                histtype="step",
                linewidth=2.2,
                color=color,
                label=f"{era} (N={len(corrs)}, mean={np.mean(corrs):+.2f}, std={np.std(corrs):.2f})",
            )

    ax.axvline(0, color="#9c9ca1", linestyle=":", linewidth=1.2)
    ax.set_xlabel("Signed correlation with r", fontsize=12)
    ax.set_ylabel("Entries (parameters × mass points)", fontsize=12)
    hep.cms.label("Preliminary", data=True, rlabel="13.6 TeV", ax=ax, loc=0, fontsize=12)
    ax.set_title("1D correlation distribution with r overlapped by era (background parameters)", fontsize=13, pad=18)
    ax.legend(frameon=True, fontsize=10.5, loc="upper right")
    ax.grid(True, linestyle=":", alpha=0.4)
    fig.tight_layout()
    save_fig_both(fig, plots_dir / "correlation_distribution_1d_by_era")
    plt.close(fig)

    # 2. Split by parameter with distinct batches for t* and a*
    param_groups = defaultdict(lambda: defaultdict(list))
    for rec in records:
        param_groups[rec["base_param"]][rec["era"]].append(rec["corr"])

    n_rows, n_cols, layout = get_grid_layout(list(param_groups.keys()), n_cols=5)

    fig, axes = plt.subplots(n_rows, n_cols, figsize=(24, 3.8 * n_rows))
    axes_grid = np.array(axes).reshape(n_rows, n_cols)
    used_cells = set()
    bins_p = np.linspace(-1.0, 1.0, 21)

    for base_p, (r, c) in layout.items():
        ax = axes_grid[r, c]
        used_cells.add((r, c))

        ax.axvline(0, color="black", linestyle=":", linewidth=0.8, alpha=0.5)

        param_all_vals = []
        stat_entries = []

        for era in eras:
            vals = param_groups[base_p].get(era, [])
            if vals:
                param_all_vals.extend(vals)
                color = ERA_COLORS.get(era, "black")
                ax.hist(
                    vals,
                    bins=bins_p,
                    histtype="step",
                    linewidth=1.8,
                    color=color,
                )
                stat_entries.append(f"{era}: $\mu$={np.mean(vals):+.2f}, $\sigma$={np.std(vals):.2f}")

        if param_all_vals:
            stat_entries.append(f"All: $\mu$={np.mean(param_all_vals):+.2f}, $\sigma$={np.std(param_all_vals):.2f}")

        # Render stats box in top-left corner of subplot
        stat_box_text = "\n".join(stat_entries)
        ax.text(
            0.04,
            0.94,
            stat_box_text,
            transform=ax.transAxes,
            fontsize=8.0,
            verticalalignment="top",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="white", alpha=0.85, edgecolor="#cccccc", linewidth=0.7),
        )

        ax.set_title(base_p, fontsize=11, fontweight="normal", pad=8)
        ax.set_xlim(-1.05, 1.05)
        # Ensure y-axis ceiling accommodates stats box
        y_max = ax.get_ylim()[1]
        ax.set_ylim(0, max(y_max * 1.35, 3.5))
        ax.set_xlabel("Correlation with r", fontsize=10)
        ax.set_ylabel("Entries", fontsize=10)
        ax.tick_params(axis="both", which="both", labelsize=9)
        ax.grid(True, linestyle=":", alpha=0.4)

    for r in range(n_rows):
        for c in range(n_cols):
            if (r, c) not in used_cells:
                axes_grid[r, c].set_visible(False)

    handles, labels = get_global_legend_handles(eras, mode="hist")
    fig.legend(handles, labels, loc="upper right", bbox_to_anchor=(0.98, 0.995), ncol=4, frameon=True, fontsize=12)
    fig.suptitle("1D correlation distributions with r by background parameter", fontsize=15, y=1.002)
    fig.tight_layout()
    save_fig_both(fig, plots_dir / "correlation_distribution_1d_by_param")
    plt.close(fig)


def plot_postfit_r_summary(mass_list, eras, results, plots_dir):
    """
    Plots post-fit r and significance z vs. mass across eras.
    """
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8.5), sharex=True)

    add_region_lines(ax1, ymin=-20, ymax=15)
    add_region_lines(ax2, ymin=-3.5, ymax=3.5)

    ax1.axhline(0, color="black", linestyle="--", linewidth=0.8, alpha=0.6)
    ax2.axhline(0, color="black", linestyle="--", linewidth=0.8, alpha=0.6)
    ax2.axhline(2, color="#e42536", linestyle=":", linewidth=1.2, alpha=0.7, label="2σ threshold")
    ax2.axhline(-2, color="#e42536", linestyle=":", linewidth=1.2, alpha=0.7)

    for era in eras:
        masses = []
        r_vals = []
        r_errs = []
        z_vals = []

        for m_str in mass_list:
            info = results[m_str].get(era, {})
            if info.get("found") and info.get("r_val") is not None:
                m_float = float(m_str)
                r = info["r_val"]
                err = info["r_err"]
                z = r / err if (err and err > 0) else 0.0

                masses.append(m_float)
                r_vals.append(r)
                r_errs.append(err)
                z_vals.append(z)

        color = ERA_COLORS.get(era, "black")
        marker = ERA_MARKERS.get(era, "o")

        ax1.errorbar(
            masses,
            r_vals,
            yerr=r_errs,
            fmt=marker,
            linestyle="-",
            color=color,
            label=era,
            capsize=3,
            markersize=6,
        )

        ax2.plot(
            masses,
            z_vals,
            marker=marker,
            linestyle="-",
            color=color,
            label=era,
            markersize=6,
        )

    hep.cms.label("Preliminary", data=True, rlabel="13.6 TeV", ax=ax1, loc=0, fontsize=12)
    ax1.set_ylabel("Post-fit signal strength r", fontsize=11)
    ax1.set_title("Post-fit signal strength r and fit significance vs. mass", fontsize=13, pad=18, fontweight="normal")
    ax1.legend(loc="upper right", frameon=True, fontsize=11)
    ax1.grid(True, linestyle=":", alpha=0.4)

    ax2.set_xlabel("Di-electron mass [GeV]", fontsize=11)
    ax2.set_ylabel("Significance z = r / $\sigma_r$", fontsize=11)
    ax2.set_ylim(-3.5, 3.5)
    ax2.grid(True, linestyle=":", alpha=0.4)

    fig.tight_layout()
    save_fig_both(fig, plots_dir / "postfit_r_and_significance_vs_mass")
    plt.close(fig)


# ==============================================================================
# Main Program
# ==============================================================================


def main():
    args = parse_args()
    mass_list = parse_mass_list(args.mass_selector)
    # Sort eras canonically to ensure 2022 -> 2022EE -> 2023 -> 2023BPix order
    canonical_era_order = ["2022", "2022EE", "2023", "2023BPix"]
    eras = sorted(
        args.eras,
        key=lambda e: canonical_era_order.index(e) if e in canonical_era_order else 99,
    )
    regions = args.regions

    out_base = Path(args.output_dir)
    out_base.mkdir(parents=True, exist_ok=True)
    plots_dir = out_base # / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    summary_log_path = out_base / "correlation_summary.log"
    print(f"\n[INFO] Starting correlation inspection for:")
    print(f"  Masses: {mass_list}")
    print(f"  Eras:   {eras}")
    print(f"  Folder: {args.folder_tag} / tag: {args.tag}")
    print(f"  Output: {out_base}")

    results = {}
    flat_records = []

    bkg_env_pattern = re.compile(r"^[a-zA-Z]\d+.*envelope")

    for mass in mass_list:
        results[mass] = {}
        for era in eras:
            region, filepath = find_file(
                args.base_dir,
                args.folder_tag,
                regions,
                args.tag,
                args.channel,
                mass,
                args.cat,
                era,
                args.fit_type,
            )

            if not filepath:
                results[mass][era] = {
                    "found": False,
                    "region": None,
                    "filepath": None,
                }
                continue

            fit_data = extract_fit_data(filepath)
            if not fit_data:
                results[mass][era] = {
                    "found": False,
                    "region": region,
                    "filepath": filepath,
                    "error": "Failed to extract ROOT content",
                }
                continue

            r_val = fit_data["r_val"]
            r_err = fit_data["r_err"]
            z_val = (r_val / r_err) if (r_err and r_err > 0) else 0.0

            results[mass][era] = {
                "found": True,
                "region": region,
                "filepath": filepath,
                "r_val": r_val,
                "r_err": r_err,
                "z_val": z_val,
                "bkg_correlations": fit_data["bkg_correlations"],
                "all_correlations": fit_data["all_correlations"],
                "labels": fit_data["labels"],
            }

            for param, corr_val in fit_data["all_correlations"].items():
                if not bkg_env_pattern.search(param):
                    continue
                base_p = get_base_param_name(param)
                flat_records.append({
                    "mass": float(mass),
                    "mass_str": mass,
                    "era": era,
                    "region": region,
                    "param": param,
                    "base_param": base_p,
                    "corr": corr_val,
                    "r_val": r_val if r_val is not None else 0.0,
                    "r_err": r_err if r_err is not None else 0.0,
                    "z_val": z_val,
                })

            era_dir = out_base / era
            era_dir.mkdir(parents=True, exist_ok=True)
            matrix_filename = era_dir / f"correlation_matrix_M{mass}_{args.cat}_{args.fit_type}.txt"

            formatted_matrix = fit_data["h_corr_text"].replace(
                "Mass =  | Era =  | Region = ",
                f"Mass = {mass} GeV | Era = {era} | Region = {region}",
            )
            with open(matrix_filename, "w") as f_mat:
                f_mat.write(formatted_matrix)

    # Produce combined summary log
    summary_lines = []
    summary_lines.append("=" * 105)
    summary_lines.append(f" Correlation & fit sanity summary (Folder: {args.folder_tag}, Tag: {args.tag}, Cat: {args.cat})")
    summary_lines.append("=" * 105)
    summary_lines.append(f"Evaluated on {len(mass_list)} mass points across {len(eras)} eras.")
    summary_lines.append(f"Format for correlations with r: parameter_name: correlation_value\n")

    summary_lines.append("-" * 105)
    summary_lines.append(" Post-fit 'r' values summary (Mass rows vs. Era columns)")
    summary_lines.append("-" * 105)
    header_r = f"{'Mass [GeV]':<12} | " + " | ".join(f"{era:^20}" for era in eras)
    summary_lines.append(header_r)
    summary_lines.append("-" * len(header_r))

    for mass in mass_list:
        row = [f"{mass:<12} | "]
        for era in eras:
            info = results[mass].get(era, {})
            if info.get("found") and info.get("r_val") is not None:
                r_str = f"{info['r_val']:+.4f} +/- {info['r_err']:.4f}"
            elif info.get("found"):
                r_str = "r not found"
            else:
                r_str = "N/A"
            row.append(f"{r_str:^20} | ")
        summary_lines.append("".join(row).rstrip(" |"))

    summary_lines.append("\n" + "=" * 105)
    summary_lines.append(" Detailed correlations with 'r' (Grouped by mass point for direct era comparison)")
    summary_lines.append("=" * 105)

    for mass in mass_list:
        summary_lines.append("\n" + "#" * 105)
        summary_lines.append(f" Mass point: {mass} GeV")
        summary_lines.append("#" * 105)

        for era in eras:
            info = results[mass].get(era, {})
            if not info.get("found"):
                summary_lines.append(f"\n  [Era: {era}] -> File not found or not readable.")
                continue

            region = info["region"]
            r_val = info.get("r_val")
            r_err = info.get("r_err")
            r_str = f"{r_val:+.4f} +/- {r_err:.4f}" if (r_val is not None and r_err is not None) else "N/A"
            corrs = info.get("bkg_correlations", [])

            summary_lines.append(f"\n  [Era: {era}] ({region}) | Post-fit r: {r_str}")
            summary_lines.append(f"  Floating background envelope parameters (Total: {len(corrs)}):")

            if not corrs:
                summary_lines.append("    No background envelope parameters matched.")
            else:
                corr_tokens = [f"{lbl}: {val:+.3f}" for lbl, val in corrs]
                chunk_size = 4
                for i in range(0, len(corr_tokens), chunk_size):
                    chunk = corr_tokens[i : i + chunk_size]
                    formatted_chunk = "    " + ",  ".join(f"{tok:<22}" for tok in chunk)
                    summary_lines.append(formatted_chunk)

                high_corrs = [(lbl, val) for lbl, val in corrs if abs(val) > 0.5]
                if high_corrs:
                    high_str = ", ".join(f"{lbl} ({val:+.2f})" for lbl, val in high_corrs)
                    summary_lines.append(f"    --> NOTE: High correlation (|r| > 0.5): {high_str}")

    summary_content = "\n".join(summary_lines) + "\n"
    with open(summary_log_path, "w") as f_sum:
        f_sum.write(summary_content)

    print(f"\n[SUCCESS] Inspection completed!")
    print(f"  - Full correlation matrices written to: {out_base}/<era>/")
    print(f"  - Combined summary log saved to:        {summary_log_path}")

    # Generate Visualization Plots
    if not args.no_plots and flat_records:
        print(f"\n[INFO] Generating CMS-style visualization plots (PNG + PDF) in {plots_dir}...")
        plot_correlation_vs_mass(flat_records, mass_list, eras, plots_dir)
        plot_scatter_grids(flat_records, eras, plots_dir)
        plot_1d_distributions(flat_records, eras, plots_dir)
        # plot_postfit_r_summary(mass_list, eras, results, plots_dir)
        print(f"[SUCCESS] All visualization plots created in: {plots_dir}")


if __name__ == "__main__":
    main()
