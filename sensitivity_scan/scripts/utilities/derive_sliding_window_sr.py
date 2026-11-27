#!/usr/bin/env python3
"""
Derive Sliding-Window Signal Region (SR) boundaries for Xee Analysis.

Methodology:
  1. Retrieve signal shape (Double Crystal Ball) linear interpolation parameters
     (mean, sigma, alphaL, nL, alphaR, nR) vs mass from dataset workspaces for each era
     (2022, 2022EE, 2023, 2023BPix).
  2. For each mass hypothesis M and era:
     - Form the DCB PDF at mass M.
     - Compute the shortest 95% integral interval [a_era, b_era] (Highest Density Interval)
       using the exact analytical DCB quantile function (PPF).
  3. Form the envelope across all 4 eras:
     - a_env = min_era(a_era)
     - b_env = max_era(b_era)
  4. Align boundaries to the 5 MeV grid:
     - a_aligned = floor(a_env / 0.005) * 0.005
     - b_aligned = ceil(b_env / 0.005) * 0.005
  5. Parametric Control Region (CR) clipping:
     - Load CR definitions (e.g. omega_phi [0.650, 1.155], charmonium [2.800, 4.000],
       upsilon [8.400, 10.505]) from cr_definitions.
     - Clip overlapping boundaries against the CRs.
  6. Compute number of SR bins:
     - n_bins = round((b_eff - a_eff) / 0.005)
  7. Export updated tabella_SR_CR_5MeV.csv and records.json.
  8. Compare against reference files and report discrepancies.
  9. Produce publication-quality comparison plots in BASE_WEB.
"""

import os
import sys
import re
import csv
import json
import math
import argparse
from pathlib import Path
from typing import Dict, List, Tuple, Any

import numpy as np
from scipy.special import erf, erfinv
from scipy.optimize import minimize_scalar

# Setup module path
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
TOP_DIR = SCRIPT_DIR.parent.parent
if str(TOP_DIR) not in sys.path:
    sys.path.insert(0, str(TOP_DIR))
XEE_FITS_DIR = TOP_DIR.parent

from cr_definitions import get_cr_definitions, get_clipping_intervals, get_cr_ranges, LUMI_MAP
from region_definitions import backup_region_config, resolve_config_path

# Default reference paths
DEFAULT_REF_CSV = XEE_FITS_DIR / "astra_sensitivity/sliding-window/docs/tabella_SR_CR_5MeV.csv"
DEFAULT_REF_RECORDS = XEE_FITS_DIR / "astra_sensitivity/sliding-window/scan_261106/records.json"

DEFAULT_MASSES = [
    0.4, 0.5, 0.6,
    1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7,
    4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 5.0, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7,
    5.8, 5.9, 6.0, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 7.0, 7.1, 7.2, 7.3, 7.4,
    7.5, 7.6, 7.7, 7.8, 7.9, 8.0, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 9.0
]


def load_signal_interpolation_parameters(dataset_folder_tag: str, eras: List[str]) -> Dict[str, Dict[str, float]]:
    """
    Load linear interpolation parameters for the Double Crystal Ball from dataset workspaces.
    Parameters: mean, sigma, alphaL, nL, alphaR, nR (par0 and par1 for each era).
    """
    import ROOT as R
    R.gROOT.SetBatch(True)
    R.RooMsgService.instance().setGlobalKillBelow(R.RooFit.WARNING)

    params_by_era = {}
    param_names = ["mean", "sigma", "alphaL", "nL", "alphaR", "nR"]

    for era in eras:
        ws_file_path = f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/background_modelling/datasets/{dataset_folder_tag}/{era}/dataset_data_region_full_binned_data_allCorrections_{era}_full.root"
        if not os.path.exists(ws_file_path):
            raise FileNotFoundError(f"Workspace dataset file not found: {ws_file_path}")

        tfile = R.TFile.Open(ws_file_path)
        if not tfile or tfile.IsZombie():
            raise IOError(f"Could not open ROOT file: {ws_file_path}")

        ws = tfile.Get("w")
        if not ws:
            raise KeyError(f"Workspace 'w' not found in {ws_file_path}")

        era_dict = {}
        for pname in param_names:
            p0_obj = ws.obj(f"{pname}_fit_par0_{era}")
            p1_obj = ws.obj(f"{pname}_fit_par1_{era}")
            if not p0_obj or not p1_obj:
                raise ValueError(f"Could not find {pname}_fit_par0/1_{era} in workspace")
            era_dict[f"{pname}_par0"] = float(p0_obj.getVal())
            era_dict[f"{pname}_par1"] = float(p1_obj.getVal())

        params_by_era[era] = era_dict
        tfile.Close()

    return params_by_era


