import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

import numpy as np
import pickle
import ROOT

DEFAULT_ERAS = ["allYears", "2022", "2022EE", "2023", "2023BPix"]
REGIONS = ["region0", "region1", "region2"]
# DEFAULT_ERAS = ["allYears", "2022", "2022EE", "2023", "2023BPix"]
# REGIONS = ["region1"]

lumis = {
    "allYears": 58.6,
    "2022" : 7.73,
    "2022EE" : 26.62,
    "2023" : 14.54,
    "2023BPix" : 9.68,
}

eras = ["2022", "2022EE", "2023", "2023BPix"]

def get_mass_rmin_rmax(mass):
    boundaries = {0 : (0, 50), 1.25: (0,500), 2.0 : (0, 100), 3.0 : (0, 1000), 3.2 : (0, 100), 4.0 : (0, 10), 7.5: (0, 100), 9.0: (0, 2000)}

    for threshold, (rmin, rmax) in sorted(boundaries.items()):
        if mass >= threshold:
            return (-rmax, rmax)

# # 1. Parameter ranges [0, 10] separated by colons
# param_ranges = ":".join(
#     [f"t{i}_{era}_envelope=0,10" for i in range(15) for era in eras]
#     + [f"a{i}_{era}_envelope=0,10" for i in range(15) for era in eras]
# )

# # 2. Initial values (low orders = 0.001, higher orders = 0)
# set_params = ",".join(
#     [f"t{i}_{era}_envelope=0.001" for i in range(2) for era in eras]
#     + [f"t{i}_{era}_envelope=0" for i in range(2, 15) for era in eras]
#     + [f"a{i}_{era}_envelope=0.001" for i in range(3) for era in eras]
#     + [f"a{i}_{era}_envelope=0" for i in range(3, 15) for era in eras]
#     # + [f"CMS_scale_e=3"]
#     # + [f"CMS_EXO25020_bkgEnvelopeIdx_{era}=1" for era in eras]
# )

# # 3. Freeze higher orders
# freeze_params = ",".join(
#     [f"t{i}_{era}_envelope" for i in range(2, 15) for era in eras]
#     + [f"a{i}_{era}_envelope" for i in range(3, 15) for era in eras]
#     # + [f"CMS_scale_e"]
#     # + [f"CMS_EXO25020_bkgEnvelopeIdx_{era}" for era in eras]
# )

# 2. Initial values (low orders = 0.001, higher orders = 0)
set_params = ",".join(
    # [f"t{i}_{era}_envelope=0.001" for i in range(2) for era in eras]
    [f"t{i}_{era}_envelope=0" for i in range(5, 15) for era in eras]
    # + [f"a{i}_{era}_envelope=0.001" for i in range(3) for era in eras]
    + [f"a{i}_{era}_envelope=0" for i in range(6, 15) for era in eras]
    # + [f"CMS_scale_e=3"]
    + [f"CMS_EXO25020_bkgEnvelopeIdx_{era}=1" for era in eras]
)

# 3. Freeze higher orders
freeze_params = ",".join(
    [f"t{i}_{era}_envelope" for i in range(5, 15) for era in eras]
    + [f"a{i}_{era}_envelope" for i in range(6, 15) for era in eras]
    # + [f"CMS_scale_e"]
    # + [f"CMS_EXO25020_bkgEnvelopeIdx_{era}" for era in eras]
)


# Add global extra options here (example values shown but commented out):
COMMON_EXTRA_ARGS = [
    # "--setParameters", "signal_model_index_2023=0,signal_model_index_2022=0,signal_model_index_2022EE=0,signal_model_index_2023BPix=0,pdf_index_2022_envelope=0,pdf_index_2022EE_envelope=0,pdf_index_2023_envelope=0,pdf_index_2023BPix_envelope=0",
    # "--freezeParameters", "signal_model_index_2023,signal_model_index_2022,signal_model_index_2022EE,signal_model_index_2023BPix,pdf_index_2022_envelope,pdf_index_2022EE_envelope,pdf_index_2023_envelope,pdf_index_2023BPix_envelope",
    # 
    # "--setParameters", "pdf_index_2022_envelope=0,pdf_index_2022EE_envelope=0,pdf_index_2023_envelope=0,pdf_index_2023BPix_envelope=0",
    # "--freezeParameters", "pdf_index_2022_envelope,pdf_index_2022EE_envelope,pdf_index_2023_envelope,pdf_index_2023BPix_envelope",
    #
    # "--setParameters", ",".join([f"pdf_index_{year}_envelope=0,CMS_EXO25020_bkgEnvelopeIdx_{year}=0" for year in ["2022", "2022EE", "2023", "2023BPix"]]),
    # "--freezeParameters", ",".join([f"pdf_index_{year}_envelope,CMS_EXO25020_bkgEnvelopeIdx_{year}" for year in ["2022", "2022EE", "2023", "2023BPix"]]),
    # 
    "--cminDefaultMinimizerStrategy", "0",
    # "--freezeParameters", "CMS_scale_e",
    "--X-rtd", "MINIMIZER_freezeDisassociatedParams",
    # "--cminRunAllDiscreteCombinations",

    # "--freezeParameters", ",".join([f"CMS_EXO25020_bkgScale_{resonance}_{era}" for era in ["2022", "2022EE", "2023", "2023BPix"] for resonance in ["phi", "omega", "jpsi", "psi2s", "upsilon1s", "upsilon2s"]]),

    # "--bruteForce",
    # "--setBruteForceTypeAndAlgo", "Minuit2,Migrad",

    # ## for sliding window test
    # "--setParameters", set_params,
    # # "--setParameterRanges", param_ranges,
    # "--freezeParameters", freeze_params,
]

def cmd_to_string(cmd: list[str]) -> str:
    return " ".join(subprocess.list2cmdline([arg]) for arg in cmd)

def run_command(cmd: list[str], cwd: str) -> None:
    print(f"\n>>> [{cwd}] {cmd_to_string(cmd)}")
    subprocess.run(cmd, check=True, cwd=cwd)


LOG_MAX_BYTES = 500 * 1024
LOG_HEAD_LINES = 10


