#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import matplotlib.pyplot as plt
import mplhep as hep
import numpy as np
import uproot

hep.style.use("CMS")
cms_palette = [
    "#5790fc",  # Blue (Chebyshev)
    "#f89c20",  # Orange (Logpoly)
    "#e42536",  # Red
    "#964a8b",  # Purple
    "#9c9ca1",  # Gray
    "#7a21dd",  # Violet
]

BKG_FUNCTION_LABELS = ["Chebyshev", "Logpoly"]

LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}

REGION_BOUNDS = {
    "region0": (0.5, 2.2),
    "region1": (2.2, 7.0),
    "region2": (6.0, 11.0),
}


def mass_in_selected_regions(mass, regions):
    for region in regions:
        if region in REGION_BOUNDS:
            low, high = REGION_BOUNDS[region]
            if low <= mass <= high:
                return True
    return False


def read_toy_r_triplet(root_path, r_bound=79.9):
    """Return per-toy (vals, r_up, r_down) arrays with filtering logic."""
    try:
        with uproot.open(root_path) as f:
            if "tree_fit_sb" in f:
                t = f["tree_fit_sb"]
                arr = t.arrays(["r", "rLoErr", "rHiErr"], library="np")
                vals = np.array(arr["r"], dtype=float)
                err_up = np.array(arr["rHiErr"], dtype=float)
                err_down = np.array(arr["rLoErr"], dtype=float)
                r_up = vals + err_up
                r_down = vals - err_down
            elif "limit" in f:
                arr = f["limit"].arrays(library="np")
                if "quantileExpected" not in arr.dtype.names or "limit" not in arr.dtype.names:
                    return None

                q = np.array(arr["quantileExpected"], dtype=float)
                lim = np.array(arr["limit"], dtype=float)

                central_mask = np.abs(q - 0.5) < 0.01
                up_mask = np.abs(q - 0.83999) < 0.01
                down_mask = np.abs(q - 0.15999) < 0.01

                vals = lim[central_mask]
                r_up = lim[up_mask]
                r_down = lim[down_mask]
            else:
                return None

            if vals.size == 0:
                return None

            n_common = min(vals.size, r_up.size, r_down.size)
            vals = vals[:n_common]
            r_up = r_up[:n_common]
            r_down = r_down[:n_common]

            # Filter non-finite and unphysical bounds
            finite_mask = np.isfinite(vals) & np.isfinite(r_up) & np.isfinite(r_down)
            vals = vals[finite_mask]
            r_up = r_up[finite_mask]
            r_down = r_down[finite_mask]

            if vals.size == 0:
                return None

            # Filter out toys pegged at the extreme boundaries
            boundary_mask = (np.abs(vals) >= r_bound) | (np.abs(r_up) >= r_bound + 10) | (np.abs(r_down) >= r_bound + 10)
            vals = vals[~boundary_mask]
            r_up = r_up[~boundary_mask]
            r_down = r_down[~boundary_mask]

            # Invert inverted uncertainties if any
            invalid_err = r_up < vals
            if np.any(invalid_err):
                r_up[invalid_err] = vals[invalid_err]
            invalid_err_down = r_down > vals
            if np.any(invalid_err_down):
                r_down[invalid_err_down] = vals[invalid_err_down]

            if vals.size == 0:
                return None

            return vals, r_up, r_down
    except Exception as e:
        print(f"Error reading {root_path}: {e}")
        return None


def compute_envelope_stats_from_branches(cheb_path, logpoly_path, nominal_r=0.0):
    """Compute envelope stats by selecting the per-toy winner between Chebyshev and Logpoly based on nll_min."""
    try:
        with uproot.open(cheb_path) as f1, uproot.open(logpoly_path) as f2:
            t1 = f1["tree_fit_sb"].arrays(["r", "rLoErr", "rHiErr", "nll_min", "fit_status"], library="np")
            t2 = f2["tree_fit_sb"].arrays(["r", "rLoErr", "rHiErr", "nll_min", "fit_status"], library="np")

        n = min(len(t1["r"]), len(t2["r"]))
        if n < 2:
            return None

        r1, err_up1, err_down1, nll1, st1 = (
            t1["r"][:n],
            t1["rHiErr"][:n],
            t1["rLoErr"][:n],
            t1["nll_min"][:n],
            t1["fit_status"][:n],
        )
        r2, err_up2, err_down2, nll2, st2 = (
            t2["r"][:n],
            t2["rHiErr"][:n],
            t2["rLoErr"][:n],
            t2["nll_min"][:n],
            t2["fit_status"][:n],
        )

        r_bound = 79.9
        valid1 = np.isfinite(r1) & np.isfinite(nll1) & (np.abs(r1) < r_bound)
        valid2 = np.isfinite(r2) & np.isfinite(nll2) & (np.abs(r2) < r_bound)

        win1 = np.where(valid1 & valid2, nll1 <= nll2, valid1)
        both_invalid = (~valid1) & (~valid2)
        valid_toys = ~both_invalid
        if np.sum(valid_toys) < 2:
            return None

        r_win = np.where(win1, r1, r2)[valid_toys]
        err_up_win = np.where(win1, err_up1, err_up2)[valid_toys]
        err_down_win = np.where(win1, err_down1, err_down2)[valid_toys]

        mean_r = float(np.mean(r_win))
        std_r = float(np.std(r_win, ddof=1))
        x = r_win - nominal_r
        if std_r > 1e-9:
            bias = float(np.mean(x) / std_r)
            rng = np.random.default_rng(12345)
            reps = rng.choice(x, (2000, len(x)))
            rep_stds = reps.std(axis=1, ddof=1)
            valid = rep_stds > 1e-9
            if np.any(valid):
                lo, hi = np.quantile(reps[valid].mean(axis=1) / rep_stds[valid], [0.025, 0.975])
                lo, hi = float(lo), float(hi)
            else:
                lo, hi = bias, bias
        else:
            bias, lo, hi = 0.0, 0.0, 0.0

        sigma_i = np.where(r_win > nominal_r, err_down_win, err_up_win)
        valid_sigma = sigma_i > 1e-6
        if np.any(valid_sigma):
            pulls = (r_win[valid_sigma] - nominal_r) / sigma_i[valid_sigma]
            pulls = pulls[np.isfinite(pulls)]
            mean_pull = float(np.mean(pulls)) if pulls.size > 0 else 0.0
            std_pull = float(np.std(pulls)) if pulls.size > 0 else 1.0
        else:
            mean_pull, std_pull = 0.0, 1.0

        return {
            "mean": mean_r,
            "std": std_r,
            "err_up": float(np.mean(err_up_win)),
            "err_down": float(np.mean(err_down_win)),
            "bias": bias,
            "lo": lo,
            "hi": hi,
            "mean_pull": mean_pull,
            "std_pull": std_pull,
            "n_valid": int(len(r_win)),
        }
    except Exception as e:
        print(f"Error computing envelope winner stats from {cheb_path} and {logpoly_path}: {e}")
        return None