def dcb_analytical_ppf_factory(mu: float, sigma: float, al: float, nl: float, ar: float, nr: float):
    """
    Construct the exact analytical quantile function (PPF / inverse CDF) for a Double Crystal Ball.
    """
    al = abs(al)
    ar = abs(ar)
    bl = nl / al - al
    br = nr / ar - ar
    sqrt_pi_2 = math.sqrt(math.pi / 2.0)

    A_L = math.pow(nl / al, nl) * math.exp(-0.5 * al * al)
    A_R = math.pow(nr / ar, nr) * math.exp(-0.5 * ar * ar)

    int_left_tail = (nl / al) * math.exp(-0.5 * al * al) / (nl - 1.0)
    int_right_tail = (nr / ar) * math.exp(-0.5 * ar * ar) / (nr - 1.0)
    int_left = sqrt_pi_2 * erf(al / math.sqrt(2.0)) + int_left_tail
    int_right = sqrt_pi_2 * erf(ar / math.sqrt(2.0)) + int_right_tail
    total_int = int_left + int_right

    p_left_boundary = int_left_tail / total_int
    p_right_boundary = (int_left + sqrt_pi_2 * erf(ar / math.sqrt(2.0))) / total_int

    def ppf(p: float) -> float:
        if p <= p_left_boundary:
            val = p * total_int * (nl - 1.0) / A_L
            t = bl - math.pow(val, 1.0 / (1.0 - nl))
        elif p <= p_right_boundary:
            arg = (p * total_int - int_left_tail) / sqrt_pi_2 - erf(al / math.sqrt(2.0))
            t = math.sqrt(2.0) * erfinv(arg)
        else:
            val = (1.0 - p) * total_int * (nr - 1.0) / A_R
            t = math.pow(val, 1.0 / (1.0 - nr)) - br
        return mu + sigma * t

    return ppf


def compute_shortest_95_interval(ppf_func, target_coverage: float = 0.95) -> Tuple[float, float, float]:
    """
    Find the shortest interval [a, b] containing target_coverage of the distribution.
    Returns: (lower, upper, width)
    """
    def interval_width(p_lo: float) -> float:
        return ppf_func(p_lo + target_coverage) - ppf_func(p_lo)

    res = minimize_scalar(
        interval_width,
        bounds=(1e-6, 1.0 - target_coverage - 1e-6),
        method="bounded",
        options={"xatol": 1e-12}
    )
    p_opt = float(res.x)
    lo = ppf_func(p_opt)
    hi = ppf_func(p_opt + target_coverage)
    return lo, hi, hi - lo


def derive_per_era_windows(masses: List[float], params_by_era: Dict[str, Dict[str, float]], eras: List[str]):
    """Compute shortest 95% interval for each mass point and each era."""
    results = {}
    for m in masses:
        results[m] = {}
        for era in eras:
            p = params_by_era[era]
            mu = p["mean_par0"] + p["mean_par1"] * m
            sigma = p["sigma_par0"] + p["sigma_par1"] * m
            al = p["alphaL_par0"] + p["alphaL_par1"] * m
            nl = p["nL_par0"] + p["nL_par1"] * m
            ar = p["alphaR_par0"] + p["alphaR_par1"] * m
            nr = p["nR_par0"] + p["nR_par1"] * m

            ppf = dcb_analytical_ppf_factory(mu, sigma, al, nl, ar, nr)
            lo, hi, width = compute_shortest_95_interval(ppf, 0.95)
            results[m][era] = {
                "lower": lo,
                "upper": hi,
                "width": width,
                "mu": mu,
                "sigma": sigma,
            }
    return results