def trim_file_to_head_tail(path, max_bytes=LOG_MAX_BYTES, head_lines=LOG_HEAD_LINES):
    """Trim an existing log file in-place to first N lines + last max_bytes."""
    if not os.path.exists(path):
        return
    size = os.path.getsize(path)
    if size <= max_bytes:
        return

    with open(path, "rb") as f:
        head_parts = []
        for _ in range(head_lines):
            line = f.readline()
            if not line:
                break
            head_parts.append(line)
        head = b"".join(head_parts)

    with open(path, "rb") as f:
        f.seek(-max_bytes, os.SEEK_END)
        tail = f.read()

    marker = b"\n[... log trimmed; keeping first lines and tail ...]\n"
    with open(path, "wb") as f:
        f.write(head)
        f.write(marker)
        f.write(tail)


def format_expect_signal(value: float) -> str:
    text = f"{value:g}"
    return text.replace("-", "m").replace(".", "p")


def build_mode_tag(mode: str, expect_signal: float, file_tag: str = "") -> str:
    file_tag_str = f"_{file_tag}" if file_tag else ""
    if mode == "observed":
        return f"observed{file_tag_str}"
    signal_tag = format_expect_signal(expect_signal)
    return f"toys_r{signal_tag}{file_tag_str}"


def cards_folder(folder_tag: str, fit_tag: str, region: str, mass: str, tag: str = "") -> str:
    base = f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/cards/{folder_tag}"

    tags_to_check = []
    if tag:
        tags_to_check.append(tag)
    if fit_tag and fit_tag not in tags_to_check:
        tags_to_check.append(fit_tag)

    candidates = []
    for t in tags_to_check:
        if t.endswith("_binned"):
            candidates.append(f"cards_{region}_data_{t}")
            candidates.append(f"cards_{region}_{t}")
            t_nobin = t[:-7]
            candidates.append(f"cards_{region}_data_{t_nobin}")
            candidates.append(f"cards_{region}_{t_nobin}")
        else:
            candidates.append(f"cards_{region}_data_{t}_binned")
            candidates.append(f"cards_{region}_data_{t}")
            candidates.append(f"cards_{region}_{t}_binned")
            candidates.append(f"cards_{region}_{t}")

        if t in ("allCorrections", "allCorrections_binned"):
            candidates.append(f"cards_{region}_data_envelope_{t}_binned")
            candidates.append(f"cards_{region}_data_envelope_{t}")
            candidates.append(f"cards_{region}_envelope_{t}_binned")
            candidates.append(f"cards_{region}_envelope_{t}")

    unique_candidates = []
    for c in candidates:
        if c not in unique_candidates:
            unique_candidates.append(c)

    if mass:
        for cand in unique_candidates:
            cand_path = os.path.join(base, cand, "ee", mass)
            if os.path.isdir(cand_path):
                return cand_path

    for cand in unique_candidates:
        cand_ee = os.path.join(base, cand, "ee")
        if os.path.isdir(cand_ee):
            return os.path.join(cand_ee, mass) if mass else cand_ee

    fallback_tag = tag or fit_tag
    if not fallback_tag.endswith("_binned"):
        fallback_folder = f"cards_{region}_data_{fallback_tag}_binned"
    else:
        fallback_folder = f"cards_{region}_data_{fallback_tag}"
    return os.path.join(base, fallback_folder, "ee", mass)


def outfolder(folder_tag: str, fit_tag: str, tag: str = "", outdir: str = "") -> Path:
    if outdir:
        return Path(outdir)

    web_base = Path(f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{folder_tag}")

    tags_to_check = []
    if tag:
        tags_to_check.append(tag)
    if fit_tag and fit_tag not in tags_to_check:
        tags_to_check.append(fit_tag)

    candidates = []
    for t in tags_to_check:
        if t.endswith("_binned"):
            candidates.append(f"fitDiagnostics_grid_data_{t}")
            t_nobin = t[:-7]
            candidates.append(f"fitDiagnostics_grid_data_{t_nobin}")
        else:
            candidates.append(f"fitDiagnostics_grid_data_{t}_binned")
            candidates.append(f"fitDiagnostics_grid_data_{t}")

        if t in ("allCorrections", "allCorrections_binned"):
            candidates.append(f"fitDiagnostics_grid_data_envelope_{t}_binned")
            candidates.append(f"fitDiagnostics_grid_data_envelope_{t}")

    for cand in candidates:
        cand_path = web_base / cand / "mu0"
        if cand_path.is_dir():
            return cand_path / "pvalue"

    for cand in candidates:
        cand_path = web_base / cand
        if cand_path.is_dir():
            return cand_path / "mu0" / "pvalue"

    fallback_tag = tag or fit_tag
    if not fallback_tag.endswith("_binned"):
        fallback_folder = f"fitDiagnostics_grid_data_{fallback_tag}_binned"
    else:
        fallback_folder = f"fitDiagnostics_grid_data_{fallback_tag}"
    return web_base / fallback_folder / "mu0" / "pvalue"


def input_name_for_era(template: str, era: str) -> str:
    return template.format(era=era)


def parse_mass_selector(selector):
    """
    Parse a mass selector string into a structured specification.
    Supports:
      - 'min:max' -> range [min, max]
      - 'm1,m2,m3' -> explicit list of masses
      - 'm' -> single explicit mass point
    """
    if not selector:
        return None

    s = selector.strip()
    if not s:
        return None

    if ":" in s:
        parts = [p.strip() for p in s.split(":")]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"Invalid mass range syntax: '{selector}'. Expected 'min:max'.")
        m_min = float(parts[0])
        m_max = float(parts[1])
        if m_min > m_max:
            m_min, m_max = m_max, m_min
        return {
            "mode": "range",
            "min": m_min,
            "max": m_max,
        }

    if "," in s:
        values = [v.strip() for v in s.split(",") if v.strip()]
        if not values:
            raise ValueError(f"Invalid mass list syntax: '{selector}'.")
        points = sorted({float(v) for v in values})
        return {
            "mode": "list",
            "points": points,
        }

    return {
        "mode": "list",
        "points": [float(s)],
    }


