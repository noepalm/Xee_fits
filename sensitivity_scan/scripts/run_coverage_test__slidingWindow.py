#!/usr/bin/env python3
"""
Coverage Test for Sliding-Window Analysis.
Evaluates whether the nominal 95% CLs procedure correctly retains the true injected signal
at 95% confidence level across toys generated under different truth background models.

Method:
1. For each mass point, inject signal r = expected 50% (median) limit (or custom r).
2. Generate toys using GenerateOnly frequentist toy generation from the B-only post-fit snapshots.
3. For each toy, evaluate CLs at the injected r using:
   combine -M AsymptoticLimits <workspace> -m <mass> -t 1 --toysFile <toy> --toysFrequentist \
           --bypassFrequentistFit --singlePoint <r_inj> --rMax 150 \
           --cminDefaultMinimizerStrategy 0 --X-rtd MINIMIZER_freezeDisassociatedParams
4. A toy excludes the true injection if CLs < 0.05.
5. Coverage = 1 - (N_excluded / N_valid).
   Pointwise 95% Clopper-Pearson exact binomial confidence intervals quantify finite-toy uncertainty.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import datetime
import glob
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Optional

import numpy as np
from scipy.stats import beta

# Add parent directories to sys.path to enable flexible invocation
SCRIPT_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPT_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

# Import shared utilities from run_bias_test__slidingWindow
try:
    from scripts.run_bias_test__slidingWindow import (
        BKG_FUNCTION_NAMES,
        BKG_FUNCTION_LABELS,
        extract_expected_50_limit,
        get_all_category_ids,
        get_category_name,
        get_mass_range,
        get_run_mode_label,
        run_logged_command,
        write_log_with_tail,
        LoggedProcessError,
        extract_single_toy,
        parse_mass_selector,
        mass_is_selected,
    )
except ImportError:
    from run_bias_test__slidingWindow import (
        BKG_FUNCTION_NAMES,
        BKG_FUNCTION_LABELS,
        extract_expected_50_limit,
        get_all_category_ids,
        get_category_name,
        get_mass_range,
        get_run_mode_label,
        run_logged_command,
        write_log_with_tail,
        LoggedProcessError,
        extract_single_toy,
        parse_mass_selector,
        mass_is_selected,
    )


def clopper_pearson_interval(k, n, cl=0.95):
    """Compute exact two-sided Clopper-Pearson binomial confidence interval for k successes out of n."""
    if n == 0:
        return 0.0, 1.0
    alpha = 1.0 - cl
    lo = beta.ppf(alpha / 2.0, k, n - k + 1) if k > 0 else 0.0
    hi = beta.ppf(1.0 - alpha / 2.0, k + 1, n - k) if k < n else 1.0
    return float(lo), float(hi)


def run_mass_truth_coverage(task):
    """
    Run AsymptoticLimits --singlePoint with -t <ntoys> on the multi-toy GenerateOnly file.
    Evaluates all toys for a single (mass, truth_label) in ONE Combine execution, exactly
    like run_bias_test__slidingWindow.py does for FitDiagnostics.
    """
    workdir = Path(task["workdir"]).resolve()
    workspace = Path(task["workspace"]).resolve()
    mass = task["mass"]
    region = task["region"]
    era = task["era"]
    cat_name = task["cat_name"]
    seed = task["seed"]
    ntoys = task["ntoys"]
    truth_label = task["truth_label"]
    toy_file = Path(task["toy_file"]).resolve()
    r_inj = task["r_inj"]
    r_max = task.get("r_max", 150.0)
    caching = task.get("caching", True)
    timeout = task.get("timeout", 1800)
    plot_only = task.get("plot_only", False)

    log_file = workdir / f"coverage_fit_{cat_name}_{era}_truth{truth_label}.log"

    def find_output_root() -> Optional[Path]:
        # 1. Exact string match with mH{mass}
        p1 = workdir / f"higgsCombine.coverage_{cat_name}_{era}_truth{truth_label}.AsymptoticLimits.mH{mass}.{seed}.root"
        if p1.exists() and p1.stat().st_size > 500:
            return p1
        # 2. Float representation (e.g. 2.0 -> mH2)
        try:
            m_f = float(mass)
            p2 = workdir / f"higgsCombine.coverage_{cat_name}_{era}_truth{truth_label}.AsymptoticLimits.mH{m_f:g}.{seed}.root"
            if p2.exists() and p2.stat().st_size > 500:
                return p2
        except ValueError:
            pass
        # 3. Glob match for this truth generator in workdir
        cands = list(workdir.glob(f"higgsCombine.coverage_{cat_name}_{era}_truth{truth_label}.AsymptoticLimits.*.root"))
        valid_cands = [c for c in cands if c.stat().st_size > 500 and not c.name.endswith(".tmp")]
        if valid_cands:
            return valid_cands[0]
        return None

    def read_results_from_root(fpath):
        import ROOT
        ROOT.gROOT.SetBatch(True)
        f_root = ROOT.TFile.Open(str(fpath), "READ")
        if not f_root or f_root.IsZombie():
            return None
        t = f_root.Get("limit")
        if not t:
            f_root.Close()
            return None
        cls_vals = []
        for row in t:
            if row.quantileExpected < 0:
                val = float(row.limit)
                if math.isfinite(val) and val >= 0.0:
                    cls_vals.append(val)
        f_root.Close()
        return cls_vals

    if caching:
        cached_root = find_output_root()
        if cached_root:
            cls_vals = read_results_from_root(cached_root)
            if cls_vals and len(cls_vals) > 0:
                n_valid = len(cls_vals)
                n_excl = sum(1 for v in cls_vals if v < 0.05)
                n_covered = n_valid - n_excl
                cov_rate = n_covered / float(n_valid)
                lo_cp, hi_cp = clopper_pearson_interval(n_covered, n_valid, cl=0.95)
                return (True, {
                    "mass": mass,
                    "region": region,
                    "era": era,
                    "generator": truth_label,
                    "injection": r_inj,
                    "valid": n_valid,
                    "excluded": n_excl,
                    "covered": n_covered,
                    "coverage": cov_rate,
                    "lo_95": lo_cp,
                    "hi_95": hi_cp,
                })

    if plot_only:
        return (False, f"Missing output root file in plot_only mode in {workdir}")

    cmd = [
        "combine", "-M", "AsymptoticLimits",
        str(workspace),
        "-m", str(mass),
        "-s", str(seed),
        "-t", str(ntoys),
        "--toysFile", str(toy_file),
        "--toysFrequentist",
        "--bypassFrequentistFit",
        "--singlePoint", str(r_inj),
        "--rMax", str(r_max),
        "--cminDefaultMinimizerStrategy", "0",
        "--X-rtd", "MINIMIZER_freezeDisassociatedParams",
        "-n", f".coverage_{cat_name}_{era}_truth{truth_label}",
        "-v", "0",
    ]
    if task.get("freeze_parameters"):
        cmd.extend(["--freezeParameters", str(task["freeze_parameters"])])
    if task.get("set_parameters"):
        cmd.extend(["--setParameters", str(task["set_parameters"])])

    try:
        section, _ = run_logged_command(cmd, cwd=str(workdir), timeout=timeout)
        write_log_with_tail(log_file, section)

        out_root = find_output_root()
        if not out_root or not out_root.exists():
            return (False, f"Missing Combine output root file for M{mass} ({truth_label}) in {workdir}")

        cls_vals = read_results_from_root(out_root)
        if not cls_vals or len(cls_vals) == 0:
            return (False, f"No valid CLs entries found in output root file for M{mass} ({truth_label})")

        n_valid = len(cls_vals)
        n_excl = sum(1 for v in cls_vals if v < 0.05)
        n_covered = n_valid - n_excl
        cov_rate = n_covered / float(n_valid)
        lo_cp, hi_cp = clopper_pearson_interval(n_covered, n_valid, cl=0.95)

        return (True, {
            "mass": mass,
            "region": region,
            "era": era,
            "generator": truth_label,
            "injection": r_inj,
            "valid": n_valid,
            "excluded": n_excl,
            "covered": n_covered,
            "coverage": cov_rate,
            "lo_95": lo_cp,
            "hi_95": hi_cp,
        })
    except LoggedProcessError as e:
        write_log_with_tail(log_file, e.section)
        return (False, f"Combine failed for M{mass} ({truth_label}); see {log_file}")
    except Exception as e:
        return (False, f"Error processing M{mass} ({truth_label}): {e}")


def run_coverage_study(args):
    """Main orchestrator for sliding-window coverage study."""
    folder_tag = args.folder_tag
    tag = args.tag
    cat = args.cat
    eras = args.eras
    regions = args.regions
    ntoys = args.ntoys
    jobs = args.jobs
    caching = not args.no_caching
    fit_tag = args.fit_tag

    fit_tag_label = f"_{fit_tag}" if fit_tag else ""
    cat_ids = get_all_category_ids(cat)
    mass_selector = parse_mass_selector(args.mass_selector) if getattr(args, "mass_selector", None) else None

    print("=" * 80)
    print(">> SLIDING-WINDOW COVERAGE STUDY")
    print(f">> Folder tag: {folder_tag} | Tag: {tag} | Category: {cat}")
    print(f">> Eras: {eras} | Regions: {regions} | Toys per generator: {ntoys}")
    print(f">> Fit tag: {fit_tag if fit_tag else 'nominal'}")
    if mass_selector:
        print(f">> Mass selector: {args.mass_selector}")
    print("=" * 80)

    # Output master directory
    out_base = Path(f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{folder_tag}/fitDiagnostics_grid_data_{tag}")
    cov_out = out_base / f"coverage_test{fit_tag_label}" / f"{cat}_{eras[0] if len(eras)==1 else 'allYears'}"
    cov_out.mkdir(parents=True, exist_ok=True)

    summary_results = []
    all_tasks = []

    for region in regions:
        m_range = get_mass_range(region)
        m_min, m_max = m_range["min_limit"], m_range["max_limit"]

        for cat_id in cat_ids:
            cat_name = get_category_name(cat_id)
            cards_dir = Path(f"cards/{folder_tag}/cards_{region}_data_{tag}/ee")
            if not cards_dir.exists():
                print(f">> Skipping non-existent directory: {cards_dir}")
                continue

            # Identify mass directories
            mass_dirs = sorted([d for d in cards_dir.iterdir() if d.is_dir() and d.name != "common"])
            evaluated_masses = []

            for md in mass_dirs:
                try:
                    mval = float(md.name)
                except ValueError:
                    continue
                if m_min - 1e-4 <= mval <= m_max + 1e-4:
                    if mass_is_selected(mval, mass_selector):
                        evaluated_masses.append((mval, md.resolve()))

            print(f">> Region '{region}': found {len(evaluated_masses)} mass points in [{m_min}, {m_max}] GeV")

            for mass, mass_dir in evaluated_masses:
                era_str = eras[0] if len(eras) == 1 else "allYears"
                ws_file = (mass_dir / f"Xee_ee_{cat_id}_{era_str}.root").resolve()
                if not ws_file.exists():
                    print(f"  [M{mass}] Missing workspace: {ws_file}")
                    continue

                # Determine injected signal strength (expected 50% limit)
                r_inj = None
                if args.expectSignal.lower() == "limits":
                    try:
                        r_inj, _ = extract_expected_50_limit(
                            mass=mass,
                            era=era_str,
                            cat_name=cat_name,
                            workdir=str(mass_dir),
                            outfolder=str(cov_out),
                            fit_tag=fit_tag,
                        )
                    except Exception as e:
                        print(f"  [M{mass}] Could not extract median expected limit: {e}")
                        continue
                else:
                    r_inj = float(args.expectSignal)

                print(f"  >> Mass {mass:.2f} GeV: Injected r = {r_inj:.4f}")

                # Determine run_mode_label matching run_bias_test__slidingWindow.py toy naming
                if args.expectSignal.lower() == "limits":
                    base_run_mode_label = "signal_injected_limits"
                else:
                    base_run_mode_label = get_run_mode_label(float(args.expectSignal))
                run_mode_label = f"{base_run_mode_label}__{fit_tag}" if fit_tag else base_run_mode_label

                # Ensure toys exist for each truth generator
                for truth_idx, truth_name in BKG_FUNCTION_NAMES.items():
                    truth_label = BKG_FUNCTION_LABELS[truth_name]
                    toy_pattern = str(mass_dir / f"higgsCombine.toys_true{truth_label}_{cat_name}_{era_str}_{run_mode_label}.GenerateOnly.mH120.*.root")
                    toy_files = sorted(glob.glob(toy_pattern), key=os.path.getmtime, reverse=True)

                    if not toy_files and fit_tag:
                        toy_pattern_base = str(mass_dir / f"higgsCombine.toys_true{truth_label}_{cat_name}_{era_str}_{base_run_mode_label}.GenerateOnly.mH120.*.root")
                        toy_files = sorted(glob.glob(toy_pattern_base), key=os.path.getmtime, reverse=True)

                    if not toy_files:
                        print(f"  [M{mass}] WARNING: No toys found for {truth_label} ({run_mode_label}) in {mass_dir}. Run toy generation first!")
                        continue

                    t_file = str(Path(toy_files[0]).resolve())

                    task = {
                        "workdir": str(mass_dir),
                        "workspace": str(ws_file),
                        "mass": mass,
                        "region": region,
                        "era": era_str,
                        "cat_name": cat_name,
                        "seed": 123456,
                        "ntoys": ntoys,
                        "truth_label": truth_label,
                        "toy_file": t_file,
                        "r_inj": r_inj,
                        "r_max": args.rMax,
                        "caching": caching,
                        "timeout": args.timeout,
                        "plot_only": getattr(args, "plot_only", False),
                        "freeze_parameters": args.freezeParameters,
                        "set_parameters": args.setParameters,
                    }
                    all_tasks.append(task)

    if not all_tasks:
        print(">> No coverage tasks to execute!")
        return

    print("\n" + "=" * 80)
    print(f">> Executing {len(all_tasks)} mass-point fit jobs in parallel on {jobs} workers...")
    print(f">> Each job fits all {ntoys} toys sequentially in memory via Combine -t {ntoys}")
    print("=" * 80 + "\n")

    t_start = time.time()
    n_success = 0
    n_fail = 0

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(run_mass_truth_coverage, t): t for t in all_tasks}
        total_tasks = len(all_tasks)
        for idx, fut in enumerate(as_completed(futures), 1):
            ok, res = fut.result()
            if ok:
                n_success += 1
                summary_results.append(res)
                print(f"  [{idx}/{total_tasks}] M{res['mass']:.2f} ({res['region']} | {res['generator']}): Coverage = {res['coverage']:.3f} ({res['covered']}/{res['valid']}) [95% CP: {res['lo_95']:.3f}, {res['hi_95']:.3f}]")
            else:
                n_fail += 1
                print(f"  [{idx}/{total_tasks}] FAILED: {res}")

    print(f"\n>> All jobs completed in {time.time() - t_start:.1f}s ({n_success} succeeded, {n_fail} failed).\n")

    # Sort summary results by (region, era, mass, generator)
    summary_results.sort(key=lambda r: (r["region"], r["era"], r["mass"], r["generator"]))

    # Save summary CSV and generate diagnostic plot
    if summary_results:
        max_valid = max(r["valid"] for r in summary_results)
        incomplete = [r for r in summary_results if r["valid"] < max_valid]
        if max_valid < ntoys:
            print(f">> Note: max valid toys per point is {max_valid} (requested --ntoys={ntoys}).")
        if incomplete:
            print(f">> WARNING: {len(incomplete)} mass point(s) have <100% valid toys (relative to max {max_valid}):")
            for r in incomplete:
                pct = 100.0 * r["valid"] / float(max_valid) if max_valid > 0 else 0.0
                print(f"   - M{r['mass']:.2f} ({r['region']} | {r['generator']}): {r['valid']}/{max_valid} valid ({pct:.1f}%)")
        else:
            print(f">> All {len(summary_results)} points have 100% valid toys ({max_valid}/{max_valid}).")

        csv_path = cov_out / "coverage_summary.csv"
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(summary_results[0].keys()))
            w.writeheader()
            w.writerows(summary_results)
        print(f"\n>> Wrote coverage summary table to: {csv_path}")

        plot_coverage(summary_results, cov_out, args)

    print("\n>> Coverage study completed successfully.")


def plot_coverage(summary_results, out_dir, args):
    """Plot coverage fraction vs mass with Clopper-Pearson 95% error bars."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import mplhep as hep
    hep.style.use("CMS")

    fig, ax = plt.subplots(1, 1, figsize=(11, 6.0))

    ax.axhline(0.95, ls="--", color="black", lw=1.5, label="Nominal 95% CL")

    # Visual styling per generator
    styles = {
        "Chebyshev": {"color": "#5790fc", "offset": -0.015, "marker": "o"},
        "Logpoly": {"color": "#e42536", "offset": 0.015, "marker": "s"},
    }

    for gen, style in styles.items():
        gen_data = [r for r in summary_results if r["generator"] == gen]
        if not gen_data:
            continue
        gen_data.sort(key=lambda item: item["mass"])

        x = np.array([r["mass"] for r in gen_data]) + style["offset"]
        cov = np.array([r["coverage"] for r in gen_data])
        yerr_lo = cov - np.array([r["lo_95"] for r in gen_data])
        yerr_hi = np.array([r["hi_95"] for r in gen_data]) - cov

        ax.errorbar(
            x, cov, yerr=[yerr_lo, yerr_hi],
            fmt=style["marker"] + "-", color=style["color"],
            lw=1.5, markersize=5.5, capsize=3,
            label=f"{gen} truth generator"
        )

    hep.cms.label(loc=0, data=False, label="Preliminary", com=13.6, ax=ax, lumi=None)
    ax.set_xlabel(r"$m_X$ [GeV]", fontsize=14)
    ax.set_ylabel(r"Coverage (Fraction with $\mathrm{CL}_s \geq 0.05$)", fontsize=14)
    min_cov = min(r["lo_95"] for r in summary_results) if summary_results else 0.8
    ax.set_ylim(max(0.0, min(0.8, min_cov - 0.05)), 1.05)
    ax.legend(loc="lower left", fontsize=11, framealpha=0.9)
    ax.grid(alpha=0.25)

    out_png = out_dir / "coverage_vs_mass.png"
    out_pdf = out_dir / "coverage_vs_mass.pdf"
    fig.savefig(str(out_png), dpi=180, bbox_inches="tight")
    fig.savefig(str(out_pdf), bbox_inches="tight")
    plt.close(fig)
    print(f">> Saved coverage diagnostic plots to: {out_png} (.pdf)")