def clip_sr_window(lo_ali: float, hi_ali: float, mass: float, cr_intervals: List[Tuple[float, float, str]]):
    """
    Clip aligned SR window against control regions.
    Any SR interval overlapping with a CR is clipped against the CR boundary:
      - Left clipping: when SR extends below CR upper boundary (lo_eff < cr_hi < hi_eff), clip left at cr_hi.
      - Right clipping: when SR extends above CR lower boundary (lo_eff < cr_lo < hi_eff), clip right at cr_lo.
    There is no fallback: if the signal peak falls within the CR, the SR is still strictly clipped
    against the CR boundary (the signal is fitted in the CR).
    """
    lo_eff = lo_ali
    hi_eff = hi_ali
    notes = []

    for cr_lo, cr_hi, cr_name in cr_intervals:
        # Left clipping: SR extends below CR upper boundary
        if lo_eff < cr_hi and hi_eff > cr_hi and lo_eff >= cr_lo:
            lo_eff = max(lo_eff, cr_hi)
            notes.append(f"clipped_left_at_{cr_name}_{cr_hi:.3f}")

        # Right clipping: SR extends above CR lower boundary
        if hi_eff > cr_lo and lo_eff < cr_lo:
            hi_eff = min(hi_eff, cr_lo)
            notes.append(f"clipped_right_at_{cr_name}_{cr_lo:.3f}")

    return lo_eff, hi_eff, notes


