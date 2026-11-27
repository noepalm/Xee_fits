#!/usr/bin/env python3
import ROOT
import argparse
import glob
import os
import re
from pathlib import Path
import numpy as np

# Silence ROOT verbosity
ROOT.gROOT.SetBatch(True)
ROOT.RooMsgService.instance().setGlobalKillBelow(ROOT.RooFit.FATAL)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Extract and summarize Significance and/or Goodness-of-Fit (GoF) p-values across masses, eras, and regions."
    )
    parser.add_argument(
        "-m", "--masses",
        type=float,
        nargs="+",
        required=True,
        help="Space-separated list of mass points (e.g. 1.8 1.9 2.0 2.1)",
    )
    parser.add_argument(
        "-e", "--eras",
        type=str,
        nargs="+",
        default=["allYears", "2022", "2022EE", "2023", "2023BPix"],
        help="Space-separated list of eras (default: allYears 2022 2022EE 2023 2023BPix)",
    )
    parser.add_argument(
        "-r", "--regions",
        type=str,
        nargs="+",
        default=None,
        help="Space-separated list of regions to compare (e.g. region0 region1). If not provided, single-region mode using --basefolder is used.",
    )
    parser.add_argument(
        "--mode",
        choices=["significance", "gof", "both"],
        default="significance",
        help="Metric(s) to report: 'significance', 'gof', or 'both' (default: significance).",
    )
    parser.add_argument(
        "--combine_tag",
        type=str,
        default="observed",
        help="Combine tag in filename higgsCombine.<combine_tag>.Significance.mH120.root (default: observed).",
    )
    parser.add_argument(
        "--fit_tags",
        type=str,
        nargs="+",
        default=None,
        help="Fit tag(s) for GoF filenames. Can be one tag per region or a single global tag (default: none).",
    )
    parser.add_argument(
        "--category",
        type=str,
        default="inclusive",
        help="Category name used in GoF filenames (default: inclusive).",
    )
    parser.add_argument(
        "--folder_tag",
        type=str,
        default="260915",
        help="Folder tag for cards directory (e.g. 260915). Used when resolving region card paths.",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default="envelope_allCorrections_binned",
        help="Tag appended to cards folder name (e.g. envelope_allCorrections_binned).",
    )
    parser.add_argument(
        "--basefolder",
        type=str,
        default=".",
        help="Base folder where mass subdirectories are stored in single-region mode.",
    )
    parser.add_argument(
        "--cards_base",
        type=str,
        default="cards",
        help="Base directory for cards when using multi-region mode (default: cards).",
    )
    parser.add_argument(
        "-f", "--file_pattern",
        type=str,
        default=None,
        help="Custom pattern for significance root file (e.g. higgsCombine.{combine_tag}.Significance.mH120.root).",
    )
    parser.add_argument(
        "-o", "--output_folder",
        type=str,
        default=None,
        help="Output folder where the report will be saved. If omitted, prints to stdout only.",
    )
    parser.add_argument(
        "--report_name",
        type=str,
        default=None,
        help="Filename for the report (default depends on --mode).",
    )
    return parser.parse_args()


def extract_single_limit_value(file_path):
    """Retrieve the 'limit' branch value from a ROOT file."""
    if not os.path.exists(file_path):
        return None, f"File not found: {file_path}"
    f_fit = ROOT.TFile.Open(str(file_path), "READ")
    if not f_fit or f_fit.IsZombie():
        return None, f"Could not open file: {file_path}"
    tree = f_fit.Get("limit")
    if not tree or tree.GetEntries() == 0:
        f_fit.Close()
        return None, "'limit' tree not found or empty"
    tree.GetEntry(0)
    val = float(tree.limit)
    f_fit.Close()
    return val, None