def compute_logspace_envelope_stats_from_branches(cheb_path, logpoly_path, nominal_r=0.0):
    """Compute envelope stats in log space by selecting the per-toy winner between Chebyshev and Logpoly based on nll_min."""
    if nominal_r <= 0:
        return None
    try:
        with uproot.open(cheb_path) as f1, uproot.open(logpoly_path) as f2:
            t1 = f1["tree_fit_sb"].arrays(["r", "rLoErr", "rHiErr", "nll_min", "fit_status"], library="np")
            t2 = f2["tree_fit_sb"].arrays(["r", "rLoErr", "rHiErr", "nll_min", "fit_status"], library="np")

        n = min(len(t1["r"]), len(t2["r"]))
        if n < 2:
            return None

        r1, err_up1, err_down1, nll1, st1 = (
            t1["r"][:n],
            t1["rHiErr"][:n],
            t1["rLoErr"][:n],
            t1["nll_min"][:n],
            t1["fit_status"][:n],
        )
        r2, err_up2, err_down2, nll2, st2 = (
            t2["r"][:n],
            t2["rHiErr"][:n],
            t2["rLoErr"][:n],
            t2["nll_min"][:n],
            t2["fit_status"][:n],
        )

        r_bound = 79.9
        valid1 = np.isfinite(r1) & np.isfinite(nll1) & (np.abs(r1) < r_bound)
        valid2 = np.isfinite(r2) & np.isfinite(nll2) & (np.abs(r2) < r_bound)

        win1 = np.where(valid1 & valid2, nll1 <= nll2, valid1)
        both_invalid = (~valid1) & (~valid2)
        valid_toys = ~both_invalid
        if np.sum(valid_toys) < 2:
            return None

        r_win = np.where(win1, r1, r2)[valid_toys]
        err_up_win = np.where(win1, err_up1, err_up2)[valid_toys]
        err_down_win = np.where(win1, err_down1, err_down2)[valid_toys]

        # Filter strictly positive values for log transformation
        valid_pos = (r_win > 1e-4) & (r_win - err_down_win > 1e-4) & (err_up_win > 0)
        r_win = r_win[valid_pos]
        err_up_win = err_up_win[valid_pos]
        err_down_win = err_down_win[valid_pos]

        if len(r_win) < 2:
            return None

        y = np.log(r_win)
        y_inj = np.log(nominal_r)

        mean_y = float(np.mean(y))
        std_y = float(np.std(y, ddof=1))
        x = y - y_inj
        if std_y > 1e-9:
            bias = float(np.mean(x) / std_y)
            rng = np.random.default_rng(12345)
            reps = rng.choice(x, (2000, len(x)))
            rep_stds = reps.std(axis=1, ddof=1)
            valid = rep_stds > 1e-9
            if np.any(valid):
                lo, hi = np.quantile(reps[valid].mean(axis=1) / rep_stds[valid], [0.025, 0.975])
                lo, hi = float(lo), float(hi)
            else:
                lo, hi = bias, bias
        else:
            bias, lo, hi = 0.0, 0.0, 0.0

        # Exact likelihood log-quantiles for asymmetric errors
        sigma_y_up = np.log(1.0 + err_up_win / r_win)
        sigma_y_down = -np.log(np.maximum(1e-4, 1.0 - err_down_win / r_win))

        sigma_y = np.where(y > y_inj, sigma_y_down, sigma_y_up)
        valid_sigma = sigma_y > 1e-6
        if np.any(valid_sigma):
            pulls = (y[valid_sigma] - y_inj) / sigma_y[valid_sigma]
            pulls = pulls[np.isfinite(pulls)]
            mean_pull = float(np.mean(pulls)) if pulls.size > 0 else 0.0
            std_pull = float(np.std(pulls, ddof=1)) if pulls.size > 1 else 1.0
        else:
            mean_pull, std_pull = 0.0, 1.0

        return {
            "mean": mean_y,
            "std": std_y,
            "err_up": float(np.mean(sigma_y_up)),
            "err_down": float(np.mean(sigma_y_down)),
            "bias": bias,
            "lo": lo,
            "hi": hi,
            "mean_pull": mean_pull,
            "std_pull": std_pull,
            "n_valid": int(len(r_win)),
        }
    except Exception as e:
        print(f"Error computing log-space envelope winner stats from {cheb_path} and {logpoly_path}: {e}")
        return None


def read_limit_stats(root_path, nominal_r=0.0):
    """Calculates both ensemble bias and pull statistics."""
    selected = read_toy_r_triplet(root_path)
    if selected is None:
        return None

    vals, r_up, r_down = selected
    n_toys = len(vals)
    if n_toys < 2:
        return None

    mean_r = float(np.mean(vals))
    std_r = float(np.std(vals, ddof=1))

    err_up = r_up - vals
    err_down = vals - r_down

    mean_err_up = float(np.mean(err_up))
    mean_err_down = float(np.mean(err_down))

    # Standard CMS bias: (mean(r) - nominal_r) / std(r)
    x = vals - nominal_r
    if std_r > 1e-9:
        bias = float(np.mean(x) / std_r)
        # Bootstrap 95% CL error on bias (2000 replicates)
        rng = np.random.default_rng(12345)
        reps = rng.choice(x, (2000, len(x)))
        rep_stds = reps.std(axis=1, ddof=1)
        valid = rep_stds > 1e-9
        if np.any(valid):
            lo, hi = np.quantile(reps[valid].mean(axis=1) / rep_stds[valid], [0.025, 0.975])
            lo, hi = float(lo), float(hi)
        else:
            lo, hi = bias, bias
    else:
        bias, lo, hi = 0.0, 0.0, 0.0

    # Individual pulls (r - nominal_r) / sigma_i
    sigma_i = np.where(vals > nominal_r, err_down, err_up)
    valid_sigma = sigma_i > 1e-6
    if np.any(valid_sigma):
        pulls = (vals[valid_sigma] - nominal_r) / sigma_i[valid_sigma]
        pulls = pulls[np.isfinite(pulls)]
        mean_pull = float(np.mean(pulls)) if pulls.size > 0 else 0.0
        std_pull = float(np.std(pulls)) if pulls.size > 0 else 1.0
    else:
        mean_pull, std_pull = 0.0, 1.0

    return {
        "mean": mean_r,
        "std": std_r,
        "err_up": mean_err_up,
        "err_down": mean_err_down,
        "bias": bias,
        "lo": lo,
        "hi": hi,
        "mean_pull": mean_pull,
        "std_pull": std_pull,
        "n_valid": n_toys,
    }


def read_logspace_limit_stats(root_path, nominal_r=0.0):
    """Calculates log-space ensemble bias and pull statistics."""
    if nominal_r <= 0:
        return None

    selected = read_toy_r_triplet(root_path)
    if selected is None:
        return None

    vals, r_up, r_down = selected
    err_up = r_up - vals
    err_down = vals - r_down

    valid_pos = (vals > 1e-4) & (vals - err_down > 1e-4) & (err_up > 0)
    vals = vals[valid_pos]
    err_up = err_up[valid_pos]
    err_down = err_down[valid_pos]

    n_toys = len(vals)
    if n_toys < 2:
        return None

    y = np.log(vals)
    y_inj = np.log(nominal_r)

    mean_y = float(np.mean(y))
    std_y = float(np.std(y, ddof=1))

    # Standardized log-bias: (mean(ln r) - ln r_inj) / std(ln r)
    x = y - y_inj
    if std_y > 1e-9:
        bias = float(np.mean(x) / std_y)
        rng = np.random.default_rng(12345)
        reps = rng.choice(x, (2000, len(x)))
        rep_stds = reps.std(axis=1, ddof=1)
        valid = rep_stds > 1e-9
        if np.any(valid):
            lo, hi = np.quantile(reps[valid].mean(axis=1) / rep_stds[valid], [0.025, 0.975])
            lo, hi = float(lo), float(hi)
        else:
            lo, hi = bias, bias
    else:
        bias, lo, hi = 0.0, 0.0, 0.0

    # Asymmetric uncertainties in log space
    sigma_y_up = np.log(1.0 + err_up / vals)
    sigma_y_down = -np.log(np.maximum(1e-4, 1.0 - err_down / vals))

    sigma_y = np.where(y > y_inj, sigma_y_down, sigma_y_up)
    valid_sigma = sigma_y > 1e-6
    if np.any(valid_sigma):
        pulls = (y[valid_sigma] - y_inj) / sigma_y[valid_sigma]
        pulls = pulls[np.isfinite(pulls)]
        mean_pull = float(np.mean(pulls)) if pulls.size > 0 else 0.0
        std_pull = float(np.std(pulls, ddof=1)) if pulls.size > 1 else 1.0
    else:
        mean_pull, std_pull = 0.0, 1.0

    return {
        "mean": mean_y,
        "std": std_y,
        "err_up": float(np.mean(sigma_y_up)),
        "err_down": float(np.mean(sigma_y_down)),
        "bias": bias,
        "lo": lo,
        "hi": hi,
        "mean_pull": mean_pull,
        "std_pull": std_pull,
        "n_valid": n_toys,
    }


