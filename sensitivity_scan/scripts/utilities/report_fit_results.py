#!/usr/bin/env python3
import ROOT
import argparse
import os
from pathlib import Path

# Silence ROOT verbosity
ROOT.gROOT.SetBatch(True)
ROOT.RooMsgService.instance().setGlobalKillBelow(ROOT.RooFit.FATAL)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Extract and summarize best-fit signal strength r values across masses, eras, and regions."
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
        required=True,
        help="Space-separated list of eras (e.g. 2022 2022EE 2023 2023BPix)",
    )
    parser.add_argument(
        "-r", "--regions",
        type=str,
        nargs="+",
        default=None,
        help="Space-separated list of regions to compare (e.g. region0 region1). If not provided, single-region mode using --basefolder is used.",
    )
    parser.add_argument(
        "--fit_tags",
        type=str,
        nargs="+",
        default=None,
        help="Fit tag(s) to append to fit diagnostics filename. Can be one tag per region or a single global tag.",
    )
    parser.add_argument(
        "--compare_fit_tags",
        "--compare-fit-tags",
        action="store_true",
        default=False,
        help="Compare fit tags side-by-side in columns (automatically enabled if 1 region and multiple fit tags are provided).",
    )
    parser.add_argument(
        "--folder_tag",
        type=str,
        default="",
        help="Folder tag for cards directory (e.g. 261012). Used when resolving region card paths.",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default="envelope_allCorrections_binned",
        help="Tag appended to cards folder name (e.g. envelope_allCorrections_binned).",
    )
    parser.add_argument(
        "--category",
        type=str,
        default="inclusive",
        help="Category name used in fitDiagnostics filename (default: inclusive).",
    )
    parser.add_argument(
        "--basefolder",
        type=str,
        default=".",
        help="Base folder where mass subdirectories are stored (e.g. <basefolder>/<mass>/fitDiagnostics_inclusive_<era>.root)",
    )
    parser.add_argument(
        "--cards_base",
        type=str,
        default="cards",
        help="Base directory for cards when using multi-region mode (default: cards).",
    )
    parser.add_argument(
        "-f", "--fit_file_pattern",
        type=str,
        default=None,
        help="Custom pattern for fit diagnostics root file (e.g. fitDiagnostics_inclusive_{fit_tag_label}_{era}.root). If not specified, constructed automatically.",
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
        default="fit_results_r_summary.txt",
        help="Filename for the report (default: fit_results_r_summary.txt)",
    )
    return parser.parse_args()


def extract_r_values(file_path):
    """Retrieve best-fit r, rHiErr, and rLoErr from tree_fit_sb in fitDiagnostics root file."""
    if not os.path.exists(file_path):
        return None, None, None, f"File not found: {file_path}"

    f_fit = ROOT.TFile.Open(str(file_path), "READ")
    if not f_fit or f_fit.IsZombie():
        return None, None, None, f"Could not open file: {file_path}"

    fit_tree = f_fit.Get("tree_fit_sb")
    if not fit_tree or fit_tree.GetEntries() == 0:
        f_fit.Close()
        return None, None, None, "tree_fit_sb not found or empty"

    fit_tree.GetEntry(0)
    r_val = float(fit_tree.r)
    r_hi = float(fit_tree.rHiErr)
    r_lo = float(fit_tree.rLoErr)

    f_fit.Close()
    return r_val, r_hi, r_lo, None


def normalize_fit_tag(ft):
    if not ft or ft.lower() in ("none", "default"):
        return ""
    return ft


def display_fit_tag(ft):
    if not ft or ft.lower() in ("none", "default"):
        return "(default)"
    return ft


def format_r(r_val, r_hi, r_lo, err_msg):
    if err_msg is not None:
        return "N/A"
    return f"{r_val:+.3f} +{r_hi:.3f}/-{r_lo:.3f}"