def main():
    parser = argparse.ArgumentParser(description="Sliding-window coverage test")
    parser.add_argument("--cat", type=str, default="inclusive", choices=["inclusive", "eta", "dR"], help="Category")
    parser.add_argument("--folder_tag", type=str, required=True, help="Folder tag")
    parser.add_argument("--tag", type=str, required=True, help="Workspace tag")
    parser.add_argument("--regions", nargs="+", default=["region0", "region1", "region2"], help="Regions to evaluate")
    parser.add_argument("--eras", nargs="+", default=["allYears"], help="Eras to run")
    parser.add_argument("--mass_selector", "--mass", "--points", default="", help="Mass selector (e.g. '1.3' or '1.0,1.3' or '1.0:2.0')")
    parser.add_argument("--ntoys", type=int, default=200, help="Number of toys per generator")
    parser.add_argument("--expectSignal", type=str, default="limits", help="Injected signal strength: 'limits' for median expected limit, or float")
    parser.add_argument("--fit_tag", type=str, default=None, help="Fit tag (e.g. frozenTriggerNuisance)")
    parser.add_argument("--freezeParameters", type=str, default=None, help="Parameters to freeze during fit")
    parser.add_argument("--setParameters", type=str, default=None, help="Parameters to set during fit")
    parser.add_argument("--rMax", type=float, default=150.0, help="rMax passed to Combine")
    parser.add_argument("--timeout", type=int, default=600, help="Timeout in seconds per toy fit")
    parser.add_argument("--jobs", type=int, default=8, help="Parallel worker threads")
    parser.add_argument("--no_caching", action="store_true", default=False, help="Do not reuse existing results")
    parser.add_argument("--plot_only", action="store_true", default=False, help="Only generate summary CSV and plots from cached results")

    args = parser.parse_args()
    run_coverage_study(args)


if __name__ == "__main__":
    main()