def read_toy_distributions(root_path, nominal_r=0.0):
    selected = read_toy_r_triplet(root_path)
    if selected is None:
        return np.array([], dtype=float), np.array([], dtype=float)

    vals, r_up, r_down = selected
    err_up = r_up - vals
    err_down = vals - r_down
    sigma_i = np.where(vals > nominal_r, err_down, err_up)
    valid = (sigma_i > 1e-6)
    pulls = np.divide(vals - nominal_r, sigma_i, out=np.full_like(vals, np.nan, dtype=float), where=valid)
    valid_all = np.isfinite(vals) & np.isfinite(pulls)
    return vals[valid_all], pulls[valid_all]


def read_toy_logspace_distributions(root_path, nominal_r=0.0):
    if nominal_r <= 0:
        return np.array([], dtype=float), np.array([], dtype=float)

    selected = read_toy_r_triplet(root_path)
    if selected is None:
        return np.array([], dtype=float), np.array([], dtype=float)

    vals, r_up, r_down = selected
    err_up = r_up - vals
    err_down = vals - r_down

    valid_pos = (vals > 1e-4) & (vals - err_down > 1e-4) & (err_up > 0)
    vals = vals[valid_pos]
    err_up = err_up[valid_pos]
    err_down = err_down[valid_pos]

    if vals.size == 0:
        return np.array([], dtype=float), np.array([], dtype=float)

    y = np.log(vals)
    y_inj = np.log(nominal_r)

    sigma_y_up = np.log(1.0 + err_up / vals)
    sigma_y_down = -np.log(np.maximum(1e-4, 1.0 - err_down / vals))

    sigma_y = np.where(y > y_inj, sigma_y_down, sigma_y_up)
    valid = (sigma_y > 1e-6)
    pulls = np.divide(y - y_inj, sigma_y, out=np.full_like(y, np.nan, dtype=float), where=valid)
    valid_all = np.isfinite(y) & np.isfinite(pulls)
    return y[valid_all], pulls[valid_all]


def pick_sparse_masses(masses, fraction=0.15):
    if not masses:
        return []
    masses = sorted(masses)
    n = len(masses)
    n_pick = max(1, int(round(n * fraction)))
    if n_pick >= n:
        return masses
    idxs = np.linspace(0, n - 1, n_pick).round().astype(int)
    idxs = sorted(set(int(i) for i in idxs))
    return [masses[i] for i in idxs]


def make_summary_grid_plot(output_dir, era, truth_results, regions, extra_tag, nominal_r, data_label=True, nominal_r_map=None):
    region_tag = "_".join(regions)
    fig, axes = plt.subplots(2, len(BKG_FUNCTION_LABELS), figsize=(20, 12), sharex=False)
    plotted_any = False

    def decorate_region_spans(ax):
        if len(regions) <= 1:
            return
        for i, region in enumerate(regions):
            if region in REGION_BOUNDS:
                low, high = REGION_BOUNDS[region]
                ax.axvline(low, color=f"C{i+3}", alpha=0.3, linestyle="--")
                ax.axvline(high, color=f"C{i+3}", alpha=0.3, linestyle="--")

    all_means = []

    for col_idx, truth_label in enumerate(BKG_FUNCTION_LABELS):
        ax_r = axes[0, col_idx]
        ax_bias = axes[1, col_idx]
        fit_results = truth_results[truth_label]

        decorate_region_spans(ax_r)
        decorate_region_spans(ax_bias)

        # Draw green acceptable bias band [-0.2, 0.2]
        ax_bias.axhspan(-0.2, 0.2, color="#c8e6c9", alpha=0.6, label="Acceptable bias (|bias| ≤ 0.2)" if col_idx == 0 else "")
        ax_bias.axhline(0, color="gray", linestyle="-", linewidth=0.8)

        if nominal_r_map:
            sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions)])
            if sel_inj_m:
                min_r_range = min(nominal_r_map[m] for m in sel_inj_m)
                max_r_range = max(nominal_r_map[m] for m in sel_inj_m)
                ax_r.plot(sel_inj_m, [nominal_r_map[m] for m in sel_inj_m], color="gray", linestyle="--", linewidth=1.2, label=f"Injected r: [{min_r_range:.2f}, {max_r_range:.2f}]" if col_idx == 0 else "")
        else:
            ax_r.axhline(float(nominal_r), color="gray", linestyle="--", linewidth=1.0, label=f"Injected r = {float(nominal_r):g}" if col_idx == 0 else "")

        fit_labels_to_plot = list(fit_results.keys())
        for fit_idx, fit_label in enumerate(fit_labels_to_plot):
            color = cms_palette[fit_idx % len(cms_palette)]
            mass_map = fit_results[fit_label]
            selected_masses = sorted([m for m in mass_map if mass_in_selected_regions(m, regions)])
            if not selected_masses:
                continue

            means = np.array([mass_map[m]["mean"] for m in selected_masses], dtype=float)
            stds = np.array([mass_map[m]["std"] for m in selected_masses], dtype=float)
            biases = np.array([mass_map[m]["bias"] for m in selected_masses], dtype=float)
            los = np.array([mass_map[m]["lo"] for m in selected_masses], dtype=float)
            his = np.array([mass_map[m]["hi"] for m in selected_masses], dtype=float)

            # Horizontal delta for visual separation
            if len(fit_labels_to_plot) > 2:
                deltas = [-0.008, 0.008, 0.0]
                markers = ["o", "s", "^"]
                delta = deltas[fit_idx % len(deltas)]
                marker = markers[fit_idx % len(markers)]
            else:
                delta = -0.005 if fit_idx == 0 else 0.005
                marker = "o" if fit_idx == 0 else "s"
            m_plot = np.array(selected_masses) + delta

            # Row 0: Fitted r vs Mass
            ax_r.errorbar(
                m_plot,
                means,
                yerr=stds,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            # Row 1: Bias metric vs Mass with bootstrap errors
            yerr_bias = [biases - los, his - biases]
            ax_bias.errorbar(
                m_plot,
                biases,
                yerr=yerr_bias,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            all_means.extend(list(means[np.isfinite(means)]))
            plotted_any = True

        ax_r.set_title(f"Truth Model: {truth_label}", fontsize=18)
        ax_r.grid(alpha=0.25)
        ax_bias.grid(alpha=0.25)
        ax_bias.set_xlabel(r"$m_X$ [GeV]", fontsize=16)

        if len(regions) == 1 and regions[0] in REGION_BOUNDS:
            low, high = REGION_BOUNDS[regions[0]]
            ax_r.set_xlim(low, high)
            ax_bias.set_xlim(low, high)

        ax_bias.set_ylim(-0.55, 0.55)

    if not plotted_any:
        plt.close(fig)
        return False

    axes[0, 0].set_ylabel(r"Fitted signal strength $\hat{r} \pm \mathrm{std}(r)$", fontsize=15)
    axes[1, 0].set_ylabel(r"Bias: $(\langle \hat{r} \rangle - r_{\mathrm{inj}}) / \mathrm{std}(r)$", fontsize=15)

    handles_r, labels_r = axes[0, 0].get_legend_handles_labels()
    handles_b, labels_b = axes[1, 0].get_legend_handles_labels()

    all_handles = handles_r + handles_b
    all_labels = labels_r + labels_b
    by_label = dict(zip(all_labels, all_handles))
    if by_label:
        fig.legend(by_label.values(), by_label.keys(), loc="upper center", ncol=4, frameon=True, bbox_to_anchor=(0.5, 0.98), fontsize=13)

    lumi = LUMI_BY_ERA.get(era, None)
    lumi_str = f"{lumi} fb$^{{-1}}$" if lumi else ""
    title_suffix = ""
    if nominal_r_map:
        sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions)])
        if sel_inj_m:
            min_r_range = min(nominal_r_map[m] for m in sel_inj_m)
            max_r_range = max(nominal_r_map[m] for m in sel_inj_m)
            title_suffix = f" (Injected r: [{min_r_range:.2f}, {max_r_range:.2f}])"
    else:
        title_suffix = f" (Injected r = {float(nominal_r):g})"
    fig.suptitle(f"Sliding Window Bias Study: {region_tag} ({era}, {lumi_str} 13.6 TeV){title_suffix}", y=1.01, fontsize=20)
    fig.tight_layout(rect=[0.02, 0.03, 1.0, 0.94])

    out_base = output_dir / f"bias_test_{region_tag}{extra_tag}"
    plt.savefig(f"{out_base}.png", bbox_inches="tight")
    plt.savefig(f"{out_base}.pdf", bbox_inches="tight")
    plt.close(fig)
    print(f"Saved summary bias plot: {out_base}.png/.pdf")
    return True