def main():
    args = parse_args()

    # Determine execution mode: multi-region vs legacy single-folder
    is_multi_region = bool(args.regions)

    lines = []
    lines.append("=" * 100)
    lines.append(" FIT DIAGNOSTICS: BEST-FIT SIGNAL STRENGTH (r) SUMMARY REPORT")
    lines.append("=" * 100)
    lines.append(f"Masses:      {' '.join(f'{m:.1f}' for m in args.masses)}")
    lines.append(f"Eras:        {' '.join(args.eras)}")

    if not is_multi_region:
        basefolder = Path(args.basefolder)
        lines.append(f"Base folder: {basefolder}")
        file_pattern = args.fit_file_pattern or "fitDiagnostics_inclusive_{era}.root"
        lines.append(f"Pattern:     {file_pattern}")
        lines.append("-" * 100)

        for mass in args.masses:
            mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"
            lines.append(f"\n[ Mass = {mass_str} GeV ]")
            lines.append(f"  {'Era':<12} | {'Best-fit r':<14} | {'+Err (Hi)':<12} | {'-Err (Lo)':<12} | {'Formatted r':<24}")
            lines.append("  " + "-" * 74)

            for era in args.eras:
                filename = file_pattern.format(era=era, mass=mass_str)
                file_path = basefolder / mass_str / filename

                r_val, r_hi, r_lo, err_msg = extract_r_values(file_path)

                if err_msg is not None:
                    lines.append(f"  {era:<12} | ERROR: {err_msg}")
                else:
                    formatted_r = f"{r_val:.3f} +{r_hi:.3f}/-{r_lo:.3f}"
                    lines.append(
                        f"  {era:<12} | {r_val:>12.4f}   | {r_hi:>10.4f}   | {r_lo:>10.4f}   | {formatted_r:<24}"
                    )
    else:
        regions = args.regions
        folder_prefix = f"{args.folder_tag}/" if args.folder_tag else ""
        tag_suffix = f"_{args.tag}" if args.tag else ""

        compare_fit_tags = args.compare_fit_tags or (
            args.fit_tags is not None and len(regions) == 1 and len(args.fit_tags) > 1
        )

        columns = []
        if compare_fit_tags:
            if not args.fit_tags:
                raise ValueError("--compare_fit_tags requires at least one --fit_tags")
            if len(regions) == 1:
                r = regions[0]
                for ft in args.fit_tags:
                    col_name = display_fit_tag(ft)
                    columns.append((r, normalize_fit_tag(ft), col_name))
            else:
                for r in regions:
                    for ft in args.fit_tags:
                        col_name = f"{r}:{display_fit_tag(ft)}"
                        columns.append((r, normalize_fit_tag(ft), col_name))
        else:
            if args.fit_tags:
                if len(args.fit_tags) == 1:
                    fit_tag_list = [normalize_fit_tag(args.fit_tags[0])] * len(regions)
                elif len(args.fit_tags) == len(regions):
                    fit_tag_list = [normalize_fit_tag(ft) for ft in args.fit_tags]
                else:
                    raise ValueError(
                        f"Number of --fit_tags ({len(args.fit_tags)}) must be 1 or match number of --regions ({len(regions)}), or use --compare_fit_tags."
                    )
            else:
                fit_tag_list = ["" for _ in regions]

            for r, ft in zip(regions, fit_tag_list):
                columns.append((r, ft, r))

        if compare_fit_tags:
            if len(regions) == 1:
                lines.append(f"Region:      {regions[0]}")
            else:
                lines.append(f"Regions:     {' '.join(regions)}")
            lines.append(f"Fit tags:    {' '.join(display_fit_tag(ft) for ft in args.fit_tags)}")
            lines.append(f"Comparison:  fit tags side-by-side")
        else:
            lines.append(f"Regions:     {' '.join(regions)}")
            if any(ft for _, ft, _ in columns):
                lines.append(f"Fit tags:    {' '.join(f'{r}:{ft}' for r, ft, _ in columns if ft)}")
            else:
                lines.append("Fit tags:    (none)")

        if args.folder_tag:
            lines.append(f"Folder tag:  {args.folder_tag}")
        if args.tag:
            lines.append(f"Card tag:    {args.tag}")
        lines.append("-" * 100)

        # Build column header side-by-side
        col_width = max(25, max(len(col_name) for _, _, col_name in columns) + 2)
        header_cols = " | ".join(f"{col_name:^{col_width}}" for _, _, col_name in columns)
        separator = " | ".join("-" * col_width for _ in columns)

        for mass in args.masses:
            mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"
            lines.append(f"\n[ Mass = {mass_str} GeV ]")
            lines.append(f"  {'Era':<12} | {header_cols}")
            lines.append("  " + "-" * 12 + "-+-" + separator)

            for era in args.eras:
                row_results = []
                for r, ft, col_name in columns:
                    fit_tag_label = f"_{ft}" if ft else ""

                    if args.fit_file_pattern:
                        filename = args.fit_file_pattern.format(
                            era=era,
                            mass=mass_str,
                            region=r,
                            fit_tag=ft,
                            fit_tag_label=fit_tag_label,
                            category=args.category,
                        )
                    else:
                        filename = f"fitDiagnostics_{args.category}{fit_tag_label}_{era}.root"

                    # Location follows sensitivity_scan/run_diagnostics_parallel.py conventions:
                    # cards/<folder_tag>/cards_<region>_data_<tag>/ee/<mass>/<filename>
                    card_dir_name = f"cards_{r}_data{tag_suffix}"
                    cards_path = Path(args.cards_base) / folder_prefix / card_dir_name / "ee" / mass_str / filename

                    r_val, r_hi, r_lo, err_msg = extract_r_values(cards_path)
                    res_str = format_r(r_val, r_hi, r_lo, err_msg)
                    row_results.append(f"{res_str:^{col_width}}")

                row = " | ".join(row_results)
                lines.append(f"  {era:<12} | {row}")

    lines.append("\n" + "=" * 100)
    full_report = "\n".join(lines) + "\n"

    # Print to console
    print(full_report)

    # Save to file if output folder is given
    if args.output_folder:
        out_dir = Path(args.output_folder)
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / args.report_name
        with open(report_path, "w") as f:
            f.write(full_report)
        print(f"[OK] Saved summary report to: {report_path}")


if __name__ == "__main__":
    main()
