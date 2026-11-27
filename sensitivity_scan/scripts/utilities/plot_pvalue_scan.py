import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import pickle
import ROOT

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


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Plot p-value or significance scan from a pickle file.")
    parser.add_argument("--input-pkl", required=True, help="Input pickle with masses and p-values/significances.")
    parser.add_argument("--outfolder", required=True, help="Output folder for plots.")
    parser.add_argument("--out-tag", required=True, help="Tag for output plot filenames.")
    parser.add_argument("--lumi", type=float, default=6.8, help="Luminosity label (default: 6.8).")
    parser.add_argument(
        "--plot-type",
        choices=["pvalue", "significance"],
        default="pvalue",
        help="Whether to plot p-value or significance (default: pvalue).",
    )
    parser.add_argument(
        "--signed",
        action="store_true",
        default=False,
        help="Center significance plot at 0 spanning +/- 5 sigma.",
    )
    parser.add_argument(
        "--max-sigma",
        type=float,
        default=5.0,
        help="Maximum sigma to plot / consider valid (default: 5.0). Outliers beyond this are ignored.",
    )
    parser.add_argument(
        "--sliding_window",
        "--sliding-window",
        action="store_true",
        default=False,
        dest="sliding_window",
        help="Enable sliding-window mode: mask CRs and prevent connecting lines across CR gaps or missing points.",
    )
    parser.add_argument(
        "--unmask_cr",
        "--unmask_crs",
        dest="unmask_cr",
        nargs="*",
        default=None,
        help="Optional CR names to unmask when --sliding_window is active (e.g. 'jpsi' 'psi2s' 'upsilon' or 'all').",
    )
    parser.add_argument(
        "--regions_config",
        type=str,
        default=None,
        help="Path to custom region definitions JSON (default: scripts/utilities/region_definitions.json)",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    hep.set_style("CMS")

    with open(args.input_pkl, "rb") as f:
        data = pickle.load(f)

    masses = np.array(data["masses"])
    values = np.array(data.get("significances") if args.plot_type == "significance" else data.get("pvalues", data.get("significances")))

    sorted_indices = np.argsort(masses)
    # only plot up to mass of 10 GeV
    sorted_indices = sorted_indices[masses[sorted_indices] <= 10.0]
    masses = masses[sorted_indices]
    values = values[sorted_indices]

    # Ignore outliers beyond max_sigma
    if args.plot_type == "significance":
        valid_mask = np.isfinite(values) & (np.abs(values) <= args.max_sigma)
        if not np.all(valid_mask):
            dropped_m = masses[~valid_mask]
            dropped_v = values[~valid_mask]
            print(f">> Ignoring {len(dropped_m)} significance outlier(s) beyond {args.max_sigma} sigma: {list(zip(dropped_m, dropped_v))}")
        masses = masses[valid_mask]
        values = values[valid_mask]
    else:
        min_pval = float(ROOT.Math.normal_cdf_c(args.max_sigma))
        valid_mask = np.isfinite(values) & (values >= min_pval) & (values <= 1.0)
        if not np.all(valid_mask):
            dropped_m = masses[~valid_mask]
            dropped_v = values[~valid_mask]
            print(f">> Ignoring {len(dropped_m)} p-value outlier(s) with p-value < {min_pval:.2e} (> {args.max_sigma} sigma): {list(zip(dropped_m, dropped_v))}")
        masses = masses[valid_mask]
        values = values[valid_mask]

    # Filter points in masked Control Regions when sliding_window is enabled
    if args.sliding_window:
        cr_keep = [not is_in_masked_cr(m, args.unmask_cr, args.regions_config)[0] for m in masses]
        masses = masses[cr_keep]
        values = values[cr_keep]

    fig, ax = plt.subplots(figsize=(14, 10))

    # Segment curves across gaps (> 0.15 GeV) so lines never connect across missing points or CRs
    segments = []
    if len(masses) > 0:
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

    for seg_m, seg_v in segments:
        ax.plot(seg_m, seg_v, marker="o", linestyle="-", color="black", zorder=5)

    x_min = 0
    x_max = np.max(masses) + 0.5
    # x_min = max(0.0, float(np.min(masses)) - 0.2) if len(masses) > 0 else 0.0
    #x_max = 10.0 if (len(masses) > 0 and np.max(masses) >= 8.0) else (float(np.max(masses)) + 0.2 if len(masses) > 0 else 10.0)

    if args.sliding_window:
        if get_cr_masks is None:
            raise RuntimeError("region_definitions.get_cr_masks could not be imported.")
        all_masks = get_cr_masks(args.regions_config)

        norm_unmask = [str(x).strip().lower() for x in (args.unmask_cr or [])] if args.unmask_cr is not None else []
        unmask_all = (args.unmask_cr is not None and (len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask))

        if not unmask_all:
            for cr in all_masks:
                cname = cr.get("name", "").lower()
                if cname not in norm_unmask:
                    if float(cr["low"]) <= x_max and float(cr["high"]) >= x_min:
                        ax.axvspan(float(cr["low"]), float(cr["high"]), color="lightgray", alpha=0.8, zorder=2)

        ax.set_axisbelow(False)
        ax.spines["bottom"].set_zorder(999)
        ax.spines["left"].set_zorder(999)
        ax.spines["top"].set_zorder(999)
        ax.spines["right"].set_zorder(999)

    ax.set_xlim(x_min, x_max)
    ax.set_xlabel("$m_X$ [GeV]")

    if args.plot_type == "pvalue":
        ax.set_ylabel("p-value")
        ax.set_yscale("log")
        min_pval = float(ROOT.Math.normal_cdf_c(args.max_sigma))
        ax.set_ylim(min_pval * 0.5, 1.1)

        sigma_levels = [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]
        for sigma in sigma_levels:
            pval = float(ROOT.Math.normal_cdf_c(sigma))
            ax.axhline(pval, color="red", linestyle="--")
            ax.text(
                1.02,
                pval,
                f"{sigma}$\\sigma$",
                color="red",
                va="center",
                transform=ax.get_yaxis_transform(),
            )
    else:
        ax.set_ylabel("Significance [$\\sigma$]")
        is_signed = args.signed or np.any(values < 0) or "signed" in args.out_tag.lower()

        if is_signed:
            # Fixed at max_sigma with 0.5 padding so 5 sigma lines are clearly visible
            bound = args.max_sigma + 0.5
            ax.set_ylim(-bound, bound)
            ax.axhline(0, color="gray", linestyle="-", linewidth=1.2, alpha=0.8)
            sigma_levels = [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]
            for sigma in sigma_levels:
                ax.axhline(sigma, color="red", linestyle="--", alpha=0.7)
                ax.text(
                    1.02,
                    sigma,
                    f"+{sigma}$\\sigma$",
                    color="red",
                    va="center",
                    transform=ax.get_yaxis_transform(),
                )
                ax.axhline(-sigma, color="blue", linestyle="--", alpha=0.7)
                ax.text(
                    1.02,
                    -sigma,
                    f"-{sigma}$\\sigma$",
                    color="blue",
                    va="center",
                    transform=ax.get_yaxis_transform(),
                )
        else:
            max_val = args.max_sigma + 0.5
            ax.set_ylim(0.0, max_val)
            sigma_levels = [s for s in [1, 2, 3, 4, 5] if s <= args.max_sigma]
            for sigma in sigma_levels:
                ax.axhline(sigma, color="red", linestyle="--")
                ax.text(
                    1.02,
                    sigma,
                    f"{sigma}$\\sigma$",
                    color="red",
                    va="center",
                    transform=ax.get_yaxis_transform(),
                )

    ax.grid()
    hep.cms.label(loc=0, data=True, label="Preliminary", com=13.6, ax=ax, lumi=args.lumi)

    output_dir = Path(args.outfolder)
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = "significance_scan" if args.plot_type == "significance" else "pvalue_scan"
    for ext in ["png", "pdf"]:
        fig.savefig(output_dir / f"{prefix}_{args.out_tag}.{ext}")


if __name__ == "__main__":
    main()