def mass_is_selected(mass, selector):
    """Return True if mass passes the optional selector."""
    if not selector:
        return True

    if selector["mode"] == "range":
        return selector["min"] <= mass <= selector["max"]

    eps = 1e-6
    return any(abs(mass - p) < eps for p in selector["points"])


def collect_points(
    folder_tag: str,
    fit_tag: str,
    era: str,
    input_template: str,
    r_range: tuple[int, int],
    regions: list[str] = REGIONS,
    mass_selector=None,
    card_tag: str = "",
) -> list[tuple[str, str, tuple[int, int]]]:
    points = []
    input_name = input_name_for_era(input_template, era)
    for region in regions:
        folder = cards_folder(folder_tag, fit_tag, region, "", tag=card_tag)
        if not os.path.isdir(folder):
            continue
        for mass_folder in os.listdir(folder):
            if not mass_folder.replace(".", "").isdigit():
                continue
            if mass_selector and not mass_is_selected(float(mass_folder), mass_selector):
                continue
            root_path = os.path.join(folder, mass_folder, input_name)
            if os.path.isfile(root_path):
                points.append((region, mass_folder, r_range))
    points.sort(key=lambda x: (x[0], float(x[1])))
    return points


def extract_expected_limit(file_path: str):
    """Extract expected median limit (quantile 0.5) from a combine limit ROOT file."""
    if not (os.path.isfile(file_path) and os.path.getsize(file_path) > 500):
        return None
    try:
        f = ROOT.TFile.Open(file_path, "READ")
        if not f or f.IsZombie():
            return None
        t = f.Get("limit")
        if not t:
            f.Close()
            return None
        exp_50 = None
        for entry in t:
            if abs(entry.quantileExpected - 0.5) < 1e-3:
                exp_50 = float(entry.limit)
                break
        f.Close()
        return exp_50
    except Exception:
        return None


def resolve_overlapping_points(
    points: list[tuple[str, str, tuple[int, int]]],
    folder_tag: str,
    fit_tag: str,
    era: str,
    category: str = "inclusive",
    file_tag: str = "",
    card_tag: str = "",
) -> list[tuple[str, str, tuple[int, int]]]:
    """
    Resolve mass points present in multiple regions by picking the region
    with the best (minimum) expected limit from AsymptoticLimits (or HybridNew).
    """
    by_mass: dict[str, list[tuple[str, str, tuple[int, int]]]] = {}
    for pt in points:
        reg, mass, r_rng = pt
        by_mass.setdefault(mass, []).append(pt)

    resolved: list[tuple[str, str, tuple[int, int]]] = []

    for mass, pts in by_mass.items():
        if len(pts) == 1:
            resolved.append(pts[0])
            continue

        region_limits: dict[str, float] = {}
        for reg, m, r_rng in pts:
            folder = cards_folder(folder_tag, fit_tag, reg, m, tag=card_tag)

            cands = []
            for mth in ["AsymptoticLimits", "HybridNew"]:
                cands.append(f"higgsCombine_{category}_{era}{file_tag}.{mth}.mH120.root")
                if file_tag:
                    cands.append(f"higgsCombine_{category}_{era}.{mth}.mH120.root")
                if era != "allYears":
                    cands.append(f"higgsCombine_{category}_allYears{file_tag}.{mth}.mH120.root")
                    if file_tag:
                        cands.append(f"higgsCombine_{category}_allYears.{mth}.mH120.root")

            for cand in cands:
                cpath = os.path.join(folder, cand)
                val = extract_expected_limit(cpath)
                if val is not None:
                    region_limits[reg] = val
                    break

        if not region_limits:
            print(
                f"[{era}] Warning: Overlap at M={mass} found in {[p[0] for p in pts]}, "
                f"but no valid limit files found. Keeping default: {pts[0][0]}"
            )
            resolved.append(pts[0])
        elif len(region_limits) < len(pts):
            best_reg = min(region_limits, key=region_limits.get)
            missing = [p[0] for p in pts if p[0] not in region_limits]
            print(
                f"[{era}] Overlap at M={mass}: partial limits found ({region_limits}, missing in {missing}). "
                f"Selected {best_reg} (expected limit = {region_limits[best_reg]:.4f})."
            )
            chosen_pt = next(p for p in pts if p[0] == best_reg)
            resolved.append(chosen_pt)
        else:
            best_reg = min(region_limits, key=region_limits.get)
            summary_str = ", ".join(f"{r}: {v:.4f}" for r, v in sorted(region_limits.items()))
            print(f"[{era}] Overlap at M={mass}: resolved to {best_reg} ({summary_str}).")
            chosen_pt = next(p for p in pts if p[0] == best_reg)
            resolved.append(chosen_pt)

    resolved.sort(key=lambda x: (x[0], float(x[1])))
    return resolved

def _run_point(
    folder_tag: str,
    fit_tag: str,
    era: str,
    input_template: str,
    mode: str,
    expect_signal: float,
    region: str,
    mass: str,
    r_range: tuple[int, int],
    combine_tag: str,
    with_pvalue: bool = True,
    signed: bool = False,
    verbosity: int = 1,
    caching: bool = True,
    card_tag: str = "",
) -> str:
    folder = cards_folder(folder_tag, fit_tag, region, mass, tag=card_tag)
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"Folder does not exist: {folder}")

    output_root = os.path.join(folder, f"higgsCombine.{combine_tag}.Significance.mH120.root")
    if caching and os.path.isfile(output_root) and os.path.getsize(output_root) > 500:
        return "cached"

    input_name = input_name_for_era(input_template, era)
    r_min_val = min(r_range[0], -50) if signed else r_range[0]

    # r_min_val = -1 * get_mass_rmin_rmax(float(mass))[1] if signed else 0

    base_args = [
        "combine", "-M", "Significance",
        "-d", input_name,
        "--redefineSignalPOIs", "r",
        "--rMin", str(-1 * get_mass_rmin_rmax(float(mass))[1]), "--rMax", str(get_mass_rmin_rmax(float(mass))[1]),
        # "--rMin", f"{r_min_val}", "--rMax", f"{r_range[1]}",
        # "--cminDefaultMinimizerTolerance", "0.0001",  # needed for Asimov; variations are too small
        "-n", f".{combine_tag}", 
        "-v", str(verbosity),
        *COMMON_EXTRA_ARGS,
    ]

    ### NOTE!!! TEMPORARY. CURRENT BINNING TOO LARGE FOR (varied) SIGMA
    if float(mass) > 0.3 and float(mass) < 0.7:
        base_args.extend(["--freezeParameters", ",".join([f"CMS_EXO25020_signalModelSigmaNuisance_{era}" for era in ["2022", "2022EE", "2023", "2023BPix"]])])

    if with_pvalue:
        base_args.append("--pvalue")

    if signed:
        base_args.extend(["--uncapped", "1"])

    if mode == "toys":
        base_args.extend(["-t", "-1", "--expectSignal", f"{expect_signal}"])

    log_path = os.path.join(folder, f"significance_{combine_tag}.log")
    try:
        with open(log_path, "w") as f:
            f.write(f">>> [{folder}] {cmd_to_string(base_args)}\n\n")
            f.flush()
            subprocess.run(
                base_args,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=True,
                cwd=folder,
            )
        trim_file_to_head_tail(log_path)
    except subprocess.CalledProcessError as e:
        trim_file_to_head_tail(log_path)
        raise RuntimeError(f"Combine Significance failed for {region} M{mass} ({era}); see {log_path}") from e

    return "done"