def extract_significance_and_pvalue(dir_path, era, combine_tag="observed"):
    """
    Retrieve p-value and actual significance from separate significance run files if present:
      - p-value: higgsCombine.{combine_tag}_{era}.Significance.mH120.root
      - significance: higgsCombine.{combine_tag}_significance_{era}.Significance.mH120.root
    Falls back gracefully between files and computes missing values when needed.
    """
    dir_path = Path(dir_path)

    # 1. P-value file candidates
    pval_candidates = [
        dir_path / f"higgsCombine.{combine_tag}_{era}.Significance.mH120.root",
        dir_path / f"higgsCombine.{combine_tag}.Significance.mH120.root",
    ]
    pval_file = next((f for f in pval_candidates if f.exists()), None)

    # 2. Significance file candidates
    sig_candidates = [
        dir_path / f"higgsCombine.{combine_tag}_significance_{era}.Significance.mH120.root",
        dir_path / f"higgsCombine.{combine_tag}_significance.Significance.mH120.root",
    ]
    sig_file = next((f for f in sig_candidates if f.exists()), None)

    pval = None
    sig = None
    err_msg = None

    if pval_file:
        val, err = extract_single_limit_value(pval_file)
        if err is None:
            pval = val
        else:
            err_msg = err

    if sig_file:
        val, err = extract_single_limit_value(sig_file)
        if err is None:
            sig = val
        elif err_msg is None:
            err_msg = err

    # If we have pval but no dedicated sig file, compute sig from pval
    if sig is None and pval is not None:
        if pval <= 0.0:
            sig = float("inf")
        elif pval >= 1.0:
            sig = float("-inf")
        else:
            sig = float(ROOT.Math.normal_quantile_c(pval, 1.0))

    # If we have sig but no dedicated pval file, compute pval from sig
    if pval is None and sig is not None:
        pval = float(ROOT.Math.normal_cdf_c(sig))

    if pval is None and sig is None:
        if err_msg is None:
            err_msg = "Significance/p-value root file not found"
        return None, None, err_msg

    return pval, sig, None


def extract_gof_pvalue(dir_path, era, region, mass_str, category="inclusive", fit_tag=""):
    """
    Compute GoF p-value from observed and toys GoodnessOfFit root files.
    Files matching:
      higgsCombine_{category}{fit_tag_label}_{era}_{region}_obs.GoodnessOfFit.mH{mass}.root
      higgsCombine_{category}{fit_tag_label}_{era}_{region}_toys.GoodnessOfFit.mH{mass}.*.root
    """
    if not os.path.isdir(dir_path):
        return None, None, None, f"Directory not found: {dir_path}"

    fit_tag_label = f"_{fit_tag}" if fit_tag else ""

    # Observed file
    obs_pattern = f"higgsCombine_{category}{fit_tag_label}_{era}_{region}_obs.GoodnessOfFit.mH{mass_str}.root"
    obs_path = os.path.join(dir_path, obs_pattern)

    # Fallback without mass_str if named mH120 or similar
    if not os.path.exists(obs_path):
        candidates = glob.glob(os.path.join(dir_path, f"higgsCombine_{category}{fit_tag_label}_{era}_{region}_obs.GoodnessOfFit*.root"))
        if candidates:
            obs_path = candidates[0]
        else:
            return None, None, None, f"Obs GoF file not found: {obs_pattern}"

    f_obs = ROOT.TFile.Open(obs_path, "READ")
    if not f_obs or f_obs.IsZombie():
        return None, None, None, f"Could not open obs file: {obs_path}"
    t_obs = f_obs.Get("limit")
    if not t_obs or t_obs.GetEntries() == 0:
        f_obs.Close()
        return None, None, None, "limit tree not found in obs file"
    t_obs.GetEntry(0)
    obs_val = float(t_obs.limit)
    f_obs.Close()

    # Toys file(s)
    toys_pattern = os.path.join(dir_path, f"higgsCombine_{category}{fit_tag_label}_{era}_{region}_toys.GoodnessOfFit.mH{mass_str}.*.root")
    toy_files = glob.glob(toys_pattern)
    if not toy_files:
        toy_files = glob.glob(os.path.join(dir_path, f"higgsCombine_{category}{fit_tag_label}_{era}_{region}_toys.GoodnessOfFit*.root"))

    if not toy_files:
        return obs_val, None, None, "No GoF toys files found"

    toys = []
    for tf in toy_files:
        f_toy = ROOT.TFile.Open(tf, "READ")
        if not f_toy or f_toy.IsZombie():
            continue
        t_toy = f_toy.Get("limit")
        if t_toy:
            for i in range(t_toy.GetEntries()):
                t_toy.GetEntry(i)
                toys.append(float(t_toy.limit))
        f_toy.Close()

    if not toys:
        return obs_val, None, 0, "GoF toys file empty"

    toys_arr = np.array(toys)
    pval = float(np.sum(toys_arr > obs_val)) / float(toys_arr.size)
    return obs_val, pval, len(toys_arr), None