def load_reference_metadata(ref_csv_path: Path):
    """Load metadata (Selected CRs, Pilot, Recommended Envelope) from reference CSV if present."""
    metadata = {}
    if ref_csv_path.exists():
        with open(ref_csv_path, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                mass_str = row.get("Mass [GeV]", row.get("Massa [GeV]", ""))
                if not mass_str:
                    continue
                try:
                    m = round(float(mass_str), 2)
                except ValueError:
                    continue
                metadata[m] = {
                    "Selected CRs": row.get("Selected CRs", row.get("CR scelte", "")),
                    "Pilot": row.get("Pilot", row.get("Pilota", "—")),
                    "Recommended Envelope in SR": row.get("Recommended Envelope in SR", row.get("Envelope raccomandato in SR", "—")),
                    "ref_inv": row.get("95% Envelope [GeV]", row.get("Inviluppo 95% [GeV]", "")),
                    "ref_ali": row.get("Aligned Window [GeV]", row.get("Finestra allineata [GeV]", "")),
                    "ref_eff": row.get("Effective SR [GeV]", row.get("SR effettiva [GeV]", "")),
                    "ref_bin": int(row.get("SR Bins", row.get("Bin SR", 0))),
                }
    return metadata


def build_cr_interval_str(cr_names_str: str, cr_defs: Dict[str, Dict[str, Any]]) -> str:
    """Format CR interval string, e.g. '2.800 – 4.000 ∪ 0.650 – 1.155'."""
    tokens = [t.strip() for t in cr_names_str.split(",") if t.strip()]
    parts = []
    for t in tokens:
        if t in cr_defs:
            lo = cr_defs[t]["low"]
            hi = cr_defs[t]["high"]
            parts.append(f"{lo:.3f} – {hi:.3f}")
    return " ∪ ".join(parts) if parts else "—"


def plot_sliding_window_summary(
    masses: List[float],
    era_windows: Dict[float, Dict[str, Dict[str, float]]],
    table_rows: List[Dict[str, Any]],
    cr_defs: Dict[str, Dict[str, Any]],
    out_plot_dir: Path,
    folder_tag: str,
):
    """Generate publication-quality 2-panel diagnostic plot of sliding windows and SRs."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator
    import mplhep as hep
    hep.style.use("CMS")

    out_plot_dir.mkdir(parents=True, exist_ok=True)
    eras = ["2022", "2022EE", "2023", "2023BPix"]
    era_colors = {
        "2022": "#5790fc",       # Blue
        "2022EE": "#f89c20",     # Orange
        "2023": "#e42536",       # Red
        "2023BPix": "#964a8b",   # Violet
    }

    fig, (ax_top, ax_bot) = plt.subplots(
        2, 1, figsize=(11, 10.5), sharex=True, gridspec_kw={"height_ratios": [1, 1.3], "hspace": 0.14}
    )

    x = np.array(masses)
    # Split into continuous mass groups (breaks where diff > 0.15)
    splits = np.where(np.diff(x) > 0.15)[0] + 1
    groups = np.split(np.arange(len(x)), splits)

    # --- TOP PANEL: Width vs Mass ---
    for era in eras:
        c = era_colors[era]
        for j, g in enumerate(groups):
            w_vals = [era_windows[m][era]["width"] for m in x[g]]
            ax_top.plot(
                x[g], w_vals, color=c, label=era if j == 0 else None, marker=".", markersize=4.5, lw=1.5
            )

    # Envelope width
    for j, g in enumerate(groups):
        env_widths = [table_rows[i]["env_hi"] - table_rows[i]["env_lo"] for i in g]
        ax_top.plot(
            x[g], env_widths, color="black", ls="--", lw=1.8,
            label=r"Envelope (4 eras)" if j == 0 else None
        )

    ax_top.set_ylabel(r"95% width [GeV]", labelpad=12, fontsize=20)
    hep.cms.label(loc=0, data=False, label="Preliminary", com=13.6, ax=ax_top, lumi=None)
    ax_top.legend(ncol=5, loc="upper left", framealpha=0.9, fontsize=13)
    ax_top.grid(axis="both", alpha=0.25)

    # --- BOTTOM PANEL: Fit Mass Boundaries & CRs ---
    # Shaded bands for Control Regions with LaTeX math labels (using standard lightgray matching limits)
    math_labels = {
        "omega_phi": r"$\omega\,/\,\phi$",
        "charmonium": r"$J/\psi\,/\,\psi(2\mathrm{S})$",
        "upsilon": r"$\Upsilon(1\mathrm{S})\,/\,\Upsilon(2\mathrm{S})$",
    }
    for cr_name, cfg in cr_defs.items():
        lo, hi = cfg["low"], cfg["high"]
        lbl = math_labels.get(cr_name, cfg.get("label", cr_name))
        ax_bot.axhspan(lo, hi, color="lightgray", zorder=0, alpha=0.85)
        # Position label inside plot boundaries using axes coordinate for x (0.97, ha='right')
        ax_bot.text(
            0.97, (lo + hi) / 2.0, f"{lbl}  [{lo:.3f}, {hi:.3f}] GeV",
            transform=ax_bot.get_yaxis_transform(),
            va="center", ha="right", fontsize=11, color="#333333", fontweight="semibold",
            #bbox=dict(fc="white", ec="none", alpha=0.8, pad=2.5)
        )

    # Per-era boundaries (low and high)
    for era in eras:
        c = era_colors[era]
        for j, g in enumerate(groups):
            lo_era = [era_windows[m][era]["lower"] for m in x[g]]
            hi_era = [era_windows[m][era]["upper"] for m in x[g]]
            ax_bot.plot(x[g], lo_era, color=c, lw=1.2, ls="-.", alpha=0.85, label=f"{era} 95% bounds" if j == 0 else None)
            ax_bot.plot(x[g], hi_era, color=c, lw=1.2, ls="-.", alpha=0.85)

    # Effective SR boundaries
    lo_eff = np.array([r["eff_lo"] for r in table_rows])
    hi_eff = np.array([r["eff_hi"] for r in table_rows])

    for j, g in enumerate(groups):
        ax_bot.fill_between(
            x[g], lo_eff[g], hi_eff[g],
            color="#85D1FB", alpha=0.55,
            label=r"Effective SR (clipped to CRs)" if j == 0 else None,
            zorder=2
        )
        ax_bot.plot(x[g], lo_eff[g], color="#1a6085", lw=1.4, zorder=3)
        ax_bot.plot(x[g], hi_eff[g], color="#1a6085", lw=1.4, zorder=3)
        ax_bot.plot(
            x[g], x[g], ":", color="#173c50", lw=1.4, zorder=4,
            label=r"Hypothesized mass $m_X$" if j == 0 else None
        )

    # Highlight reference points (e.g. 2.0, 5.0, 7.0 GeV)
    for ref_m in [2.0, 5.0, 7.0]:
        if ref_m in masses:
            idx = masses.index(ref_m)
            ax_bot.plot([ref_m, ref_m], [lo_eff[idx], hi_eff[idx]], color="#123651", lw=2, marker="_", ms=8, zorder=5)
            ax_bot.annotate(
                f"{hi_eff[idx] - lo_eff[idx]:.2f} GeV",
                (ref_m, (lo_eff[idx] + hi_eff[idx]) / 2.0),
                xytext=(-7, 0), textcoords="offset points", ha="right", va="center",
                fontsize=9.5, bbox=dict(fc="white", ec="none", alpha=0.9, pad=1.5), zorder=6
            )

    ax_bot.set_xlabel(r"$m_X$ [GeV]", fontsize=16)
    ax_bot.set_ylabel(r"$m_{ee}$ fit range [GeV]", labelpad=12, fontsize=20)
    ax_bot.set_ylim(0, 11.0)
    ax_bot.set_xlim(0.2, 9.8)
    ax_bot.xaxis.set_major_locator(MultipleLocator(1))
    ax_bot.legend(loc="upper left", ncol=2, framealpha=0.9, fontsize=11)
    ax_bot.grid(axis="both", alpha=0.25)

    fig.align_ylabels([ax_top, ax_bot])
    fig.subplots_adjust(left=0.15, right=0.96, top=0.92, bottom=0.10)
    out_png = out_plot_dir / "sliding_window_sr.png"
    out_pdf = out_plot_dir / "sliding_window_sr.pdf"
    fig.savefig(str(out_png), dpi=180)
    fig.savefig(str(out_pdf))
    plt.close(fig)
    print(f">> Saved diagnostic plots to: {out_png} and {out_pdf}")
    return out_png


def main():
    parser = argparse.ArgumentParser(description="Derive Sliding Window SR boundaries for Xee analysis.")
    parser.add_argument("--dataset_folder_tag", type=str, default="261106", help="Tag for dataset workspaces (default: 261106)")
    parser.add_argument("--folder_tag", type=str, default="261118", help="Output folder tag (default: 261118)")
    parser.add_argument("--cr_config", "--cr_definitions", dest="cr_config", type=str, default=None, help="Optional path to custom CR configuration JSON")
    parser.add_argument("--masses", type=str, default=None, help="Comma-separated list of mass points (default: all 69 standard masses)")
    parser.add_argument("--out_csv", type=str, default=None, help="Output path for tabella_SR_CR_5MeV.csv")
    parser.add_argument("--out_json", type=str, default=None, help="Output path for records.json")
    parser.add_argument("--out_plot_dir", type=str, default=None, help="Output directory for plots")
    parser.add_argument("--reference_csv", type=str, default=str(DEFAULT_REF_CSV), help="Reference CSV to compare against")
    parser.add_argument("--reference_json", type=str, default=str(DEFAULT_REF_RECORDS), help="Reference records.json")
    parser.add_argument("--plot", action="store_true", default=True, help="Produce diagnostic summary plot")
    parser.add_argument("--no_plot", action="store_false", dest="plot", help="Disable plotting")
    args = parser.parse_args()

    eras = ["2022", "2022EE", "2023", "2023BPix"]

    # Parse masses
    if args.masses:
        masses = [float(x.strip()) for x in args.masses.split(",") if x.strip()]
    else:
        masses = DEFAULT_MASSES

    # Setup CR configuration
    cr_defs = get_cr_definitions(Path(args.cr_config) if args.cr_config else None)
    cr_intervals = get_clipping_intervals(Path(args.cr_config) if args.cr_config else None)

    print("=" * 80)
    print(f">> [1] Loading signal interpolation parameters from workspaces (tag: {args.dataset_folder_tag})")
    print("=" * 80)
    params_by_era = load_signal_interpolation_parameters(args.dataset_folder_tag, eras)
    for era in eras:
        p = params_by_era[era]
        print(f"  [{era}] mu = {p['mean_par0']:.6f} + {p['mean_par1']:.6f}*M, sigma = {p['sigma_par0']:.6f} + {p['sigma_par1']:.6f}*M")

    print("\n" + "=" * 80)
    print(f">> [2] Active Control Region Definitions:")
    print("=" * 80)
    for c_lo, c_hi, c_name in cr_intervals:
        print(f"  - {c_name:12s}: [{c_lo:.3f}, {c_hi:.3f}] GeV")

    print("\n" + "=" * 80)
    print(f">> [3] Deriving 95% DCB intervals and cross-era envelopes across {len(masses)} mass points")
    print("=" * 80)
    era_windows = derive_per_era_windows(masses, params_by_era, eras)

    # Load reference metadata if present
    ref_csv_path = Path(args.reference_csv)
    ref_meta = load_reference_metadata(ref_csv_path)

    table_rows = []
    records_list = []
    discrepancies = []

    for m in masses:
        m_round = round(m, 2)
        lows = [era_windows[m][era]["lower"] for era in eras]
        highs = [era_windows[m][era]["upper"] for era in eras]

        # Envelope
        env_lo = min(lows)
        env_hi = max(highs)

        # 5 MeV alignment
        ali_lo = math.floor(env_lo / 0.005 + 1e-9) * 0.005
        ali_hi = math.ceil(env_hi / 0.005 - 1e-9) * 0.005

        # CR clipping
        eff_lo, eff_hi, clip_notes = clip_sr_window(ali_lo, ali_hi, m, cr_intervals)
        n_bins = round((eff_hi - eff_lo) / 0.005)

        # Metadata
        meta = ref_meta.get(m_round, {})
        cr_selected = meta.get("Selected CRs", meta.get("CR scelte", ""))
        # Fallback if no reference
        if not cr_selected:
            if m < 1.4: cr_selected = "charmonium, omega_phi"
            elif m < 2.8: cr_selected = "charmonium"
            elif m < 6.8: cr_selected = "charmonium, upsilon"
            else: cr_selected = "upsilon"

        cr_intervals_str = build_cr_interval_str(cr_selected, cr_defs)
        pilot = meta.get("Pilot", meta.get("Pilota", "—"))
        envelope_rec = meta.get("Recommended Envelope in SR", meta.get("Envelope raccomandato in SR", "—"))

        # Compare with reference
        if meta:
            ref_eff = meta.get("ref_eff", "")
            ref_bin = meta.get("ref_bin", 0)
            if ref_eff:
                ref_eff_nums = list(map(float, re.findall(r"[0-9]+\.[0-9]+", ref_eff)))
                if len(ref_eff_nums) == 2:
                    ref_lo, ref_hi = ref_eff_nums
                    diff_lo = abs(eff_lo - ref_lo)
                    diff_hi = abs(eff_hi - ref_hi)
                    diff_bins = n_bins - ref_bin
                    if diff_lo > 1e-4 or diff_hi > 1e-4 or diff_bins != 0:
                        discrepancies.append({
                            "mass": m,
                            "new_eff": f"{eff_lo:.3f} – {eff_hi:.3f}",
                            "ref_eff": f"{ref_lo:.3f} – {ref_hi:.3f}",
                            "new_bins": n_bins,
                            "ref_bins": ref_bin,
                            "diff_bins": diff_bins,
                            "notes": "; ".join(clip_notes) if clip_notes else "boundary_shift"
                        })

        table_rows.append({
            "mass": m,
            "env_lo": env_lo,
            "env_hi": env_hi,
            "ali_lo": ali_lo,
            "ali_hi": ali_hi,
            "eff_lo": eff_lo,
            "eff_hi": eff_hi,
            "bins": n_bins,
            "cr_selected": cr_selected,
            "cr_intervals": cr_intervals_str,
            "pilot": pilot,
            "envelope_rec": envelope_rec,
        })

        records_list.append({
            "eligible": True,
            "mass": round(m, 4),
            "sr_segments": [[round(eff_lo, 5), round(eff_hi, 5)]],
            "selected_CRs": [s.strip() for s in cr_selected.split(",") if s.strip()],
        })

    # Output paths
    default_out_dir = TOP_DIR / f"cards/{args.folder_tag}/sliding_window_definitions"
    default_out_dir.mkdir(parents=True, exist_ok=True)

    out_csv = Path(args.out_csv) if args.out_csv else default_out_dir / "tabella_SR_CR_5MeV.csv"
    out_json = Path(args.out_json) if args.out_json else default_out_dir / "records.json"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    out_json.parent.mkdir(parents=True, exist_ok=True)

    # Write CSV
    with open(out_csv, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Mass [GeV]",
            "95% Envelope [GeV]",
            "Aligned Window [GeV]",
            "Effective SR [GeV]",
            "SR Bins",
            "Selected CRs",
            "CR Intervals [GeV]",
            "Pilot",
            "Recommended Envelope in SR",
        ])
        for r in table_rows:
            writer.writerow([
                f"{r['mass']:.1f}",
                f"{r['env_lo']:.5f} – {r['env_hi']:.5f}",
                f"{r['ali_lo']:.3f} – {r['ali_hi']:.3f}",
                f"{r['eff_lo']:.3f} – {r['eff_hi']:.3f}",
                r["bins"],
                r["cr_selected"],
                r["cr_intervals"],
                r["pilot"],
                r["envelope_rec"],
            ])
    print(f"\n>> [4] Wrote updated table CSV to: {out_csv}")

    # Write JSON
    with open(out_json, "w") as f:
        json.dump(records_list, f, indent=2)
    print(f">> [5] Wrote updated records JSON to: {out_json}")

    # Back up region definitions and CR definitions to output EOS folder
    eos_cards_dir = TOP_DIR / f"cards/{args.folder_tag}"
    eos_cards_dir.mkdir(parents=True, exist_ok=True)
    backup_region_config(eos_cards_dir)
    backup_region_config(default_out_dir)

    # Comparison Report
    print("\n" + "=" * 80)
    print(f">> [6] COMPARISON REPORT AGAINST REFERENCE TABLE ({ref_csv_path.name}):")
    print("=" * 80)
    n_exact = len(masses) - len(discrepancies)
    print(f"Total points evaluated: {len(masses)}")
    print(f"Identical points:       {n_exact}")
    print(f"Discrepancies:          {len(discrepancies)}")
    if discrepancies:
        print("\n" + "-" * 95)
        print(f"{'Mass [GeV]':<12} | {'Reference SR':<18} | {'New SR':<18} | {'Ref Bins':<10} | {'New Bins':<10} | {'Delta':<6} | Notes")
        print("-" * 95)
        for d in discrepancies:
            print(f"{d['mass']:<12.1f} | {d['ref_eff']:<18} | {d['new_eff']:<18} | {d['ref_bins']:<10} | {d['new_bins']:<10} | {d['diff_bins']:<+6d} | {d['notes']}")
        print("-" * 95)
    else:
        print(">> ALL mass points match reference boundaries exactly!")

    # Plotting
    if args.plot:
        if args.out_plot_dir:
            out_plot_dir = Path(args.out_plot_dir)
        else:
            out_plot_dir = Path(f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.folder_tag}/fitDiagnostics_grid_data_true_envelope_allCorrections_binned/mu0/sliding_window_sr")

        print("\n" + "=" * 80)
        print(f">> [7] Generating summary and diagnostic plot in: {out_plot_dir}")
        print("=" * 80)
        plot_sliding_window_summary(
            masses=masses,
            era_windows=era_windows,
            table_rows=table_rows,
            cr_defs=cr_defs,
            out_plot_dir=out_plot_dir,
            folder_tag=args.folder_tag,
        )
        backup_region_config(out_plot_dir)


if __name__ == "__main__":
    main()