def _run_hybrid_toy_chunk(chunk_job: dict) -> tuple[bool, str, str, str]:
    """Run a single toy generation chunk for HybridNew significance."""
    folder = chunk_job["folder"]
    input_name = chunk_job["input_name"]
    combine_tag = chunk_job["combine_tag"]
    chunk_idx = chunk_job["chunk_idx"]
    chunk_toys = chunk_job["chunk_toys"]
    iterations = chunk_job["iterations"]
    seed = chunk_job["seed"]
    r_range = chunk_job["r_range"]
    mode = chunk_job["mode"]
    expect_signal = chunk_job["expect_signal"]
    verbosity = chunk_job["verbosity"]
    caching = chunk_job["caching"]
    region = chunk_job["region"]
    mass = chunk_job["mass"]

    chunk_name = f".{combine_tag}_chunk{chunk_idx}"
    output_root = os.path.join(folder, f"higgsCombine{chunk_name}.HybridNew.mH120.{seed}.root")
    log_path = os.path.join(folder, f"hybridNew_{combine_tag}_chunk{chunk_idx}.log")

    if caching and os.path.isfile(output_root) and os.path.getsize(output_root) > 500:
        return True, "cached", f"{region} M{mass} chunk {chunk_idx}", output_root

    cmd = [
        "combine", "-M", "HybridNew",
        "-d", input_name,
        "--LHCmode", "LHC-significance",
        "--saveToys",
        "--fullBToys",
        "--saveHybridResult",
        "-T", str(chunk_toys),
        "-i", str(iterations),
        "-s", str(seed),
        "-n", chunk_name,
        "--redefineSignalPOIs", "r",
        "--rMin", str(r_range[0]), "--rMax", str(r_range[1]),
        "-v", str(verbosity),
        *COMMON_EXTRA_ARGS,
    ]
    if mode == "toys":
        cmd.extend(["--expectSignal", str(expect_signal)])

    try:
        with open(log_path, "w") as f:
            f.write(f">>> [{folder}] {cmd_to_string(cmd)}\n\n")
            f.flush()
            subprocess.run(
                cmd,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=True,
                cwd=folder,
            )
        trim_file_to_head_tail(log_path)
        if not os.path.isfile(output_root) or os.path.getsize(output_root) <= 500:
            return False, "missing_output", f"{region} M{mass} chunk {chunk_idx}", log_path
        return True, "done", f"{region} M{mass} chunk {chunk_idx}", output_root
    except subprocess.CalledProcessError as e:
        trim_file_to_head_tail(log_path)
        return False, f"error: {e}", f"{region} M{mass} chunk {chunk_idx}", log_path
    except Exception as e:
        trim_file_to_head_tail(log_path)
        return False, f"exception: {e}", f"{region} M{mass} chunk {chunk_idx}", log_path


