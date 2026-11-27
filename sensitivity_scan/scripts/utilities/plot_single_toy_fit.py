#!/usr/bin/env python3
"""
Single Toy Fit & Plotter Tool
Extracts an arbitrary toy (by index) from a multi-toy GenerateOnly ROOT file,
runs Combine FitDiagnostics with shapes, and produces the 2-pad overlay plot (.png + .pdf).
"""

import argparse
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


def infer_metadata(toys_file, ws_file):
    meta = {}
    tf_name = Path(toys_file).name
    ws_name = Path(ws_file).name if ws_file else ""

    # Infer truth label
    m_truth = re.search(r"true([A-Za-z0-9]+)", tf_name)
    if m_truth:
        meta["truth_label"] = m_truth.group(1)

    # Infer era
    for e in ["2022EE", "2022", "2023BPix", "2023", "allYears"]:
        if f"_{e}" in tf_name or f"_{e}" in ws_name:
            meta["era"] = e
            break

    # Infer fit label from ws
    for f_lbl in ["chebyshev", "Chebyshev", "logpoly", "Logpoly"]:
        if f"_{f_lbl.lower()}_" in ws_name.lower():
            meta["fit_label"] = "Chebyshev" if "cheb" in f_lbl.lower() else "Logpoly"
            break

    # Infer mass and region from path
    full_path = str(Path(toys_file).resolve())
    m_mass = re.search(r"/ee/([0-9.]+)/", full_path)
    if m_mass:
        meta["mass"] = m_mass.group(1)
    m_reg = re.search(r"cards_(region[0-2])", full_path)
    if m_reg:
        meta["region"] = m_reg.group(1)

    return meta