def make_logspace_summary_grid_plot(output_dir, era, truth_results, regions, extra_tag, nominal_r, data_label=True, nominal_r_map=None):
    region_tag = "_".join(regions)
    fig, axes = plt.subplots(2, len(BKG_FUNCTION_LABELS), figsize=(20, 12), sharex=False)
    plotted_any = False

    def decorate_region_spans(ax):
        if len(regions) <= 1:
            return
        for i, region in enumerate(regions):
            if region in REGION_BOUNDS:
                low, high = REGION_BOUNDS[region]
                ax.axvline(low, color=f"C{i+3}", alpha=0.3, linestyle="--")
                ax.axvline(high, color=f"C{i+3}", alpha=0.3, linestyle="--")

    for col_idx, truth_label in enumerate(BKG_FUNCTION_LABELS):
        ax_r = axes[0, col_idx]
        ax_bias = axes[1, col_idx]
        fit_results = truth_results[truth_label]

        decorate_region_spans(ax_r)
        decorate_region_spans(ax_bias)

        # Draw green acceptable bias band [-0.2, 0.2]
        ax_bias.axhspan(-0.2, 0.2, color="#c8e6c9", alpha=0.6, label="Acceptable bias (|bias| ≤ 0.2)" if col_idx == 0 else "")
        ax_bias.axhline(0, color="gray", linestyle="-", linewidth=0.8)

        if nominal_r_map:
            sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions) and nominal_r_map[m] > 0])
            if sel_inj_m:
                min_r_range = min(np.log(nominal_r_map[m]) for m in sel_inj_m)
                max_r_range = max(np.log(nominal_r_map[m]) for m in sel_inj_m)
                ax_r.plot(sel_inj_m, [np.log(nominal_r_map[m]) for m in sel_inj_m], color="gray", linestyle="--", linewidth=1.2, label=f"Injected $\ln(r)$: [{min_r_range:.2f}, {max_r_range:.2f}]" if col_idx == 0 else "")
        else:
            nom_r_val = float(nominal_r)
            if nom_r_val > 0:
                ax_r.axhline(np.log(nom_r_val), color="gray", linestyle="--", linewidth=1.0, label=f"Injected $\ln(r) = {np.log(nom_r_val):.2f}$" if col_idx == 0 else "")

        fit_labels_to_plot = list(fit_results.keys())
        for fit_idx, fit_label in enumerate(fit_labels_to_plot):
            color = cms_palette[fit_idx % len(cms_palette)]
            mass_map = fit_results[fit_label]
            selected_masses = sorted([m for m in mass_map if mass_in_selected_regions(m, regions)])
            if not selected_masses:
                continue

            means = np.array([mass_map[m]["mean"] for m in selected_masses], dtype=float)
            stds = np.array([mass_map[m]["std"] for m in selected_masses], dtype=float)
            biases = np.array([mass_map[m]["bias"] for m in selected_masses], dtype=float)
            los = np.array([mass_map[m]["lo"] for m in selected_masses], dtype=float)
            his = np.array([mass_map[m]["hi"] for m in selected_masses], dtype=float)

            # Horizontal delta for visual separation
            if len(fit_labels_to_plot) > 2:
                deltas = [-0.008, 0.008, 0.0]
                markers = ["o", "s", "^"]
                delta = deltas[fit_idx % len(deltas)]
                marker = markers[fit_idx % len(markers)]
            else:
                delta = -0.005 if fit_idx == 0 else 0.005
                marker = "o" if fit_idx == 0 else "s"
            m_plot = np.array(selected_masses) + delta

            # Row 0: Fitted ln(r) vs Mass
            ax_r.errorbar(
                m_plot,
                means,
                yerr=stds,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            # Row 1: Log-bias metric vs Mass with bootstrap errors
            yerr_bias = [biases - los, his - biases]
            ax_bias.errorbar(
                m_plot,
                biases,
                yerr=yerr_bias,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            plotted_any = True

        ax_r.set_title(f"Truth Model: {truth_label}", fontsize=18)
        ax_r.grid(alpha=0.25)
        ax_bias.grid(alpha=0.25)
        ax_bias.set_xlabel(r"$m_X$ [GeV]", fontsize=16)

        if len(regions) == 1 and regions[0] in REGION_BOUNDS:
            low, high = REGION_BOUNDS[regions[0]]
            ax_r.set_xlim(low, high)
            ax_bias.set_xlim(low, high)

        ax_bias.set_ylim(-0.55, 0.55)

    if not plotted_any:
        plt.close(fig)
        return False

    axes[0, 0].set_ylabel(r"Fitted signal strength $\langle \ln(\hat{r}) \rangle \pm \mathrm{std}(\ln r)$", fontsize=15)
    axes[1, 0].set_ylabel(r"Log-bias: $(\langle \ln\hat{r} \rangle - \ln r_{\mathrm{inj}}) / \mathrm{std}(\ln r)$", fontsize=15)

    handles_r, labels_r = axes[0, 0].get_legend_handles_labels()
    handles_b, labels_b = axes[1, 0].get_legend_handles_labels()

    all_handles = handles_r + handles_b
    all_labels = labels_r + labels_b
    by_label = dict(zip(all_labels, all_handles))
    if by_label:
        fig.legend(by_label.values(), by_label.keys(), loc="upper center", ncol=4, frameon=True, bbox_to_anchor=(0.5, 0.98), fontsize=13)

    lumi = LUMI_BY_ERA.get(era, None)
    lumi_str = f"{lumi} fb$^{{-1}}$" if lumi else ""
    title_suffix = ""
    if nominal_r_map:
        sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions) and nominal_r_map[m] > 0])
        if sel_inj_m:
            min_r_range = min(np.log(nominal_r_map[m]) for m in sel_inj_m)
            max_r_range = max(np.log(nominal_r_map[m]) for m in sel_inj_m)
            title_suffix = f" (Injected $\ln(r)$: [{min_r_range:.2f}, {max_r_range:.2f}])"
    else:
        nom_r_val = float(nominal_r)
        if nom_r_val > 0:
            title_suffix = f" (Injected $\ln(r) = {np.log(nom_r_val):.2f}$)"
    fig.suptitle(f"Sliding Window Log-Space Bias Study: {region_tag} ({era}, {lumi_str} 13.6 TeV){title_suffix}", y=1.01, fontsize=20)
    fig.tight_layout(rect=[0.02, 0.03, 1.0, 0.94])

    out_base = output_dir / f"bias_test_logspace_{region_tag}{extra_tag}"
    plt.savefig(f"{out_base}.png", bbox_inches="tight")
    plt.savefig(f"{out_base}.pdf", bbox_inches="tight")
    plt.close(fig)
    print(f"Saved log-space summary bias plot: {out_base}.png/.pdf")
    return True