def _evaluate_hybrid_point(eval_job: dict) -> tuple[bool, str, str, str]:
    """Merge toy chunks and compute final p-value/significance with HybridNew."""
    folder = eval_job["folder"]
    input_name = eval_job["input_name"]
    combine_tag = eval_job["combine_tag"]
    chunk_files = eval_job["chunk_files"]
    r_range = eval_job["r_range"]
    mode = eval_job["mode"]
    with_pvalue = eval_job["with_pvalue"]
    verbosity = eval_job["verbosity"]
    caching = eval_job["caching"]
    region = eval_job["region"]
    mass = eval_job["mass"]
    era = eval_job["era"]

    final_root = os.path.join(folder, f"higgsCombine.{combine_tag}.HybridNew.mH120.root")
    if caching and os.path.isfile(final_root) and os.path.getsize(final_root) > 500:
        return True, "cached", region, mass

    # Merge toy chunk files into a single ROOT file with hadd
    merged_toys = os.path.join(folder, f"higgsCombine.{combine_tag}.toys_merged.root")
    need_merge = True
    if caching and os.path.isfile(merged_toys) and os.path.getsize(merged_toys) > 500:
        need_merge = False

    if need_merge:
        missing = [f for f in chunk_files if not (os.path.isfile(f) and os.path.getsize(f) > 500)]
        if missing:
            return False, f"Missing {len(missing)} toy chunk files", region, mass
        hadd_cmd = ["hadd", "-f", os.path.basename(merged_toys)] + [os.path.basename(f) for f in chunk_files]
        try:
            subprocess.run(hadd_cmd, check=True, capture_output=True, cwd=folder)
        except subprocess.CalledProcessError as e:
            return False, f"hadd failed: {e}", region, mass

    eval_cmd = [
        "combine", "-M", "HybridNew",
        "-d", input_name,
        "--LHCmode", "LHC-significance",
        "--readHybridResult",
        f"--toysFile={os.path.basename(merged_toys)}",
        "-n", f".{combine_tag}",
        "--redefineSignalPOIs", "r",
        "--rMin", str(r_range[0]), "--rMax", str(r_range[1]),
        "-v", str(verbosity),
        *COMMON_EXTRA_ARGS,
    ]
    if with_pvalue:
        eval_cmd.append("--pvalue")
    if mode == "toys":
        eval_cmd.extend(["--expectedFromGrid", "0.5"])

    log_path = os.path.join(folder, f"significance_{combine_tag}.log")
    try:
        with open(log_path, "w") as f:
            f.write(f">>> [{folder}] {cmd_to_string(eval_cmd)}\n\n")
            f.flush()
            subprocess.run(
                eval_cmd,
                stdout=f,
                stderr=subprocess.STDOUT,
                check=True,
                cwd=folder,
            )
        trim_file_to_head_tail(log_path)
        if not os.path.isfile(final_root) or os.path.getsize(final_root) <= 500:
            return False, f"Output file missing or empty after combine: {final_root}", region, mass
        return True, "done", region, mass
    except subprocess.CalledProcessError as e:
        trim_file_to_head_tail(log_path)
        return False, f"Combine HybridNew read failed: {e}; see {log_path}", region, mass

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run combine p-value scan in parallel.")
    parser.add_argument(
        "-v",
        "--verbosity",
        type=int,
        default=1,
        help="Combine verbosity level (default: 1).",
    )
    parser.add_argument(
        "--nproc",
        type=int,
        default=os.cpu_count() or 1,
        help="Number of parallel jobs (default: cpu count).",
    )
    parser.add_argument(
        "--folder-tag",
        default="260602",
        help="Folder tag under sensitivity outputs (default: 260602).",
    )
    parser.add_argument(
        "--fit-tag",
        default="allCorrections",
        help="Fit tag used in cards/output paths (default: allCorrections).",
    )
    parser.add_argument(
        "--eras",
        nargs="+",
        default=DEFAULT_ERAS,
        help="Eras to process (default: allYears 2022 2022EE 2023 2023BPix).",
    )
    parser.add_argument(
        "--regions",
        nargs="+",
        default=[],
        choices=REGIONS,
        help="One or more regions to process (default: all regions).",
    )
    parser.add_argument(
        "--region",
        dest="regions",
        action="append",
        help="Deprecated: use --regions instead.",
    )
    parser.add_argument(
        "--input-name-template",
        default="Xee_ee_4_{era}.root",
        help="Input workspace name template (default: Xee_ee_4_{era}.root).",
    )
    parser.add_argument(
        "--r-min",
        type=int,
        default=-50,
        help="Minimum r value (default: -50).",
    )
    parser.add_argument(
        "--r-max",
        type=int,
        default=50,
        help="Maximum r value (default: 50).",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--observed",
        action="store_true",
        help="Run observed p-values (default).",
    )
    mode_group.add_argument(
        "--toys",
        action="store_true",
        help="Run Asimov toys and compute expected p-values.",
    )
    parser.add_argument(
        "--expect-signal",
        type=float,
        default=0.0,
        help="Injected signal strength for toys (default: 0.0).",
    )
    parser.add_argument(
        "--HybridNew",
        action="store_true",
        dest="hybrid_new",
        help="Use HybridNew method with toys instead of standard Significance asymptotic calculation.",
    )
    parser.add_argument(
        "--num-toys",
        "--numToys",
        "-T",
        type=int,
        default=5000,
        dest="num_toys",
        help="Number of toys to throw for HybridNew (default: 5000).",
    )
    parser.add_argument(
        "--toys-per-job",
        "--toysPerJob",
        type=int,
        default=500,
        dest="toys_per_job",
        help="Number of toys per parallel chunk job for HybridNew (default: 500).",
    )
    parser.add_argument(
        "-i",
        "--iterations",
        type=int,
        default=1,
        help="Number of iterations for HybridNew toy extraction (default: 1).",
    )
    parser.add_argument(
        "-s",
        "--seed",
        type=int,
        default=123456,
        help="Base random seed for HybridNew toy generation (default: 123456).",
    )
    parser.add_argument(
        "--tag",
        "--card-tag",
        "--card_tag",
        default="",
        help="Card folder tag suffix (e.g. envelope_allCorrections_binned). If not set, defaults to envelope_{fit_tag}_binned.",
    )
    parser.add_argument(
        "--file-tag",
        "--file_tag",
        "--fit-tag-file",
        default="",
        help="Optional fit tag to append to combine output filenames (e.g. region1, 5sigmaWindow).",
    )
    parser.add_argument(
        "--significance",
        action="store_true",
        help="Run significance scan (without --pvalue). Outputs significance values instead of p-values.",
    )
    parser.add_argument(
        "--plot-type",
        "--plot_type",
        choices=["pvalue", "significance", "both"],
        default="pvalue",
        help="Type of plot to generate: 'pvalue' (default), 'significance', or 'both'.",
    )
    parser.add_argument(
        "--max-sigma",
        "--max_sigma",
        type=float,
        default=5.0,
        help="Maximum sigma threshold for plotting/harvesting (default: 5.0). Outliers beyond this are ignored.",
    )
    parser.add_argument(
        "--no-plot",
        action="store_true",
        help="Skip plotting step.",
    )
    parser.add_argument(
        "--plot",
        "--force-plot",
        "--force_plot",
        action="store_true",
        help="Force harvesting, pickling, and plotting even when a mass selector is specified.",
    )
    parser.add_argument(
        "--plot-only",
        "--plot_only",
        action="store_true",
        help="Only harvest and generate plots, skipping combine runs.",
    )
    parser.add_argument(
        "--no-caching",
        "--no_caching",
        action="store_false",
        dest="caching",
        help="Disable caching (re-run combine even if output root file exists).",
    )
    parser.add_argument(
        "--plot-tag",
        "--plot_tag",
        default=None,
        help="Optional custom tag suffix for output pickle and plot filenames.",
    )
    parser.add_argument(
        "--mass-select",
        "--mass_select",
        "--mass_selector",
        default="",
        dest="mass_select",
        help=(
            "Optional mass selector: 'min:max' for range, or 'm1,m2,m3' for explicit points "
            "(single value 'm' is also accepted). Only selected masses are run. "
            "When specified, harvesting/plotting is skipped by default (use --plot or --plot_only to enable)."
        ),
    )
    parser.add_argument(
        "--resolve-overlap",
        "--resolve_overlap",
        action="store_true",
        default=False,
        dest="resolve_overlap",
        help="Resolve overlapping mass points between regions using the best (lowest) expected limit.",
    )
    parser.add_argument(
        "--limits-category",
        "--limits_category",
        default="inclusive",
        help="Category used in asymptotic limits filenames for resolving overlaps (default: inclusive).",
    )
    parser.add_argument(
        "--limits-tag",
        "--limits_tag",
        default=None,
        help="Optional file tag used in asymptotic limits filenames for resolving overlaps (default: same as --file-tag).",
    )
    parser.add_argument(
        "--limits-folder-tag",
        "--limits_folder_tag",
        default=None,
        help="Optional folder tag for asymptotic limits if different from --folder-tag.",
    )
    parser.add_argument(
        "--limits-fit-tag",
        "--limits_fit_tag",
        default=None,
        help="Optional fit tag for asymptotic limits if different from --fit-tag.",
    )
    parser.add_argument(
        "--signed",
        action="store_true",
        default=False,
        help="Run signed/uncapped significance (passes --uncapped 1 to combine, reporting negative values for deficits).",
    )
    parser.add_argument(
        "--sliding_window",
        "--sliding-window",
        action="store_true",
        default=False,
        dest="sliding_window",
        help="Enable sliding-window mode: mask CRs in plots and prevent connecting lines across CR gaps or missing points.",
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


def compute_tag_suffix(custom_tag=None, mass_selector=None) -> str:
    if custom_tag is not None:
        return f"_{custom_tag}" if custom_tag else ""
    if mass_selector is not None:
        if mass_selector["mode"] == "range":
            return f"_{mass_selector['min']}to{mass_selector['max']}"
        elif mass_selector["mode"] == "list":
            pts = mass_selector["points"]
            if len(pts) <= 3:
                return f"_{'_'.join(str(p) for p in pts)}"
            else:
                return f"_{pts[0]}to{pts[-1]}"
    return ""


def extract_limit_from_file(infile: str, is_pvalue: bool = None):
    """Read 'limit' branch from root file and return (pval, sig, err_msg)."""
    root_file = ROOT.TFile.Open(infile)
    if not root_file or root_file.IsZombie():
        return None, None, f"Could not open root file {infile}"
    tree = root_file.Get("limit")
    if tree is None or tree.GetEntries() == 0:
        root_file.Close()
        return None, None, f"'limit' tree not found or empty in {infile}"
    tree.GetEntry(0)
    val = float(tree.limit)
    root_file.Close()

    # Determine whether val represents significance or p-value
    if is_pvalue is None:
        fname = os.path.basename(infile)
        tag = (
            fname.replace("higgsCombine.", "")
            .replace(".Significance.mH120.root", "")
            .replace(".HybridNew.mH120.root", "")
        )
        if "_significance" in tag.lower():
            is_pvalue = False
        elif "pvalue" in tag.lower():
            is_pvalue = True
        else:
            is_pvalue = (0.0 <= val <= 1.0)

    if is_pvalue:
        pval = val
        if pval <= 0.0:
            sig = float("inf")
        elif pval >= 1.0:
            sig = float("-inf")
        else:
            sig = float(ROOT.Math.normal_quantile_c(pval, 1.0))
    else:
        sig = val
        pval = float(ROOT.Math.normal_cdf_c(sig))

    return pval, sig, None


def harvest_and_plot(
    points: list[tuple[str, str, tuple[int, int]]],
    folder_tag: str,
    fit_tag: str,
    combine_tag: str,
    mode_tag: str,
    era: str,
    region_suffix: str,
    output_dir: Path,
    plot_type: str = "pvalue",
    tag_suffix: str = "",
    no_plot: bool = False,
    card_tag: str = "",
    file_tag: str = "",
    hybrid_new: bool = False,
    signed: bool = False,
    max_sigma: float = 5.0,
    with_pvalue: bool = True,
    sliding_window: bool = False,
    unmask_cr: Optional[list[str]] = None,
    regions_config: Optional[str] = None,
) -> None:
    pvalues = []
    significances = []
    masses = []

    for region, mass, _ in points:
        folder = cards_folder(folder_tag, fit_tag, region, mass, tag=card_tag)

        # Build candidate file list in priority order
        cand_names = []
        methods = ["HybridNew", "Significance"] if hybrid_new else ["Significance", "HybridNew"]
        for m in methods:
            cand_names.append(f"higgsCombine.{combine_tag}.{m}.mH120.root")

            # If combine_tag was significance or pvalue, check the counterpart as fallback
            if "significance" in combine_tag:
                pvalue_tag = combine_tag.replace("_significance", "")
                cand_names.append(f"higgsCombine.{pvalue_tag}.{m}.mH120.root")
            else:
                sig_tag = combine_tag.replace(f"_{era}", f"_significance_{era}")
                cand_names.append(f"higgsCombine.{sig_tag}.{m}.mH120.root")

            # If file_tag was given, also try base mode_tag variants
            if file_tag:
                cand_names.extend([
                    f"higgsCombine.{mode_tag}_{era}.{m}.mH120.root",
                    f"higgsCombine.{mode_tag}_significance_{era}.{m}.mH120.root",
                ])

            # Legacy fallbacks without era tag
            cand_names.extend([
                f"higgsCombine.{mode_tag}.{m}.mH120.root",
                f"higgsCombine.{mode_tag}_significance.{m}.mH120.root",
            ])

        found_file = None
        for cname in cand_names:
            cpath = os.path.join(folder, cname)
            if os.path.isfile(cpath) and os.path.getsize(cpath) > 0:
                found_file = cpath
                break

        if not found_file:
            print(f"Warning: output file not found for region {region}, mass {mass} in {folder}")
            continue

        fname_base = os.path.basename(found_file)
        c_tag = (
            fname_base.replace("higgsCombine.", "")
            .replace(".Significance.mH120.root", "")
            .replace(".HybridNew.mH120.root", "")
        )
        if "_significance" in c_tag.lower():
            file_is_pvalue = False
        elif "pvalue" in c_tag.lower():
            file_is_pvalue = True
        else:
            file_is_pvalue = with_pvalue

        pval, sig, err = extract_limit_from_file(found_file, is_pvalue=file_is_pvalue)
        if err is not None:
            print(f"Warning: {err}")
            continue

        pvalues.append(pval)
        significances.append(sig)
        masses.append(float(mass))

    if not masses:
        print(f"[{era}] No valid output points found to harvest.")
        return

    # Sort arrays by mass
    sort_order = np.argsort(masses)
    masses = np.array(masses)[sort_order]
    pvalues = np.array(pvalues)[sort_order]
    significances = np.array(significances)[sort_order]

    print(f"P-values ({era}): {pvalues}")
    print(f"Significances ({era}): {significances}")

    plot_tag = f"{mode_tag}_{era}{region_suffix}{tag_suffix}"

    # Save pickle containing both p-values and significances
    pvalues_pickle = output_dir / f"pvalues_{plot_tag}.pkl"
    with open(pvalues_pickle, "wb") as f:
        pickle.dump({"masses": masses, "pvalues": pvalues, "significances": significances}, f)
    print(f"Saved p-values, significances and masses to {pvalues_pickle}")

    # Also save significances pickle for compatibility
    sig_pickle = output_dir / f"significances_{plot_tag}.pkl"
    with open(sig_pickle, "wb") as f:
        pickle.dump({"masses": masses, "pvalues": pvalues, "significances": significances}, f)

    if not no_plot:
        plot_script = Path(__file__).resolve().parent / "utilities" / "plot_pvalue_scan.py"

        if signed:
            types_to_plot = ["significance"]
        elif plot_type == "pvalue":
            types_to_plot = ["pvalue"]
        elif plot_type == "significance":
            types_to_plot = ["significance"]
        else:
            types_to_plot = ["pvalue", "significance"]

        for ptype in types_to_plot:
            plot_cmd = [
                sys.executable,
                str(plot_script),
                "--input-pkl",
                str(pvalues_pickle),
                "--outfolder",
                str(output_dir),
                "--out-tag",
                plot_tag,
                "--lumi",
                str(lumis.get(era, 6.8)),
                "--plot-type",
                ptype,
                "--max-sigma",
                str(max_sigma),
            ]
            if signed:
                plot_cmd.append("--signed")
            if sliding_window:
                plot_cmd.append("--sliding_window")
                if regions_config:
                    plot_cmd.extend(["--regions_config", regions_config])
                if unmask_cr is not None:
                    plot_cmd.extend(["--unmask_cr"] + unmask_cr)
            run_command(plot_cmd, cwd=str(Path(__file__).resolve().parent))


def main() -> None:
    args = _parse_args()
    mode = "toys" if args.toys else "observed"
    if mode == "observed" and args.expect_signal not in (0.0, -0.0):
        raise ValueError("--expect-signal is only supported with --toys")

    try:
        mass_selector = parse_mass_selector(args.mass_select)
    except ValueError as e:
        print(f"ERROR: {e}")
        return

    if isinstance(args.regions, list) and len(args.regions) == 1 and args.regions[0] in REGIONS:
        regions = args.regions
    elif args.regions:
        regions = [r for r in args.regions if r in REGIONS]
    else:
        regions = list(REGIONS)

    region_suffix = ""
    if set(regions) != set(REGIONS):
        region_suffix = f"_{'_'.join(regions)}"

    tag_suffix = compute_tag_suffix(args.plot_tag, mass_selector)

    # Harmonize active tag and fit_tag
    active_tag = args.tag
    active_fit_tag = args.fit_tag
    if not active_tag and active_fit_tag:
        active_tag = active_fit_tag
    elif not active_fit_tag and active_tag:
        active_fit_tag = active_tag
    elif active_tag and active_fit_tag == "allCorrections" and active_tag != "allCorrections":
        active_fit_tag = active_tag

    output_dir = outfolder(args.folder_tag, active_fit_tag, tag=active_tag)
    os.makedirs(output_dir, exist_ok=True)
    if args.nproc < 1:
        raise ValueError("--nproc must be >= 1")

    with_pvalue = False if args.signed else (not args.significance)
    r_range = (args.r_min, args.r_max)

    for era in args.eras:
        points = collect_points(
            args.folder_tag,
            active_fit_tag,
            era,
            args.input_name_template,
            r_range,
            regions=regions,
            mass_selector=mass_selector,
            card_tag=active_tag,
        )
        calc_label = "signed significance" if args.signed else ("significance" if args.significance else "pvalue")
        print(f"[{era}] Found {len(points)} mass points to compute ({calc_label}).")
        if not points:
            continue

        if args.resolve_overlap:
            lim_folder = args.limits_folder_tag or args.folder_tag
            lim_fit = args.limits_fit_tag or active_fit_tag
            lim_tag = args.limits_tag if args.limits_tag is not None else args.file_tag
            points = resolve_overlapping_points(
                points=points,
                folder_tag=lim_folder,
                fit_tag=lim_fit,
                era=era,
                category=args.limits_category,
                file_tag=lim_tag,
                card_tag=active_tag,
            )
            print(f"[{era}] After resolving overlaps: {len(points)} unique mass points to process.")

        mode_tag = build_mode_tag(mode, args.expect_signal, file_tag=args.file_tag)
        if args.signed:
            mode_tag = f"{mode_tag}_signed"
        # Tag format: e.g. observed_2022 or observed_significance_2022
        if args.significance or args.signed:
            combine_tag = f"{mode_tag}_significance_{era}"
        else:
            combine_tag = f"{mode_tag}_{era}"

        if args.plot_only:
            print(f"[{era}] Plot-only mode: skipping combine execution.")
        elif args.hybrid_new:
            # 1. Identify which mass points are already fully cached
            uncached_points = []
            cached_count = 0
            for region, mass, r_range in points:
                folder = cards_folder(args.folder_tag, active_fit_tag, region, mass, tag=active_tag)
                final_root = os.path.join(folder, f"higgsCombine.{combine_tag}.HybridNew.mH120.root")
                if args.caching and os.path.isfile(final_root) and os.path.getsize(final_root) > 500:
                    cached_count += 1
                else:
                    uncached_points.append((region, mass, r_range))

            if cached_count > 0:
                print(f"[{era}] {cached_count}/{len(points)} mass points already cached.")

            if uncached_points:
                # 2. Build toy chunk jobs for all uncached points
                toys_per_job = min(args.toys_per_job, args.num_toys)
                n_chunks = max(1, (args.num_toys + toys_per_job - 1) // toys_per_job)

                chunk_jobs = []
                eval_jobs = []

                for region, mass, r_range in uncached_points:
                    folder = cards_folder(args.folder_tag, active_fit_tag, region, mass, tag=active_tag)
                    input_name = input_name_for_era(args.input_name_template, era)
                    point_chunk_files = []

                    for chunk_idx in range(n_chunks):
                        chunk_toys = min(toys_per_job, args.num_toys - chunk_idx * toys_per_job)
                        seed = (args.seed + chunk_idx * 7919 + int(round(float(mass) * 100)) * 31 + abs(hash(region)) % 1000) % 2000000000 + 1
                        chunk_name = f".{combine_tag}_chunk{chunk_idx}"
                        chunk_root = os.path.join(folder, f"higgsCombine{chunk_name}.HybridNew.mH120.{seed}.root")
                        point_chunk_files.append(chunk_root)

                        chunk_jobs.append({
                            "folder": folder,
                            "input_name": input_name,
                            "combine_tag": combine_tag,
                            "chunk_idx": chunk_idx,
                            "chunk_toys": chunk_toys,
                            "iterations": args.iterations,
                            "seed": seed,
                            "r_range": r_range,
                            "mode": mode,
                            "expect_signal": args.expect_signal,
                            "verbosity": args.verbosity,
                            "caching": args.caching,
                            "region": region,
                            "mass": mass,
                            "signed": args.signed,
                        })

                    eval_jobs.append({
                        "folder": folder,
                        "input_name": input_name,
                        "combine_tag": combine_tag,
                        "chunk_files": point_chunk_files,
                        "r_range": r_range,
                        "mode": mode,
                        "with_pvalue": with_pvalue,
                        "verbosity": args.verbosity,
                        "caching": args.caching,
                        "region": region,
                        "mass": mass,
                        "era": era,
                        "signed": args.signed,
                    })

                # 3. Run all toy chunks in parallel across all available workers
                print(
                    f"[{era}] Launching {len(chunk_jobs)} HybridNew toy chunk jobs ({args.num_toys} toys/point, "
                    f"{n_chunks} chunks/point) on {args.nproc} workers..."
                )
                chunk_completed = 0
                chunk_cached = 0
                chunk_failed = 0
                with ThreadPoolExecutor(max_workers=args.nproc) as executor:
                    futures = {executor.submit(_run_hybrid_toy_chunk, job): job for job in chunk_jobs}
                    for future in as_completed(futures):
                        chunk_completed += 1
                        ok, status, desc, log_or_out = future.result()
                        if ok:
                            if status == "cached":
                                chunk_cached += 1
                        else:
                            chunk_failed += 1
                            print(f"FAILED chunk: {desc} -> {status}")
                        if chunk_completed % 25 == 0 or chunk_completed == len(chunk_jobs):
                            print(
                                f"Progress (toys): {chunk_completed}/{len(chunk_jobs)} chunks processed "
                                f"({chunk_cached} cached, {chunk_failed} failed)",
                                flush=True,
                            )

                # 4. Merge chunks with hadd and evaluate with combine --readHybridResult
                print(f"[{era}] Merging toys and evaluating HybridNew significance for {len(eval_jobs)} points...", flush=True)
                eval_completed = 0
                with ThreadPoolExecutor(max_workers=min(16, args.nproc)) as executor:
                    futures = {executor.submit(_evaluate_hybrid_point, job): job for job in eval_jobs}
                    for future in as_completed(futures):
                        eval_completed += 1
                        ok, status, region, mass = future.result()
                        status_str = "Cached" if status == "cached" else ("Done" if ok else f"FAILED: {status}")
                        print(f"[{eval_completed}/{len(eval_jobs)}] {status_str}: {region} M{mass}", flush=True)
        else:
            print(f"Launching {len(points)} jobs on {args.nproc} workers (caching={'ON' if args.caching else 'OFF'})...")

            completed = 0
            with ThreadPoolExecutor(max_workers=args.nproc) as executor:
                futures = {
                    executor.submit(
                        _run_point,
                        args.folder_tag,
                        active_fit_tag,
                        era,
                        args.input_name_template,
                        mode,
                        args.expect_signal,
                        region,
                        mass,
                        r_range,
                        combine_tag,
                        with_pvalue=with_pvalue,
                        signed=args.signed,
                        verbosity=args.verbosity,
                        caching=args.caching,
                        card_tag=active_tag,
                    ): (region, mass)
                    for region, mass, r_range in points
                }
                for future in as_completed(futures):
                    region, mass = futures[future]
                    completed += 1
                    try:
                        res = future.result()
                        status_str = "Cached" if res == "cached" else "Done"
                        print(f"[{completed}/{len(points)}] {status_str}: {region} M{mass}")
                    except Exception as e:
                        print(f"[{completed}/{len(points)}] FAILED: {region} M{mass} -> {e}")

        # Harvesting and plotting
        if mass_selector is not None and not (args.plot or args.plot_only):
            print(
                f"[{era}] Mass selection specified ({args.mass_select}); "
                "skipping harvest, pickle generation, and plotting (use --plot or --plot_only to enable)."
            )
            continue

        harvest_and_plot(
            points=points,
            folder_tag=args.folder_tag,
            fit_tag=active_fit_tag,
            combine_tag=combine_tag,
            mode_tag=mode_tag,
            era=era,
            region_suffix=region_suffix,
            output_dir=output_dir,
            plot_type=args.plot_type,
            tag_suffix=tag_suffix,
            no_plot=args.no_plot,
            card_tag=active_tag,
            file_tag=args.file_tag,
            hybrid_new=args.hybrid_new,
            signed=args.signed,
            max_sigma=args.max_sigma,
            with_pvalue=with_pvalue,
            sliding_window=args.sliding_window,
            unmask_cr=args.unmask_cr,
            regions_config=args.regions_config,
        )

if __name__ == "__main__":
    main()