def main():
    parser = argparse.ArgumentParser(description="Run FitDiagnostics on an arbitrary toy index and plot it.")
    parser.add_argument("--toys", required=True, help="Path to multi-toy GenerateOnly ROOT file")
    parser.add_argument("--ws", required=True, help="Path to B-only MultiDimFit workspace ROOT file")
    parser.add_argument("--toy-idx", type=int, default=1, help="Toy index to extract and fit (e.g. 5)")
    parser.add_argument("--era", default=None, help="Era (e.g. 2022, allYears)")
    parser.add_argument("--region", default=None, help="Region (e.g. region2)")
    parser.add_argument("--mass", default=None, help="Mass in GeV (e.g. 6.8)")
    parser.add_argument("--category", default="inclusive", help="Category (default: inclusive)")
    parser.add_argument("--truth-label", default=None, help="Truth model label (e.g. Logpoly, Chebyshev)")
    parser.add_argument("--fit-label", default=None, help="Fit model label (e.g. Chebyshev, Logpoly)")
    parser.add_argument("--rMin", type=float, default=-80.0, help="Minimum r in FitDiagnostics (default: -80)")
    parser.add_argument("--rMax", type=float, default=80.0, help="Maximum r in FitDiagnostics (default: 80)")
    parser.add_argument("--setParameters", default="", help="Parameters to set in Combine (e.g. CMS_EXO25020_bkgEnvelopeIdx_2022=0)")
    parser.add_argument("--freezeParameters", default="", help="Parameters to freeze in Combine")
    parser.add_argument("-o", "--output-folder", default="./", help="Output directory for plots")
    parser.add_argument("--workdir", default="/tmp", help="Temporary directory for intermediate fit files")
    args = parser.parse_args()

    meta = infer_metadata(args.toys, args.ws)
    era = args.era or meta.get("era", "2022")
    region = args.region or meta.get("region", "region2")
    mass = args.mass or meta.get("mass", "6.8")
    truth_label = args.truth_label or meta.get("truth_label", "TrueModel")
    fit_label = args.fit_label or meta.get("fit_label", "FitModel")

    script_dir = Path(__file__).resolve().parent
    basedir = script_dir.parent.parent

    # Auto-set envelope index if not explicitly passed and era != allYears
    set_params = args.setParameters
    freeze_params = args.freezeParameters
    if not set_params and era != "allYears":
        idx_val = "0" if "cheb" in fit_label.lower() else "1"
        param_name = f"CMS_EXO25020_bkgEnvelopeIdx_{era}"
        set_params = f"{param_name}={idx_val}"
        freeze_params = param_name

    workdir = Path(args.workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    out_dir = Path(args.output_folder).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    single_toy_root = workdir / f"single_toy_idx{args.toy_idx}_{truth_label}.root"
    label = f"toy{args.toy_idx}_{fit_label}_M{mass}_{era}"
    fitdiag_root = workdir / f"fitDiagnostics.{label}.root"

    # Step 1: Extract single toy
    print(f">> Extracting toy_{args.toy_idx} from {args.toys}...")
    extract_cmd = [
        "python3",
        str(script_dir / "extract_single_toy.py"),
        "-i", str(Path(args.toys).resolve()),
        "-o", str(single_toy_root),
        "-t", str(args.toy_idx),
    ]
    subprocess.run(extract_cmd, check=True)

    # Step 2: Run Combine FitDiagnostics
    print(f">> Running Combine FitDiagnostics on toy_{args.toy_idx} (r range: [{args.rMin}, {args.rMax}])...")
    combine_cmd = [
        "combine", "-M", "FitDiagnostics",
        str(Path(args.ws).resolve()),
        "--rMin", str(args.rMin),
        "--rMax", str(args.rMax),
        "--toysFile", str(single_toy_root),
        "-t", "1",
        "-n", f".{label}",
        "--snapshotName", "MultiDimFit",
        "--toysFrequentist",
        "--bypassFrequentistFit",
        "--skipBOnlyFit",
        "--cminDefaultMinimizerStrategy", "0",
        "--X-rtd", "MINIMIZER_freezeDisassociatedParams",
        "--robustFit", "1",
        "--saveWorkspace",
        "--saveShapes",
        "--saveNormalizations",
        "-v", "0",
    ]
    if set_params:
        combine_cmd.extend(["--setParameters", set_params])
    if freeze_params:
        combine_cmd.extend(["--freezeParameters", freeze_params])

    if shutil.which("combine") is None:
        cmssw_src = "/eos/home-n/npalmeri/DiEleAnalyzer/combine/CMSSW_14_1_0_pre4/src"
        cmd_str = " ".join([shlex.quote(c) for c in combine_cmd])
        bash_cmd = f"source /cvmfs/cms.cern.ch/cmsset_default.sh && cd {cmssw_src} && eval `scramv1 runtime -sh` && cd {shlex.quote(str(workdir))} && {cmd_str}"
        subprocess.run(bash_cmd, shell=True, executable="/bin/bash", check=True)
    else:
        subprocess.run(combine_cmd, cwd=str(workdir), check=True)

    # Step 3: Run plot_toy_fit.py
    print(f">> Rendering plot for toy_{args.toy_idx}...")
    plot_cmd = [
        "python3",
        str(script_dir / "plot_toy_fit.py"),
        "--toy-file", str(single_toy_root),
        "--sb-files", str(fitdiag_root),
        "--fit-labels", fit_label,
        "--toy-index", "1",
        "--category", args.category,
        "--era", era,
        "--region", region,
        "--mass", str(mass),
        "--truth-label", truth_label,
        "-o", str(out_dir),
    ]
    subprocess.run(plot_cmd, check=True)

    # Rename output files to reflect the real toy index
    old_base = out_dir / f"toy_fit_{args.category}_{region}_{era}_M{mass}_truth{truth_label}_toy1"
    new_base = out_dir / f"toy_fit_{args.category}_{region}_{era}_M{mass}_truth{truth_label}_toy{args.toy_idx}"
    for ext in [".png", ".pdf"]:
        old_f = Path(f"{old_base}{ext}")
        new_f = Path(f"{new_base}{ext}")
        if old_f.exists():
            old_f.rename(new_f)
            print(f">> Final plot saved: {new_f}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
