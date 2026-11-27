#!/usr/bin/env python3
import os
import sys
import argparse
import subprocess

def main():
    parser = argparse.ArgumentParser(description="Run FitDiagnostics on a split-regions workspace (B-only or S+B) and optionally plot.")
    parser.add_argument("-m", "--mass", type=float, required=True, help="Mass point (e.g. 3.5 or 6.3)")
    parser.add_argument("-e", "--era", type=str, default="2022EE", choices=["2022", "2022EE", "2023", "2023BPix", "allYears"])
    parser.add_argument("-r", "--region", type=str, default="region1", choices=["region0", "region1", "region2"])
    parser.add_argument("-c", "--cat_id", type=int, default=4, help="Category ID (default: 4 = inclusive)")
    parser.add_argument("--cards_base", type=str, default="cards/261102/cards_region1_data_envelope_allCorrections_binned/ee", help="Base cards path")
    parser.add_argument("--b_only", action="store_true", help="Run B-only fit (--skipSBFit)")
    parser.add_argument("--prefit_only", action="store_true", help="Dump prefit shapes only (--skipSBFit --skipBOnlyFit)")
    parser.add_argument("-o", "--output_folder", type=str, default="plots/split_regions", help="Output plot folder")
    parser.add_argument("--plot", action="store_true", help="Automatically call plot_split_regions_fit.py after fitting")
    parser.add_argument("--rMin", type=float, default=-30.0, help="rMin")
    parser.add_argument("--rMax", type=float, default=30.0, help="rMax")
    args = parser.parse_args()

    mass_str = f"{args.mass:.2f}" if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}"
    ws_file = os.path.join(args.cards_base, mass_str, f"Xee_ee_{args.cat_id}_{args.era}.root")
    
    if not os.path.exists(ws_file):
        print(f"[Error] Workspace file not found: {ws_file}")
        sys.exit(1)

    workdir = os.path.dirname(ws_file)
    tag = "bonly" if args.b_only else ("prefit" if args.prefit_only else "sb")
    out_name = f"_split_{tag}_{args.era}"
    fit_root_name = f"fitDiagnostics{out_name}.root"

    cmd = [
        "combine", "-M", "FitDiagnostics",
        os.path.basename(ws_file),
        "--saveNormalizations",
        "--saveShapes",
        "--cminDefaultMinimizerStrategy", "0",
        "--robustFit", "1",
        "-n", out_name,
        "-v", "1"
    ]

    if args.prefit_only:
        cmd.extend(["--skipSBFit", "--skipBOnlyFit", "--preFitValue", "0"])
    elif args.b_only:
        cmd.extend(["--skipSBFit", "--preFitValue", "0"])
    else:
        cmd.extend(["--rMin", str(args.rMin), "--rMax", str(args.rMax)])

    log_file = os.path.join(workdir, f"fitDiagnostics{out_name}.log")
    print(f">> Running combine in {workdir}:")
    print("   " + " ".join(cmd))
    print(f"   (log: {log_file})")
    with open(log_file, "w") as f_log:
        res = subprocess.run(cmd, cwd=workdir, stdout=f_log, stderr=subprocess.STDOUT)
    if res.returncode != 0:
        print(f"[Error] Combine failed with exit code {res.returncode}. Check log: {log_file}")
        sys.exit(res.returncode)

    fit_file_path = os.path.join(workdir, fit_root_name)
    print(f"[OK] Fit completed: {fit_file_path}")

    if args.plot:
        plot_cmd = [
            "python3", "scripts/utilities/plot_split_regions_fit.py",
            "--basefolder", args.cards_base,
            "-i", f"Xee_ee_{args.cat_id}_{args.era}.root",
            "-f", fit_file_path,
            "-m", str(args.mass),
            "-c", str(args.cat_id),
            "-r", args.region,
            "--era", args.era,
            "--binned", "True",
            "-o", args.output_folder
        ]
        if args.prefit_only:
            plot_cmd.append("--prefit")
        elif args.b_only:
            plot_cmd.append("--b_only")

        print(f">> Plotting fit:")
        print("   " + " ".join(plot_cmd))
        subprocess.run(plot_cmd)

if __name__ == "__main__":
    main()