def make_logpull_summary_grid_plot(output_dir, era, truth_results, regions, extra_tag, nominal_r, data_label=True, nominal_r_map=None):
    region_tag = "_".join(regions)
    fig, axes = plt.subplots(2, len(BKG_FUNCTION_LABELS), figsize=(20, 12), sharex=False)
    plotted_any = False

    def decorate_region_spans(ax):
        if len(regions) <= 1:
            return
        for i, region in enumerate(regions):
            if region in REGION_BOUNDS:
                low, high = REGION_BOUNDS[region]
                ax.axvline(low, color=f"C{i+3}", alpha=0.3, linestyle="--")
                ax.axvline(high, color=f"C{i+3}", alpha=0.3, linestyle="--")

    for col_idx, truth_label in enumerate(BKG_FUNCTION_LABELS):
        ax_r = axes[0, col_idx]
        ax_pull = axes[1, col_idx]
        fit_results = truth_results[truth_label]

        decorate_region_spans(ax_r)
        decorate_region_spans(ax_pull)

        # Draw green acceptable mean pull band [-0.2, 0.2]
        ax_pull.axhspan(-0.2, 0.2, color="#c8e6c9", alpha=0.6, label="Ideal pull mean (|pull| ≤ 0.2)" if col_idx == 0 else "")
        ax_pull.axhline(0, color="gray", linestyle="-", linewidth=0.8)
        ax_pull.axhline(1.0, color="gray", linestyle=":", linewidth=0.8)
        ax_pull.axhline(-1.0, color="gray", linestyle=":", linewidth=0.8)

        if nominal_r_map:
            sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions) and nominal_r_map[m] > 0])
            if sel_inj_m:
                min_r_range = min(np.log(nominal_r_map[m]) for m in sel_inj_m)
                max_r_range = max(np.log(nominal_r_map[m]) for m in sel_inj_m)
                ax_r.plot(sel_inj_m, [np.log(nominal_r_map[m]) for m in sel_inj_m], color="gray", linestyle="--", linewidth=1.2, label=f"Injected $\ln(r)$: [{min_r_range:.2f}, {max_r_range:.2f}]" if col_idx == 0 else "")
        else:
            nom_r_val = float(nominal_r)
            if nom_r_val > 0:
                ax_r.axhline(np.log(nom_r_val), color="gray", linestyle="--", linewidth=1.0, label=f"Injected $\ln(r) = {np.log(nom_r_val):.2f}$" if col_idx == 0 else "")

        fit_labels_to_plot = list(fit_results.keys())
        for fit_idx, fit_label in enumerate(fit_labels_to_plot):
            color = cms_palette[fit_idx % len(cms_palette)]
            mass_map = fit_results[fit_label]
            selected_masses = sorted([m for m in mass_map if mass_in_selected_regions(m, regions)])
            if not selected_masses:
                continue

            means = np.array([mass_map[m]["mean"] for m in selected_masses], dtype=float)
            stds = np.array([mass_map[m]["std"] for m in selected_masses], dtype=float)
            pull_means = np.array([mass_map[m]["mean_pull"] for m in selected_masses], dtype=float)
            pull_stds = np.array([mass_map[m]["std_pull"] for m in selected_masses], dtype=float)

            # Horizontal delta for visual separation
            if len(fit_labels_to_plot) > 2:
                deltas = [-0.008, 0.008, 0.0]
                markers = ["o", "s", "^"]
                delta = deltas[fit_idx % len(deltas)]
                marker = markers[fit_idx % len(markers)]
            else:
                delta = -0.005 if fit_idx == 0 else 0.005
                marker = "o" if fit_idx == 0 else "s"
            m_plot = np.array(selected_masses) + delta

            # Row 0: Fitted ln(r) vs Mass
            ax_r.errorbar(
                m_plot,
                means,
                yerr=stds,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            # Row 1: Mean Log-pull +- std(pull) vs Mass
            ax_pull.errorbar(
                m_plot,
                pull_means,
                yerr=pull_stds,
                fmt=marker,
                markersize=5,
                capsize=2,
                color=color,
                alpha=0.85,
                label=f"Fit {fit_label}",
            )

            plotted_any = True

        ax_r.set_title(f"Truth Model: {truth_label}", fontsize=18)
        ax_r.grid(alpha=0.25)
        ax_pull.grid(alpha=0.25)
        ax_pull.set_xlabel(r"$m_X$ [GeV]", fontsize=16)

        if len(regions) == 1 and regions[0] in REGION_BOUNDS:
            low, high = REGION_BOUNDS[regions[0]]
            ax_r.set_xlim(low, high)
            ax_pull.set_xlim(low, high)

        ax_pull.set_ylim(-2.5, 2.5)

    if not plotted_any:
        plt.close(fig)
        return False

    axes[0, 0].set_ylabel(r"Fitted signal strength $\langle \ln(\hat{r}) \rangle \pm \mathrm{std}(\ln r)$", fontsize=15)
    axes[1, 0].set_ylabel(r"Log-Pull: $\langle \mathrm{pull} \rangle \pm \mathrm{std}(\mathrm{pull})$", fontsize=15)

    handles_r, labels_r = axes[0, 0].get_legend_handles_labels()
    handles_p, labels_p = axes[1, 0].get_legend_handles_labels()

    all_handles = handles_r + handles_p
    all_labels = labels_r + labels_p
    by_label = dict(zip(all_labels, all_handles))
    if by_label:
        fig.legend(by_label.values(), by_label.keys(), loc="upper center", ncol=4, frameon=True, bbox_to_anchor=(0.5, 0.98), fontsize=13)

    lumi = LUMI_BY_ERA.get(era, None)
    lumi_str = f"{lumi} fb$^{{-1}}$" if lumi else ""
    title_suffix = ""
    if nominal_r_map:
        sel_inj_m = sorted([m for m in nominal_r_map if mass_in_selected_regions(m, regions) and nominal_r_map[m] > 0])
        if sel_inj_m:
            min_r_range = min(np.log(nominal_r_map[m]) for m in sel_inj_m)
            max_r_range = max(np.log(nominal_r_map[m]) for m in sel_inj_m)
            title_suffix = f" (Injected $\ln(r)$: [{min_r_range:.2f}, {max_r_range:.2f}])"
    else:
        nom_r_val = float(nominal_r)
        if nom_r_val > 0:
            title_suffix = f" (Injected $\ln(r) = {np.log(nom_r_val):.2f}$)"
    fig.suptitle(f"Sliding Window Log-Pull Moments Study: {region_tag} ({era}, {lumi_str} 13.6 TeV){title_suffix}", y=1.01, fontsize=20)
    fig.tight_layout(rect=[0.02, 0.03, 1.0, 0.94])

    out_base = output_dir / f"bias_test_logpull_{region_tag}{extra_tag}"
    plt.savefig(f"{out_base}.png", bbox_inches="tight")
    plt.savefig(f"{out_base}.pdf", bbox_inches="tight")
    plt.close(fig)
    print(f"Saved log-pull summary plot: {out_base}.png/.pdf")
    return True


def make_r_distribution_plots(output_dir, era, category, regions, truth_files, extra_tag, nominal_r, nominal_r_map=None):
    all_masses = set()
    for truth_label in BKG_FUNCTION_LABELS:
        for fit_label in BKG_FUNCTION_LABELS:
            all_masses.update(truth_files[truth_label][fit_label].keys())

    selected_masses = pick_sparse_masses([m for m in all_masses if mass_in_selected_regions(m, regions)], fraction=0.15)
    if not selected_masses:
        return

    out_dist_dir = output_dir / "distributions"
    out_dist_dir.mkdir(parents=True, exist_ok=True)
    region_tag = "_".join(regions)

    for mass in selected_masses:
        nominal_r_m = nominal_r_map[mass] if nominal_r_map and mass in nominal_r_map else float(nominal_r)
        fig, axes = plt.subplots(2, len(BKG_FUNCTION_LABELS), figsize=(16, 10))
        plotted_any = False

        for col_idx, truth_label in enumerate(BKG_FUNCTION_LABELS):
            ax_r = axes[0, col_idx]
            ax_pull = axes[1, col_idx]
            ax_r.set_title(f"Truth: {truth_label} (M = {mass:g} GeV)", fontsize=14)

            for fit_idx, fit_label in enumerate(BKG_FUNCTION_LABELS):
                color = cms_palette[fit_idx % len(cms_palette)]
                fpath = truth_files[truth_label][fit_label].get(mass)
                if not fpath:
                    continue

                r_vals, pull_vals = read_toy_distributions(fpath, nominal_r_m)
                if r_vals.size == 0:
                    continue

                r_mean = np.mean(r_vals)
                r_std = np.std(r_vals, ddof=1)
                r_bins = np.linspace(nominal_r_m - 4 * max(r_std, 1.0), nominal_r_m + 4 * max(r_std, 1.0), 25)
                pull_bins = np.linspace(-4, 4, 25)

                ax_r.hist(
                    r_vals,
                    bins=r_bins,
                    histtype="step",
                    linewidth=1.8,
                    color=color,
                    label=f"Fit {fit_label} (N={len(r_vals)}, $\mu={r_mean:.2f}, \sigma={r_std:.2f}$)",
                )
                ax_pull.hist(
                    pull_vals,
                    bins=pull_bins,
                    histtype="step",
                    linewidth=1.8,
                    color=color,
                    label=f"Fit {fit_label} (pull $\mu={np.mean(pull_vals):.2f}, \sigma={np.std(pull_vals):.2f}$)",
                )
                plotted_any = True

            ax_r.axvline(nominal_r_m, color="gray", linestyle="--", alpha=0.7)
            ax_pull.axvline(0, color="gray", linestyle="--", alpha=0.7)
            ax_r.set_xlabel(r"Fitted $\hat{r}$", fontsize=12)
            ax_pull.set_xlabel(r"Pull $(\hat{r} - r_{\mathrm{inj}})/\sigma_i$", fontsize=12)
            ax_r.legend(fontsize=10, loc="upper right")
            ax_pull.legend(fontsize=10, loc="upper right")

        if not plotted_any:
            plt.close(fig)
            continue

        fig.suptitle(f"Toy Distributions: M = {mass:g} GeV (Injected r = {nominal_r_m:.2f}, {region_tag}, {era}, {category})", fontsize=16)
        fig.tight_layout()
        out_name = out_dist_dir / f"dist_{region_tag}_M{mass:g}{extra_tag}"
        plt.savefig(f"{out_name}.png", bbox_inches="tight")
        plt.savefig(f"{out_name}.pdf", bbox_inches="tight")
        plt.close(fig)

    print(f"Saved distribution plots in {out_dist_dir}")


def make_logspace_r_distribution_plots(output_dir, era, category, regions, truth_files, extra_tag, nominal_r, nominal_r_map=None):
    all_masses = set()
    for truth_label in BKG_FUNCTION_LABELS:
        for fit_label in BKG_FUNCTION_LABELS:
            all_masses.update(truth_files[truth_label][fit_label].keys())

    selected_masses = pick_sparse_masses([m for m in all_masses if mass_in_selected_regions(m, regions)], fraction=0.15)
    if not selected_masses:
        return

    out_dist_dir = output_dir / "distributions_logspace"
    out_dist_dir.mkdir(parents=True, exist_ok=True)
    region_tag = "_".join(regions)

    for mass in selected_masses:
        nominal_r_m = nominal_r_map[mass] if nominal_r_map and mass in nominal_r_map else float(nominal_r)
        if nominal_r_m <= 0:
            continue

        fig, axes = plt.subplots(2, len(BKG_FUNCTION_LABELS), figsize=(16, 10))
        plotted_any = False

        for col_idx, truth_label in enumerate(BKG_FUNCTION_LABELS):
            ax_r = axes[0, col_idx]
            ax_pull = axes[1, col_idx]
            ax_r.set_title(f"Truth: {truth_label} (M = {mass:g} GeV)", fontsize=14)

            for fit_idx, fit_label in enumerate(BKG_FUNCTION_LABELS):
                color = cms_palette[fit_idx % len(cms_palette)]
                fpath = truth_files[truth_label][fit_label].get(mass)
                if not fpath:
                    continue

                log_r_vals, log_pull_vals = read_toy_logspace_distributions(fpath, nominal_r_m)
                if log_r_vals.size == 0:
                    continue

                log_r_mean = np.mean(log_r_vals)
                log_r_std = np.std(log_r_vals, ddof=1)
                log_r_bins = np.linspace(np.log(nominal_r_m) - 3.5 * max(log_r_std, 0.4), np.log(nominal_r_m) + 3.5 * max(log_r_std, 0.4), 25)
                pull_bins = np.linspace(-4, 4, 25)

                ax_r.hist(
                    log_r_vals,
                    bins=log_r_bins,
                    histtype="step",
                    linewidth=1.8,
                    color=color,
                    label=f"Fit {fit_label} (N={len(log_r_vals)}, $\mu={log_r_mean:.2f}, \sigma={log_r_std:.2f}$)",
                )
                ax_pull.hist(
                    log_pull_vals,
                    bins=pull_bins,
                    histtype="step",
                    linewidth=1.8,
                    color=color,
                    label=f"Fit {fit_label} (log-pull $\mu={np.mean(log_pull_vals):.2f}, \sigma={np.std(log_pull_vals):.2f}$)",
                )
                plotted_any = True

            ax_r.axvline(np.log(nominal_r_m), color="gray", linestyle="--", alpha=0.7)
            ax_pull.axvline(0, color="gray", linestyle="--", alpha=0.7)
            ax_r.set_xlabel(r"Fitted $\ln(\hat{r})$", fontsize=12)
            ax_pull.set_xlabel(r"Log-Pull $(\ln\hat{r} - \ln r_{\mathrm{inj}})/\sigma_{\ln r, i}$", fontsize=12)
            ax_r.legend(fontsize=10, loc="upper right")
            ax_pull.legend(fontsize=10, loc="upper right")

        if not plotted_any:
            plt.close(fig)
            continue

        fig.suptitle(f"Toy Log-Space Distributions: M = {mass:g} GeV (Injected $\ln(r)$ = {np.log(nominal_r_m):.2f}, {region_tag}, {era}, {category})", fontsize=16)
        fig.tight_layout()
        out_name = out_dist_dir / f"dist_{region_tag}_M{mass:g}{extra_tag}"
        plt.savefig(f"{out_name}.png", bbox_inches="tight")
        plt.savefig(f"{out_name}.pdf", bbox_inches="tight")
        plt.close(fig)

    print(f"Saved log-space distribution plots in {out_dist_dir}")


def extract_expected_50_limit(mass, era, cat_name="inclusive", search_dirs=None, fit_tag=None):
    """Extract expected 50% mu limit from ROOT files using uproot."""
    if not search_dirs:
        search_dirs = []
    target_path = None
    fit_tag_label = f"_{fit_tag}" if fit_tag else ""
    for sdir in search_dirs:
        s_path = Path(sdir)
        if not s_path.exists():
            continue
        cands = [
            s_path / f"higgsCombine_{cat_name}_{era}{fit_tag_label}.HybridNew.mH120.root",
            s_path / f"higgsCombine_{cat_name}_{era}{fit_tag_label}.AsymptoticLimits.mH120.root",
            s_path / f"higgsCombine_{cat_name}_{era}.HybridNew.mH120.root",
            s_path / f"higgsCombine_{cat_name}_{era}.AsymptoticLimits.mH120.root",
        ]
        for c in cands:
            if c.is_file() and c.stat().st_size > 500:
                target_path = c
                break
        if target_path:
            break
        pattern_hyb = list(s_path.glob(f"higgsCombine_{cat_name}_{era}*.HybridNew.mH120.root"))
        pattern_asym = list(s_path.glob(f"higgsCombine_{cat_name}_{era}*.AsymptoticLimits.mH120.root"))
        v_hyb = [f for f in pattern_hyb if "_point_" not in f.name and "_chunk_" not in f.name and ".quant" not in f.name and f.stat().st_size > 500]
        v_asym = [f for f in pattern_asym if "_point_" not in f.name and "_chunk_" not in f.name and ".quant" not in f.name and f.stat().st_size > 500]
        if v_hyb:
            target_path = v_hyb[0]
            break
        elif v_asym:
            target_path = v_asym[0]
            break

    if not target_path:
        searched_paths = "\n    ".join(str(d) for d in search_dirs)
        raise RuntimeError(
            f"ERROR: Expected 50% mu limit for mass M{mass:g} in era '{era}' ({cat_name}) was not found!\n"
            f"  Searched locations:\n    {searched_paths}\n"
            f"NO FALLBACK BEHAVIOR: You gotta run limits first (e.g. using run_limits_parallel.py with --eras {era})!"
        )

    with uproot.open(target_path) as f:
        if "limit" not in f:
            raise RuntimeError(f"ERROR: Tree 'limit' not found in ROOT file: {target_path}")
        arr = f["limit"].arrays(library="np")
        q = np.array(arr["quantileExpected"], dtype=float)
        lim = np.array(arr["limit"], dtype=float)
        mask = np.abs(q - 0.5) < 0.01
        vals = lim[mask]
        if vals.size == 0:
            raise RuntimeError(f"ERROR: Expected 50% quantile not found in {target_path}")
        return float(vals[0]), str(target_path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output_folder", type=str, required=True, help="Output folder for plots")
    parser.add_argument("-i", "--input", type=str, required=True, help="Input folder with M*/ outputs")
    parser.add_argument("-c", "--category", type=str, required=True, help="Category name (e.g. inclusive)")
    parser.add_argument("-t", "--tag", type=str, default="", help="Optional extra tag in output filename")
    parser.add_argument("--nominal_r", type=str, default="0.0", help="Nominal injected r value, or 'limits' for expected 50%% limit per mass")
    parser.add_argument(
        "-r",
        "--regions",
        nargs="+",
        default=["region0", "region1", "region2"],
        choices=["region0", "region1", "region2"],
        help="Regions to include",
    )
    parser.add_argument("--era", type=str, default="2022", help="Era (e.g. 2022)")
    parser.add_argument("--include_envelope", action="store_true", help="Include Envelope as a 3rd curve in the bias summary plot")
    args = parser.parse_args()

    input_dir = Path(args.input)
    output_dir = Path(args.output_folder)
    output_dir.mkdir(parents=True, exist_ok=True)

    is_limits_mode = (args.nominal_r.strip().lower() == "limits")
    nominal_r_map = {}
    if is_limits_mode:
        inj_json_path = input_dir / "injected_signals.json"
        if not inj_json_path.exists():
            inj_json_path = output_dir / "injected_signals.json"
        if inj_json_path.exists():
            with open(inj_json_path, "r") as f_inj:
                inj_data = json.load(f_inj)
            nominal_r_map = {float(k): float(v) for k, v in inj_data.get("signals", {}).items()}

    active_fit_labels = list(BKG_FUNCTION_LABELS)
    if args.include_envelope:
        active_fit_labels.append("Envelope")

    truth_results = {truth: {fit: {} for fit in active_fit_labels} for truth in BKG_FUNCTION_LABELS}
    truth_results_log = {truth: {fit: {} for fit in active_fit_labels} for truth in BKG_FUNCTION_LABELS}
    truth_files = {truth: {fit: {} for fit in active_fit_labels} for truth in BKG_FUNCTION_LABELS}

    mass_dirs = [d for d in input_dir.iterdir() if d.is_dir() and d.name.startswith("M")]
    mass_dirs = sorted(mass_dirs, key=lambda d: float(d.name[1:]))

    for mass_dir in mass_dirs:
        try:
            mass = float(mass_dir.name[1:])
        except ValueError:
            continue

        if not mass_in_selected_regions(mass, args.regions):
            continue

        if is_limits_mode and mass not in nominal_r_map:
            # Fallback search in mass_dir and mu0 directories
            search_dirs = [
                mass_dir,
                input_dir.parent.parent / "mu0" / f"{args.category}_{args.era}" / f"M{mass:g}",
                input_dir.parent.parent / "mu0" / f"{args.category}_{args.era}" / f"M{mass:.2f}",
            ]
            lim_val, _ = extract_expected_50_limit(
                mass=mass,
                era=args.era,
                cat_name=args.category,
                search_dirs=search_dirs,
                fit_tag=args.tag,
            )
            nominal_r_map[mass] = lim_val

        nominal_r_m = nominal_r_map[mass] if is_limits_mode else float(args.nominal_r)

        for truth_label in BKG_FUNCTION_LABELS:
            for fit_label in BKG_FUNCTION_LABELS:
                # Look for fitDiagnostics root file first, then higgsCombine
                pattern_fitdiag = f"fitDiagnostics.bias_truth{truth_label}_fit{fit_label}_{args.category}_{args.era}*.root"
                matches = sorted(mass_dir.glob(pattern_fitdiag), key=lambda p: p.stat().st_mtime, reverse=True)
                if not matches:
                    pattern_combine = f"higgsCombine.bias_truth{truth_label}_fit{fit_label}_{args.category}_{args.era}*.FitDiagnostics.*.root"
                    matches = sorted(mass_dir.glob(pattern_combine), key=lambda p: p.stat().st_mtime, reverse=True)

                if not matches:
                    continue

                fpath = matches[0]
                stats = read_limit_stats(fpath, nominal_r_m)
                if stats is None:
                    continue

                truth_results[truth_label][fit_label][mass] = stats
                truth_files[truth_label][fit_label][mass] = fpath

                # Log injected signal and fit statistics for this mass point
                print(f"  M{mass:<5g} | Era: {args.era} | Truth: {truth_label:<9} | Fit: {fit_label:<9} | Injected r = {nominal_r_m:.4f} | Fitted r = {stats['mean']:.4f} +- {stats['std']:.4f} | Bias = {stats['bias']:+.3f} | Pull mean = {stats['mean_pull']:+.3f}, Pull std = {stats['std_pull']:.3f}")

                if nominal_r_m > 0:
                    stats_log = read_logspace_limit_stats(fpath, nominal_r_m)
                    if stats_log is not None:
                        truth_results_log[truth_label][fit_label][mass] = stats_log
                        print(f"  [Log-space] M{mass:<5g} | Era: {args.era} | Truth: {truth_label:<9} | Fit: {fit_label:<9} | Injected ln(r) = {np.log(nominal_r_m):.3f} | Fitted ln(r) = {stats_log['mean']:.3f} +- {stats_log['std']:.3f} | Log-bias = {stats_log['bias']:+.3f} | Log-pull mean = {stats_log['mean_pull']:+.3f}, Log-pull std = {stats_log['std_pull']:.3f}")

            # If envelope curve requested, check for explicit fitDiagnostics or compute winner from branches
            if args.include_envelope:
                env_stats = None
                pattern_env = f"fitDiagnostics.bias_truth{truth_label}_fitEnvelope_{args.category}_{args.era}*.root"
                env_matches = sorted(mass_dir.glob(pattern_env), key=lambda p: p.stat().st_mtime, reverse=True)
                if env_matches:
                    env_stats = read_limit_stats(env_matches[0], nominal_r_m)
                    truth_files[truth_label]["Envelope"][mass] = env_matches[0]
                elif "Chebyshev" in truth_files[truth_label] and "Logpoly" in truth_files[truth_label]:
                    cheb_f = truth_files[truth_label]["Chebyshev"].get(mass)
                    log_f = truth_files[truth_label]["Logpoly"].get(mass)
                    if cheb_f and log_f:
                        env_stats = compute_envelope_stats_from_branches(cheb_f, log_f, nominal_r_m)

                if env_stats is not None:
                    truth_results[truth_label]["Envelope"][mass] = env_stats
                    print(f"  M{mass:<5g} | Era: {args.era} | Truth: {truth_label:<9} | Fit: {'Envelope':<9} | Injected r = {nominal_r_m:.4f} | Fitted r = {env_stats['mean']:.4f} +- {env_stats['std']:.4f} | Bias = {env_stats['bias']:+.3f} | Pull mean = {env_stats['mean_pull']:+.3f}, Pull std = {env_stats['std_pull']:.3f}")

                if nominal_r_m > 0:
                    env_stats_log = None
                    if env_matches:
                        env_stats_log = read_logspace_limit_stats(env_matches[0], nominal_r_m)
                    elif "Chebyshev" in truth_files[truth_label] and "Logpoly" in truth_files[truth_label]:
                        cheb_f = truth_files[truth_label]["Chebyshev"].get(mass)
                        log_f = truth_files[truth_label]["Logpoly"].get(mass)
                        if cheb_f and log_f:
                            env_stats_log = compute_logspace_envelope_stats_from_branches(cheb_f, log_f, nominal_r_m)

                    if env_stats_log is not None:
                        truth_results_log[truth_label]["Envelope"][mass] = env_stats_log
                        print(f"  [Log-space] M{mass:<5g} | Era: {args.era} | Truth: {truth_label:<9} | Fit: {'Envelope':<9} | Injected ln(r) = {np.log(nominal_r_m):.3f} | Fitted ln(r) = {env_stats_log['mean']:.3f} +- {env_stats_log['std']:.3f} | Log-bias = {env_stats_log['bias']:+.3f} | Log-pull mean = {env_stats_log['mean_pull']:+.3f}, Log-pull std = {env_stats_log['std_pull']:.3f}")

    if is_limits_mode and nominal_r_map:
        plotted_masses = [m for m in nominal_r_map if mass_in_selected_regions(m, args.regions)]
        if plotted_masses:
            min_r_overall = min(nominal_r_map[m] for m in plotted_masses)
            max_r_overall = max(nominal_r_map[m] for m in plotted_masses)
            print(f"\n>> Overall injected r range across tested regions ({', '.join(args.regions)}): [{min_r_overall:.4f}, {max_r_overall:.4f}] (mean: {np.mean([nominal_r_map[m] for m in plotted_masses]):.4f})\n")

    extra_tag = f"_{args.tag}" if args.tag else ""

    make_summary_grid_plot(
        output_dir=output_dir,
        era=args.era,
        truth_results=truth_results,
        regions=args.regions,
        extra_tag=extra_tag,
        nominal_r=args.nominal_r,
        nominal_r_map=nominal_r_map if is_limits_mode else None,
    )

    make_r_distribution_plots(
        output_dir=output_dir,
        era=args.era,
        category=args.category,
        regions=args.regions,
        truth_files=truth_files,
        extra_tag=extra_tag,
        nominal_r=args.nominal_r,
        nominal_r_map=nominal_r_map if is_limits_mode else None,
    )

    has_logspace = any(
        bool(truth_results_log[t][f])
        for t in BKG_FUNCTION_LABELS
        for f in active_fit_labels
    )
    if has_logspace:
        make_logspace_summary_grid_plot(
            output_dir=output_dir,
            era=args.era,
            truth_results=truth_results_log,
            regions=args.regions,
            extra_tag=extra_tag,
            nominal_r=args.nominal_r,
            nominal_r_map=nominal_r_map if is_limits_mode else None,
        )

        make_logpull_summary_grid_plot(
            output_dir=output_dir,
            era=args.era,
            truth_results=truth_results_log,
            regions=args.regions,
            extra_tag=extra_tag,
            nominal_r=args.nominal_r,
            nominal_r_map=nominal_r_map if is_limits_mode else None,
        )

        make_logspace_r_distribution_plots(
            output_dir=output_dir,
            era=args.era,
            category=args.category,
            regions=args.regions,
            truth_files=truth_files,
            extra_tag=extra_tag,
            nominal_r=args.nominal_r,
            nominal_r_map=nominal_r_map if is_limits_mode else None,
        )
    else:
        print("\n>> Skipping log-space plots: injected r is 0 or negative (log-space is defined only for r_inj > 0).")


if __name__ == "__main__":
    main()