def format_sig_cell(pval, sig, err_msg):
    if err_msg is not None:
        return "N/A"
    return f"{sig:+.2f} sig. (p={pval:.2e})"


def format_gof_cell(obs_val, pval, n_toys, err_msg):
    if err_msg is not None:
        return "N/A"
    flag = " [!]" if (pval is not None and pval < 0.05) else ""
    return f"p={pval:.3f}{flag}"


def format_combined_cell(sig_tuple, gof_tuple):
    # sig_tuple: (pval, sig, err_msg)
    # gof_tuple: (obs_val, pval, n_toys, err_msg)
    sig_str = format_sig_cell(*sig_tuple)
    gof_str = format_gof_cell(*gof_tuple)
    return f"S+B: {sig_str} | GoF: {gof_str}"


def center_cell(text, width):
    """
    Center text within width, but do not count trailing '[!]' in the centering calculation
    so that numbers and columns align with unflagged rows.
    """
    if text.endswith(" [!]"):
        base_text = text[:-4]
        total_padding = max(0, width - len(base_text))
        left_pad = total_padding // 2
        right_pad = max(0, total_padding - left_pad - 4)
        return " " * left_pad + base_text + " [!]" + " " * right_pad
    return f"{text:^{width}}"


def main():
    args = parse_args()
    is_multi_region = bool(args.regions)

    # Determine default report filename based on mode
    if not args.report_name:
        if args.mode == "significance":
            report_name = "significance_pvalue_summary.txt"
        elif args.mode == "gof":
            report_name = "gof_pvalue_summary.txt"
        else:
            report_name = "significance_and_gof_summary.txt"
    else:
        report_name = args.report_name

    lines = []
    lines.append("=" * 115)
    title = {
        "significance": "SIGNIFICANCE & P-VALUE SUMMARY REPORT",
        "gof": "GOODNESS-OF-FIT (GoF) P-VALUE SUMMARY REPORT",
        "both": "SIGNIFICANCE & GOODNESS-OF-FIT (GoF) SUMMARY REPORT",
    }[args.mode]
    lines.append(f" {title}")
    lines.append("=" * 115)
    lines.append(f"Masses:      {' '.join(f'{m:.1f}' for m in args.masses)}")
    lines.append(f"Eras:        {' '.join(args.eras)}")
    if args.mode in ("significance", "both"):
        lines.append(f"Combine tag: {args.combine_tag}")

    default_sig_filename = f"higgsCombine.{args.combine_tag}.Significance.mH120.root"

    if not is_multi_region:
        basefolder = Path(args.basefolder)
        lines.append(f"Base folder: {basefolder}")
        sig_file_pattern = args.file_pattern or default_sig_filename
        if args.mode in ("significance", "both"):
            lines.append(f"Sig pattern: {sig_file_pattern}")
        lines.append("-" * 115)

        for mass in args.masses:
            mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"
            lines.append(f"\n[ Mass = {mass_str} GeV ]")
            if args.mode == "significance":
                lines.append(f"  {'Era':<12} | {'Significance':<16} | {'p-value':<16} | {'Summary':<28}")
                lines.append("  " + "-" * 78)
            elif args.mode == "gof":
                lines.append(f"  {'Era':<12} | {'GoF Obs':<16} | {'GoF p-value':<16} | {'N toys':<10} | {'Summary':<28}")
                lines.append("  " + "-" * 90)
            else:
                lines.append(f"  {'Era':<12} | {'Significance':<22} | {'GoF (saturated)':<28}")
                lines.append("  " + "-" * 66)

            for era in args.eras:
                mass_dir = basefolder / mass_str

                if args.mode == "significance":
                    if args.file_pattern:
                        filename = args.file_pattern.format(
                            era=era,
                            mass=mass_str,
                            combine_tag=args.combine_tag,
                        )
                        file_path = mass_dir / filename
                        val, err_msg = extract_single_limit_value(file_path)
                        if err_msg is not None:
                            pval, sig = None, None
                        else:
                            # If value looks like a p-value (<= 1.0)
                            if val <= 1.0:
                                pval = val
                                sig = float(ROOT.Math.normal_quantile_c(pval, 1.0)) if pval > 0 else float("inf")
                            else:
                                sig = val
                                pval = float(ROOT.Math.normal_cdf_c(sig))
                    else:
                        pval, sig, err_msg = extract_significance_and_pvalue(mass_dir, era, combine_tag=args.combine_tag)

                    if err_msg is not None:
                        lines.append(f"  {era:<12} | ERROR: {err_msg}")
                    else:
                        sig_str = f"{sig:+.3f} sigma"
                        pval_str = f"{pval:.6e}"
                        summary_str = format_sig_cell(pval, sig, None)
                        lines.append(f"  {era:<12} | {sig_str:>14}   | {pval_str:>14}   | {summary_str:<28}")

                elif args.mode == "gof":
                    # Derive region name if possible or assume region0
                    obs_val, pval, n_toys, err_msg = extract_gof_pvalue(
                        str(mass_dir), era, region="region0", mass_str=mass_str, category=args.category
                    )
                    if err_msg is not None:
                        lines.append(f"  {era:<12} | ERROR: {err_msg}")
                    else:
                        obs_str = f"{obs_val:.2f}"
                        val_str = f"{pval:.4f}"
                        flag = " [!]" if (pval is not None and pval < 0.05) else "    "
                        pval_str = f"{val_str:>10}{flag}"
                        summary_str = format_gof_cell(obs_val, pval, n_toys, None)
                        lines.append(f"  {era:<12} | {obs_str:>14}   | {pval_str:>16}   | {n_toys:>8}   | {summary_str:<28}")

                else:
                    if args.file_pattern:
                        filename = args.file_pattern.format(
                            era=era,
                            mass=mass_str,
                            combine_tag=args.combine_tag,
                        )
                        file_path = mass_dir / filename
                        val, err_msg = extract_single_limit_value(file_path)
                        if err_msg is not None:
                            sig_res = (None, None, err_msg)
                        elif val <= 1.0:
                            sig_res = (val, float(ROOT.Math.normal_quantile_c(val, 1.0)) if val > 0 else float("inf"), None)
                        else:
                            sig_res = (float(ROOT.Math.normal_cdf_c(val)), val, None)
                    else:
                        sig_res = extract_significance_and_pvalue(mass_dir, era, combine_tag=args.combine_tag)

                    gof_res = extract_gof_pvalue(str(mass_dir), era, region="region0", mass_str=mass_str, category=args.category)
                    sig_cell = format_sig_cell(*sig_res)
                    gof_cell = format_gof_cell(*gof_res)
                    lines.append(f"  {era:<12} | {sig_cell:<22} | {gof_cell:<28}")
    else:
        regions = args.regions
        folder_prefix = f"{args.folder_tag}/" if args.folder_tag else ""
        tag_suffix = f"_{args.tag}" if args.tag else ""

        # Map each region to its fit_tag
        region_fit_tags = {}
        if args.fit_tags:
            if len(args.fit_tags) == 1:
                for r in regions:
                    region_fit_tags[r] = args.fit_tags[0]
            elif len(args.fit_tags) == len(regions):
                for r, ft in zip(regions, args.fit_tags):
                    region_fit_tags[r] = ft
            else:
                raise ValueError(
                    f"Number of --fit_tags ({len(args.fit_tags)}) must be 1 or match number of --regions ({len(regions)})"
                )
        else:
            for r in regions:
                region_fit_tags[r] = ""

        lines.append(f"Regions:     {' '.join(regions)}")
        if any(region_fit_tags.values()):
            lines.append(f"Fit tags:    {' '.join(f'{r}:{region_fit_tags[r]}' for r in regions if region_fit_tags[r])}")
        if args.folder_tag:
            lines.append(f"Folder tag:  {args.folder_tag}")
        if args.tag:
            lines.append(f"Card tag:    {args.tag}")
        lines.append("-" * 115)

        # Region column layout
        col_width = 32 if args.mode != "both" else 52
        header_regions = " | ".join(f"{r:^{col_width}}" for r in regions)
        separator = " | ".join("-" * col_width for _ in regions)

        for mass in args.masses:
            mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"
            lines.append(f"\n[ Mass = {mass_str} GeV ]")
            lines.append(f"  {'Era':<12} | {header_regions}")
            lines.append("  " + "-" * 12 + "-+-" + separator)

            for era in args.eras:
                region_results = []
                for r in regions:
                    card_dir_name = f"cards_{r}_data{tag_suffix}"
                    cards_path = Path(args.cards_base) / folder_prefix / card_dir_name / "ee" / mass_str
                    ft = region_fit_tags[r]

                    if args.mode == "significance":
                        if args.file_pattern:
                            filename = args.file_pattern.format(
                                era=era,
                                mass=mass_str,
                                region=r,
                                combine_tag=args.combine_tag,
                            )
                            file_path = cards_path / filename
                            val, err_msg = extract_single_limit_value(file_path)
                            if err_msg is not None:
                                pval, sig = None, None
                            elif val <= 1.0:
                                pval = val
                                sig = float(ROOT.Math.normal_quantile_c(pval, 1.0)) if pval > 0 else float("inf")
                            else:
                                sig = val
                                pval = float(ROOT.Math.normal_cdf_c(sig))
                        else:
                            pval, sig, err_msg = extract_significance_and_pvalue(cards_path, era, combine_tag=args.combine_tag)

                        res_str = format_sig_cell(pval, sig, err_msg)

                    elif args.mode == "gof":
                        obs_val, pval, n_toys, err_msg = extract_gof_pvalue(
                            str(cards_path), era, region=r, mass_str=mass_str, category=args.category, fit_tag=ft
                        )
                        res_str = format_gof_cell(obs_val, pval, n_toys, err_msg)

                    else:
                        if args.file_pattern:
                            filename = args.file_pattern.format(
                                era=era,
                                mass=mass_str,
                                region=r,
                                combine_tag=args.combine_tag,
                            )
                            file_path = cards_path / filename
                            val, err_msg = extract_single_limit_value(file_path)
                            if err_msg is not None:
                                sig_res = (None, None, err_msg)
                            elif val <= 1.0:
                                sig_res = (val, float(ROOT.Math.normal_quantile_c(val, 1.0)) if val > 0 else float("inf"), None)
                            else:
                                sig_res = (float(ROOT.Math.normal_cdf_c(val)), val, None)
                        else:
                            sig_res = extract_significance_and_pvalue(cards_path, era, combine_tag=args.combine_tag)

                        gof_res = extract_gof_pvalue(
                            str(cards_path), era, region=r, mass_str=mass_str, category=args.category, fit_tag=ft
                        )
                        res_str = format_combined_cell(sig_res, gof_res)

                    region_results.append(center_cell(res_str, col_width))

                row = " | ".join(region_results)
                lines.append(f"  {era:<12} | {row}")

    lines.append("\n" + "=" * 115)
    full_report = "\n".join(lines) + "\n"

    # Print to console
    print(full_report)

    # Save to file if output folder is given
    if args.output_folder:
        out_dir = Path(args.output_folder)
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / report_name
        with open(report_path, "w") as f:
            f.write(full_report)
        print(f"[OK] Saved summary report to: {report_path}")


if __name__ == "__main__":
    main()
