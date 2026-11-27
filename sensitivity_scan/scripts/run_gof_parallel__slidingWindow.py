#!/usr/bin/env python3
"""
Parallel GoodnessOfFit Execution for Sliding Window Analyses.

Performs GoodnessOfFit (saturated model) where:
  - The model fit is performed over ALL channels (SR + CRs) simultaneously,
    ensuring background and resonant parameters are constrained by the full window.
  - The test statistic evaluation is evaluated ONLY over the Signal Region (SR)
    by masking the Control Region (CR) channels during evaluation via:
    --setParametersForFit mask_<CR>=0,mask_<SR>=0
    --setParametersForEval mask_<CR>=1,mask_<SR>=0
"""

import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import uproot

# Import central region definitions if available
try:
    from utilities.region_definitions import get_mass_range as central_get_mass_range
except ImportError:
    try:
        from scripts.utilities.region_definitions import get_mass_range as central_get_mass_range
    except ImportError:
        central_get_mass_range = None


# ============================================================================
# Utilities and Helper Functions
# ============================================================================

def decode_output(out) -> str:
    """Ensure output is always a decoded string with real newlines."""
    if out is None:
        return ""
    if isinstance(out, bytes):
        return out.decode("utf-8", errors="replace")
    return str(out)


def get_category_label(cat_name):
    mapping = {
        "etaHigh": "etap0p6",
        "etaLow": "etam0p6",
        "dRHigh": "dRp0p3",
        "dRLow": "dRm0p3",
        "inclusive": "inclusive",
    }
    return mapping.get(cat_name, "unknown")


def get_category_name(cat_id):
    mapping = {
        0: "etaHigh",
        1: "etaLow",
        2: "dRHigh",
        3: "dRLow",
        4: "inclusive",
    }
    return mapping.get(cat_id, "unknown")


def get_all_category_ids(category_type):
    if category_type == "eta":
        return [0, 1]
    if category_type == "dR":
        return [2, 3]
    if category_type == "inclusive":
        return [4]
    return []


def get_mass_range(region: str, regions_config: Optional[str] = None) -> Dict[str, float]:
    """Get mass range bounds for a region using region_definitions or fallback."""
    if central_get_mass_range is not None:
        try:
            mr = central_get_mass_range(region, regions_config)
            if mr:
                return mr
        except Exception:
            pass

    fallback_ranges = {
        "region0": {"min": 0.3, "min_limit": 0.3, "max": 2.25, "max_limit": 2.25},
        "region1": {"min": 2.25, "min_limit": 2.25, "max": 6.45, "max_limit": 6.45},
        "region2": {"min": 6.45, "min_limit": 6.45, "max": 10.5, "max_limit": 10.5},
    }
    return fallback_ranges.get(region, {"min": 0.3, "min_limit": 0.3, "max": 15.0, "max_limit": 15.0})


def get_mass_rmin_rmax(mass):
    boundaries = {0 : (0, 50), 1.25: (0,500), 2.0 : (0, 100), 3.0 : (0, 1000), 3.2 : (0, 100), 4.0 : (0, 10), 7.5: (0, 100), 9.0: (0, 2000)}

    for threshold, (rmin, rmax) in sorted(boundaries.items()):
        if mass >= threshold:
            return (-rmax, rmax)

def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


LOG_MAX_BYTES = 500 * 1024
LOG_HEAD_LINES = 10


def write_log_with_head_tail(path, text, max_bytes=LOG_MAX_BYTES, head_lines=LOG_HEAD_LINES):
    """Write log text, keeping full file when small and head+tail when large."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        text_str = text.decode("utf-8", errors="replace")
    else:
        text_str = str(text)

    data = text_str.encode("utf-8", errors="replace")
    if len(data) <= max_bytes:
        with open(path, "wb") as f:
            f.write(data)
        return

    lines = text_str.splitlines(keepends=True)
    head_text = "".join(lines[:head_lines])
    head = head_text.encode("utf-8", errors="replace")
    tail = data[-max_bytes:]
    marker = b"\n[... log trimmed; keeping first lines and tail ...]\n"

    with open(path, "wb") as f:
        f.write(head)
        f.write(marker)
        f.write(tail)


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


def parse_mass_selector(selector):
    """Parse mass selection syntax."""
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


def get_channels_from_card(txt_path: Path) -> List[str]:
    """Parse channels (bins) defined in a Combine datacard."""
    with open(txt_path, "r") as f:
        for line in f:
            line = line.strip()
            if line.startswith("bin"):
                tokens = line.split()[1:]
                if tokens and not tokens[0].isdigit():
                    return tokens
    return []


def count_sr_bins_for_job(job: Dict) -> Optional[int]:
    """Inspect input roots in mass directory to count the number of data_obs bins in SR channels."""
    workdir = Path(job["workdir"])
    era = job["era"]
    eras_to_check = ["2022", "2022EE", "2023", "2023BPix"] if era == "allYears" else [era]

    total_sr_bins = 0
    found_any = False

    try:
        import ROOT
        ROOT.gROOT.SetBatch(True)
        ROOT.RooMsgService.instance().setGlobalKillBelow(ROOT.RooFit.FATAL)

        for sub_era in eras_to_check:
            input_root_path = workdir / f"Xee_ee_{sub_era}.input.root"
            if not input_root_path.exists():
                continue
            f = ROOT.TFile.Open(str(input_root_path), "READ")
            if f and not f.IsZombie():
                w = f.Get("w")
                if w:
                    d_sr = w.data(f"data_obs_ch_SR_{sub_era}")
                    if d_sr:
                        total_sr_bins += int(d_sr.numEntries())
                        found_any = True
                f.Close()
    except Exception:
        pass

    return total_sr_bins if found_any else None


# ============================================================================
# Job Execution
# ============================================================================


def is_valid_root_file(path, min_size=1000):
    if not os.path.exists(path):
        return False
    try:
        if os.path.getsize(path) < min_size:
            return False
    except OSError:
        return False
    return True


def build_gof_workspace_for_job(job: Dict) -> Tuple[bool, str]:
    """Pre-build GoF workspace with channel masks before running combine jobs."""
    workdir = str(Path(job["workdir"]).resolve())
    txt_file = job["txt_file"]
    txt_path = Path(workdir) / txt_file
    cat_id = job["cat_id"]
    era = job["era"]
    region = job["region"]
    mass = job["mass"]
    basedir = job["basedir"]
    caching = job.get("caching", True)
    timeout = job.get("timeout", 1800)

    gof_root_file = f"ws_gof_{cat_id}_{era}.root"
    gof_root_path = os.path.join(workdir, gof_root_file)

    if caching and is_valid_root_file(gof_root_path):
        return True, f"cached: {gof_root_path}"

    tmp_gof_root = os.path.join(workdir, f"ws_gof_{cat_id}_{era}.tmp_{os.getpid()}_{time.time_ns()}.root")
    if os.path.exists(tmp_gof_root):
        try:
            os.remove(tmp_gof_root)
        except OSError:
            pass

    try:
        if era == "allYears":
            card_rel_path = str(txt_path.relative_to(basedir)) if txt_path.is_relative_to(basedir) else str(txt_path)
            t2w_cmd = ["text2workspace.py", "--channel-masks", card_rel_path, "-o", tmp_gof_root]
            proc = subprocess.run(t2w_cmd, cwd=basedir, capture_output=True, text=True, timeout=timeout)
        else:
            t2w_cmd = ["text2workspace.py", "--channel-masks", txt_file, "-o", os.path.basename(tmp_gof_root)]
            proc = subprocess.run(t2w_cmd, cwd=workdir, capture_output=True, text=True, timeout=timeout)

        if proc.returncode != 0:
            if os.path.exists(tmp_gof_root):
                try:
                    os.remove(tmp_gof_root)
                except OSError:
                    pass
            return False, f"text2workspace failed for M{mass} ({era}, {region}): {proc.stderr or proc.stdout}"

        if not is_valid_root_file(tmp_gof_root):
            if os.path.exists(tmp_gof_root):
                try:
                    os.remove(tmp_gof_root)
                except OSError:
                    pass
            return False, f"text2workspace produced invalid root file for M{mass} ({era}, {region})"

        os.replace(tmp_gof_root, gof_root_path)
        return True, f"built: {gof_root_path}"
    except Exception as e:
        if os.path.exists(tmp_gof_root):
            try:
                os.remove(tmp_gof_root)
            except OSError:
                pass
        return False, f"text2workspace error for M{mass} ({era}, {region}): {e}"


def run_gof_job(job: Dict, mode: str, n_toys: int) -> Tuple[bool, str]:
    """
    Run GoodnessOfFit for a single mass point and mode (obs or toys).
    The fit is done on SR+CR, but GoF test statistic is evaluated ONLY on the SR.
    """
    workdir = str(Path(job["workdir"]).resolve())
    txt_file = job["txt_file"]
    txt_path = Path(workdir) / txt_file
    cat_id = job["cat_id"]
    cat_name = job["cat_name"]
    era = job["era"]
    region = job["region"]
    mass = job["mass"]
    mass_label = job["mass_label"]
    fit_tag_label = job["fit_tag_label"]
    outfolder = job["outfolder"]
    basedir = job["basedir"]
    caching = job.get("caching", True)
    timeout = job.get("timeout", 1800)

    job_log_name = f"gof_job_{cat_name}{fit_tag_label}_{era}_{region}.log"
    job_log_path = os.path.join(workdir, job_log_name)
    job_log_sections = []
    dest_mass_dir = Path(outfolder) / f"{cat_name}_{era}" / f"M{mass}"

    def capture_and_buffer(cmd, *, cwd=None):
        start_dt = datetime.datetime.now()
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
        end_dt = datetime.datetime.now()
        header = "=" * 80
        out_text = decode_output(proc.stdout)
        section = (
            f"{header}\n"
            f"START:   {start_dt}\n"
            f"END:     {end_dt}\n"
            f"CMD:     {' '.join(cmd)}\n"
            f"RET:     {proc.returncode}\n"
            f"{header}\n"
            f"{out_text}\n"
        )
        job_log_sections.append(section)
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd, output=out_text)

    def flush_job_log():
        if not job_log_sections:
            return
        write_log_with_head_tail(job_log_path, "".join(job_log_sections))

    def copy_job_log_to_output():
        dest_mass_dir.mkdir(parents=True, exist_ok=True)
        if os.path.exists(job_log_path):
            shutil.copy2(job_log_path, str(dest_mass_dir))

    # Dedicated workspace for GoF created with --channel-masks
    gof_root_file = f"ws_gof_{cat_id}_{era}.root"
    gof_root_path = os.path.join(workdir, gof_root_file)

    if not is_valid_root_file(gof_root_path) or not caching:
        ws_ok, ws_msg = build_gof_workspace_for_job(job)
        if not ws_ok:
            flush_job_log()
            copy_job_log_to_output()
            return False, ws_msg
    else:
        job_log_sections.append(f"SKIP: cached GoF workspace exists: {gof_root_path}\n")

    # Parse channels to identify SR and CR
    channels = list(dict.fromkeys(get_channels_from_card(txt_path)))
    sr_channels = [c for c in channels if "CR" not in c]
    cr_channels = [c for c in channels if "CR" in c]
    all_channels = sr_channels + cr_channels

    # Channel masking:
    # During FIT: All channels unmasked (mask=0) so CRs constrain background/resonances
    # During EVAL: CR channels masked (mask=1), SR channels unmasked (mask=0)
    set_params_fit = ",".join([f"mask_{c}=0" for c in all_channels])
    set_params_eval = ",".join([f"mask_{c}=0" for c in sr_channels] + [f"mask_{c}=1" for c in cr_channels])

    gof_log = os.path.join(workdir, f"gof_{cat_name}{fit_tag_label}_{era}_{region}_{mode}.log")
    gof_name = f"_{cat_name}{fit_tag_label}_{era}_{region}_{mode}"
    gof_cmd = [
        "combine",
        "-M", "GoodnessOfFit",
        "--algo", "saturated",
        "--cminDefaultMinimizerStrategy", "0",
        # "--X-rtd", "MINIMIZER_freezeDisassociatedParams",
        # "--cminRunAllDiscreteCombinations",
        "--rMin", str(get_mass_rmin_rmax(mass)[0]),
        "--rMax", str(get_mass_rmin_rmax(mass)[1]),
        gof_root_file,
        "-n", gof_name,
        "-m", str(mass_label),
        "-v", "1",
    ]

    if mass > 0.3 and mass < 0.7:
        gof_cmd.extend(["--freezeParameters", ",".join([f"CMS_EXO25020_signalModelSigmaNuisance_{era}" for era in ["2022", "2022EE", "2023", "2023BPix"]])])

    if cr_channels:
        gof_cmd.extend([
            "--setParametersForFit", set_params_fit,
            "--setParametersForEval", set_params_eval,
        ])

    if mode == "toys":
        gof_cmd.extend(["-t", str(n_toys), "--toysFreq"])

    gof_out_glob = f"higgsCombine{gof_name}.GoodnessOfFit.mH*.root"

    def find_valid_gof_files(directory):
        return [str(p) for p in Path(directory).glob(gof_out_glob) if is_valid_root_file(str(p))]

    cached_files = find_valid_gof_files(workdir) or find_valid_gof_files(dest_mass_dir)
    if caching and cached_files:
        job_log_sections.append(f"SKIP: cached GoF output exists: {cached_files[0]}\n")
    else:
        # Clean up any old or aborted output matching this mode in workdir
        for old_f in Path(workdir).glob(gof_out_glob):
            try:
                old_f.unlink()
            except OSError:
                pass
        job_log_sections.append(
            f"Running GoodnessOfFit {mode} (fit: {len(all_channels)} channels, eval: {len(sr_channels)} SR channels)\n"
        )
        try:
            with open(gof_log, "w") as f:
                subprocess.run(gof_cmd, stdout=f, stderr=subprocess.STDOUT, check=True, cwd=workdir, timeout=timeout)
            trim_file_to_head_tail(gof_log)
        except subprocess.TimeoutExpired:
            for old_f in Path(workdir).glob(gof_out_glob):
                try:
                    old_f.unlink()
                except OSError:
                    pass
            trim_file_to_head_tail(gof_log)
            flush_job_log()
            copy_job_log_to_output()
            return (False, f"GoodnessOfFit {mode} TIMEOUT for {cat_name} M{mass} ({era}, {region})")
        except subprocess.CalledProcessError:
            for old_f in Path(workdir).glob(gof_out_glob):
                try:
                    old_f.unlink()
                except OSError:
                    pass
            trim_file_to_head_tail(gof_log)
            flush_job_log()
            copy_job_log_to_output()
            return (False, f"GoodnessOfFit {mode} failed for {cat_name} M{mass} ({era}, {region})")

    valid_candidates = find_valid_gof_files(workdir)
    if not valid_candidates:
        if caching and cached_files:
            valid_candidates = cached_files
        else:
            for old_f in Path(workdir).glob(gof_out_glob):
                try:
                    old_f.unlink()
                except OSError:
                    pass
            flush_job_log()
            copy_job_log_to_output()
            return (False, f"GoodnessOfFit {mode} produced invalid/truncated root file for {cat_name} M{mass} ({era}, {region})")

    combine_logger = os.path.join(workdir, "combine_logger.out")
    dest_mass_dir.mkdir(parents=True, exist_ok=True)
    if os.path.exists(combine_logger):
        shutil.copy2(
            combine_logger,
            str(dest_mass_dir / f"combine_logger_gof_{cat_name}{fit_tag_label}_{era}_{region}.out"),
        )

    files_to_copy = [
        os.path.join(workdir, gof_log),
        os.path.join(workdir, txt_file),
    ]
    gof_candidates = [str(p) for p in Path(workdir).glob(gof_out_glob) if is_valid_root_file(str(p))]
    files_to_copy.extend(gof_candidates)

    for src in files_to_copy:
        if os.path.exists(src):
            shutil.copy2(src, str(dest_mass_dir))

    flush_job_log()
    copy_job_log_to_output()

    return (True, f"OK: GoF {mode} {cat_name} M{mass_label} ({era}, {region}) [SR eval only]")


def get_region_boundaries(regions: List[str], regions_config: Optional[str] = None) -> List[float]:
    """Compute region boundary points for plot transitions."""
    ordered = [r for r in ["region0", "region1", "region2"] if r in regions]
    boundaries = []
    for region in ordered[:-1]:
        r_range = get_mass_range(region, regions_config)
        boundary = r_range.get("max_limit") or r_range.get("max")
        if boundary is not None:
            boundaries.append(boundary)
    return boundaries


# ============================================================================
# Main Entry Point
# ============================================================================


def main():
    parser = argparse.ArgumentParser(
        description="Run GoodnessOfFit in parallel for Sliding Window: fit in SR+CR, eval GoF in SR only"
    )
    parser.add_argument("--tag", default="", help="Tag appended to input/output folders")
    parser.add_argument("--fit_tag", default="", help="Tag appended to output filenames only")
    parser.add_argument("--folder_tag", default="", help="Folder tag for input directory")
    parser.add_argument("--category", "--cat", default="inclusive", choices=["eta", "dR", "inclusive"])
    parser.add_argument(
        "--regions",
        nargs="+",
        default=[],
        choices=["region0", "region1", "region2"],
        help="One or more regions to process",
    )
    parser.add_argument("--region", dest="regions", action="append", help="Deprecated: use --regions instead")
    parser.add_argument("--no_reweight", action="store_true", help="Do not use reweighting")
    parser.add_argument("--data", action="store_true", help="Run on data instead of MC")
    parser.add_argument("--binned", action="store_true", help="Use binned datasets")
    parser.add_argument("--no_res", action="store_true", help="Exclude resonant backgrounds")
    parser.add_argument(
        "--eras",
        nargs="+",
        default=[],
        choices=["2022", "2022EE", "2023", "2023BPix", "allYears"],
        help="One or more eras to process",
    )
    parser.add_argument("--era", dest="eras", action="append", help="Deprecated: use --eras instead")
    parser.add_argument("--jobs", type=int, default=-1, help="Number of parallel jobs (-1 for auto)")
    parser.add_argument("--no_caching", action="store_false", dest="caching", help="Disable caching")
    parser.add_argument("--plot_only", action="store_true", help="Only generate summary plots")
    parser.add_argument("--observed_only", action="store_true", help="Run only observed GoF")
    parser.add_argument("--toys_only", action="store_true", help="Run only toy GoF")
    parser.add_argument("--toys", type=int, default=500, help="Number of toys per mass point")
    parser.add_argument(
        "--gof_expected",
        default="",
        help="Expected GoF value for summary plots (leave empty to auto-derive from SR bins)",
    )
    parser.add_argument(
        "--mass-select",
        "--mass_select",
        "--mass_selector",
        dest="mass_select",
        default="",
        help="Optional mass selector: 'min:max' for range, or 'm1,m2,m3' for explicit points.",
    )
    parser.add_argument(
        "--regions_config",
        type=str,
        default=None,
        help="Path to custom region definitions JSON (default: scripts/utilities/region_definitions.json)",
    )
    parser.add_argument(
        "--unmask_cr",
        "--unmask_crs",
        dest="unmask_cr",
        nargs="*",
        default=None,
        help="Optional CR names to unmask for GoF plotting (e.g. 'jpsi' 'psi2s' 'upsilon' or 'all'). If not specified, all CRs are masked with gray bands and omitted from plots.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Subprocess timeout in seconds for GoodnessOfFit jobs (default: 1800)",
    )

    args = parser.parse_args()
    run_start = time.perf_counter()
    phase_durations = {}

    try:
        mass_selector = parse_mass_selector(args.mass_select)
    except ValueError as e:
        print(f"ERROR: {e}")
        return 2

    if isinstance(args.regions, list) and len(args.regions) == 1 and args.regions[0] in ["region0", "region1", "region2"]:
        regions = args.regions
    elif args.regions:
        regions = [r for r in args.regions if r in ["region0", "region1", "region2"]]
    else:
        regions = ["region1"]

    if isinstance(args.eras, list) and len(args.eras) == 1:
        eras = args.eras
    elif args.eras:
        eras = [e for e in args.eras if e in ["2022", "2022EE", "2023", "2023BPix", "allYears"]]
    else:
        eras = ["2022"]

    basedir = Path(__file__).resolve().parent.parent
    fit_tag_label = f"_{args.fit_tag}" if args.fit_tag else ""
    folder_path = f"{args.folder_tag}/" if args.folder_tag else ""

    if args.jobs == -1:
        args.jobs = min(os.cpu_count() or 4, 32)

    print("=" * 80)
    print("SLIDING WINDOW GOODNESS OF FIT CONFIGURATION (SR EVAL ONLY)")
    print("=" * 80)
    print(f"  Evaluation Mode: Fit across SR+CR, evaluate GoF on SR channels ONLY")
    print(f"  Use data: {args.data}")
    print(f"  Using binned datasets: {args.binned}")
    print(f"  Use reweighting: {not args.no_reweight}")
    print(f"  Tag: {args.tag if args.tag else '(none)'}")
    print(f"  Fit tag: {args.fit_tag if args.fit_tag else '(none)'}")
    print(f"  Eras: {', '.join(eras)}")
    print(f"  Regions: {', '.join(regions)}")
    print(f"  Category type: {args.category}")
    print(f"  Categories: {get_all_category_ids(args.category)}")
    print(f"  Plot only: {args.plot_only}")
    print(f"  Observed only: {args.observed_only}")
    print(f"  Toys only: {args.toys_only}")
    print(f"  Toys per mass: {args.toys}")
    print(f"  Caching enabled: {args.caching}")
    if mass_selector:
        if mass_selector["mode"] == "range":
            print(f"  Mass selection: range [{mass_selector['min']}, {mass_selector['max']}]")
        else:
            print(f"  Mass selection: explicit points {mass_selector['points']}")
    else:
        print("  Mass selection: full region range")
    print(f"  Parallel jobs: {args.jobs}")
    print(f"  Total (era, region) combinations: {len(eras) * len(regions)}")
    print()

    configs = []
    for era in eras:
        for region in regions:
            input_folder = f"cards/{folder_path}cards_{region}"
            if args.data:
                input_folder += "_data"
            if args.tag:
                input_folder += f"_{args.tag}"
            p_in = Path(input_folder)
            if not p_in.is_absolute():
                input_folder = str((basedir / p_in).resolve())

            outfolder = f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{folder_path}fitDiagnostics_grid"
            if args.data:
                outfolder += "_data"
            elif not args.no_reweight:
                outfolder += "_reweight_categories"
            else:
                outfolder += "_noReweight"
            if args.tag:
                outfolder += f"_{args.tag}"
            outfolder += "/mu0"

            config = {
                "era": era,
                "region": region,
                "input_folder": input_folder,
                "outfolder": outfolder,
            }
            configs.append(config)
            print(f"Config {len(configs)}: era={era}, region={region}")
            print(f"  Input:  {input_folder}")
            print(f"  Output: {outfolder}")

    for config in configs:
        outfolder = config["outfolder"]
        era = config["era"]
        for cat_id in get_all_category_ids(args.category):
            cat_name = get_category_name(cat_id)
            cat_dir = Path(outfolder) / f"{cat_name}_{era}"
            (cat_dir / "s").mkdir(parents=True, exist_ok=True)
            (cat_dir / "b").mkdir(parents=True, exist_ok=True)

        input_root = Path(config["input_folder"]) / "ee" / "common" / f"Xee_ee_{era}.input.root"
        if input_root.exists():
            subprocess.run(["cp", str(input_root), str(Path(outfolder))])

    all_jobs = []
    failed = 0

    if args.plot_only:
        print("\n" + "=" * 80)
        print("PHASE 1: Skipped (--plot_only enabled)")
        print("=" * 80)
        phase_durations["phase1_collect"] = 0.0
    else:
        # ========================================================================
        # PHASE 1: Collect GoF jobs
        # ========================================================================
        print("\n" + "=" * 80)
        print("PHASE 1: Collecting Sliding Window GoF jobs")
        print("=" * 80)
        phase1_start = time.perf_counter()

        for config_idx, config in enumerate(configs, 1):
            era = config["era"]
            region = config["region"]
            input_folder = config["input_folder"]
            outfolder = config["outfolder"]

            print(f"\n--- Processing config {config_idx}/{len(configs)}: {era}, {region} ---")
            ee_dir = Path(input_folder) / "ee"
            if not ee_dir.exists():
                print(f"  WARNING: Input directory does not exist: {ee_dir}")
                continue

            mass_range = get_mass_range(region, args.regions_config)
            mass_dirs = [
                d
                for d in ee_dir.iterdir()
                if d.is_dir() and d.name.replace(".", "").replace("-", "").isdigit()
            ]
            mass_dirs = sorted(mass_dirs, key=lambda d: float(d.name))
            print(f"  Found {len(mass_dirs)} mass directories")

            for mass_dir in mass_dirs:
                mass = float(mass_dir.name)
                if mass < mass_range["min_limit"] or mass > mass_range["max_limit"]:
                    continue
                if not mass_is_selected(mass, mass_selector):
                    continue

                for cat_id in get_all_category_ids(args.category):
                    cat_name = get_category_name(cat_id)
                    txt_file = f"Xee_ee_{cat_id}_{era}.txt"
                    txt_path = mass_dir / txt_file
                    if not txt_path.exists():
                        continue

                    all_jobs.append(
                        {
                            "workdir": str(mass_dir.resolve()),
                            "txt_file": txt_file,
                            "cat_id": cat_id,
                            "cat_name": cat_name,
                            "era": era,
                            "region": region,
                            "mass": mass,
                            "mass_label": mass_dir.name,
                            "min_mass": mass_range["min"],
                            "max_mass": mass_range["max"],
                            "fit_tag": args.fit_tag,
                            "fit_tag_label": fit_tag_label,
                            "outfolder": outfolder,
                            "basedir": basedir,
                            "use_binned": args.binned,
                            "no_resonant_bkgs": int(args.no_res),
                            "plot_only": args.plot_only,
                            "caching": args.caching,
                            "timeout": args.timeout,
                        }
                    )

        phase_durations["phase1_collect"] = time.perf_counter() - phase1_start
        print(f"PHASE 1 complete: {len(all_jobs)} jobs queued")
        print(f"PHASE 1 elapsed: {format_duration(phase_durations['phase1_collect'])}")

        # ========================================================================
        # PHASE 1.5: Pre-build GoF workspaces with channel masks
        # ========================================================================
        print("\n" + "=" * 80)
        print("PHASE 1.5: Building GoF workspaces with channel masks")
        print("=" * 80 + "\n")
        phase1_5_start = time.perf_counter()

        ws_failed = 0
        ws_workers = min(args.jobs, len(all_jobs)) if all_jobs else 1
        with ThreadPoolExecutor(max_workers=ws_workers) as executor:
            ws_futures = {executor.submit(build_gof_workspace_for_job, job): job for job in all_jobs}
            for future in as_completed(ws_futures):
                success, msg = future.result()
                if not success:
                    ws_failed += 1
                    print(f"FAILED workspace: {msg}")

        print(f"GoF workspaces ready: {len(all_jobs) - ws_failed}/{len(all_jobs)} ready ({ws_failed} failed)")
        phase_durations["phase1_5_workspaces"] = time.perf_counter() - phase1_5_start
        print(f"PHASE 1.5 elapsed: {format_duration(phase_durations['phase1_5_workspaces'])}")

        # ========================================================================
        # PHASE 2: Run GoF jobs
        # ========================================================================
        print("\n" + "=" * 80)
        print("PHASE 2: Running GoodnessOfFit (SR eval only)")
        print("=" * 80 + "\n")
        phase2_start = time.perf_counter()

        modes = []
        if not args.toys_only:
            modes.append("obs")
        if not args.observed_only:
            modes.append("toys")

        tasks = [(job, mode, args.toys) for job in all_jobs for mode in modes]
        print(f"Total tasks: {len(tasks)} ({len(modes)} mode(s) x {len(all_jobs)} jobs)")

        completed = 0
        successful_jobs = []

        jobs_to_use = min(args.jobs, len(tasks)) if tasks else 1

        with ThreadPoolExecutor(max_workers=jobs_to_use) as executor:
            futures = {
                executor.submit(run_gof_job, job, mode, n_toys): (job, mode)
                for job, mode, n_toys in tasks
            }
            for future in as_completed(futures):
                job, mode = futures[future]
                try:
                    success, msg = future.result()
                    if success:
                        completed += 1
                        successful_jobs.append(job)
                        if completed % 10 == 0 or completed == len(tasks):
                            print(
                                f"Progress: {completed}/{len(tasks)} completed, {failed} failed"
                            )
                    else:
                        failed += 1
                        print(f"FAILED: {msg}")
                except Exception as e:
                    failed += 1
                    print(
                        f"EXCEPTION: {mode} {job['cat_name']} M{job['mass']} ({job['era']}, {job['region']}): {e}"
                    )

        print(f"\nGoodnessOfFit complete: {completed} completed, {failed} failed")
        phase_durations["phase2_gof"] = time.perf_counter() - phase2_start
        print(f"PHASE 2 elapsed: {format_duration(phase_durations['phase2_gof'])}")

    # ========================================================================
    # PHASE 3: Generate Summary Plots
    # ========================================================================
    print("\n" + "=" * 80)
    print("PHASE 3: Generating GoF summary and p-value plots")
    print("=" * 80 + "\n")
    phase3_start = time.perf_counter()

    eras_to_plot = sorted({cfg["era"] for cfg in configs})
    regions_to_plot = sorted({cfg["region"] for cfg in configs})

    for era in eras_to_plot:
        print(f"Generating GoF summary plots for era {era}")
        region_boundaries = get_region_boundaries(regions_to_plot, args.regions_config)

        for cat_id in get_all_category_ids(args.category):
            cat_name = get_category_name(cat_id)

            expected_bins = None
            if args.gof_expected:
                try:
                    expected_bins = float(args.gof_expected)
                except ValueError:
                    expected_bins = None

            if expected_bins is None:
                # In sliding window, dynamically estimate SR bins across the jobs
                matching_jobs = [j for j in all_jobs if j["era"] == era and j["cat_id"] == cat_id]
                sr_bin_counts = [count_sr_bins_for_job(j) for j in matching_jobs[:10]]
                valid_counts = [c for c in sr_bin_counts if c is not None and c > 0]
                if valid_counts:
                    expected_bins = float(sum(valid_counts) / len(valid_counts))
                    print(f"  Auto-derived average SR degrees of freedom for {era}: {expected_bins:.1f} bins")
                else:
                    expected_bins = 250.0 if era != "allYears" else 1000.0

            plot_cmd = [
                "python3",
                f"{basedir}/scripts/utilities/plot_gof_summary.py",
                "--outfolder",
                f"{configs[0]['outfolder']}",
                "--era",
                era,
                "--cat",
                cat_name,
                "--regions",
            ] + regions_to_plot

            if args.fit_tag:
                plot_cmd.extend(["--fit-tag", args.fit_tag])
            if expected_bins is not None:
                plot_cmd.extend(["--expected", str(expected_bins)])
            if args.regions_config:
                plot_cmd.extend(["--regions_config", args.regions_config])
            if args.unmask_cr is not None:
                plot_cmd.extend(["--unmask_cr"] + args.unmask_cr)

            log_path = f"{configs[0]['outfolder']}/{cat_name}_{era}/gof_summary_{era}{fit_tag_label}.log"
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "w") as f:
                subprocess.run(plot_cmd, stdout=f, stderr=subprocess.STDOUT)
            trim_file_to_head_tail(log_path)

            pvalue_cmd = [
                "python3",
                f"{basedir}/scripts/utilities/plot_gof_pvalues.py",
                "--outfolder",
                f"{configs[0]['outfolder']}",
                "--era",
                era,
                "--cat",
                cat_name,
                "--regions",
            ] + regions_to_plot

            if region_boundaries:
                pvalue_cmd.extend(["--region-boundaries"] + [str(b) for b in region_boundaries])
            if args.fit_tag:
                pvalue_cmd.extend(["--fit-tag", args.fit_tag])
            if args.regions_config:
                pvalue_cmd.extend(["--regions_config", args.regions_config])
            if args.unmask_cr is not None:
                pvalue_cmd.extend(["--unmask_cr"] + args.unmask_cr)

            pvalue_log = f"{configs[0]['outfolder']}/{cat_name}_{era}/gof_pvalues_{era}{fit_tag_label}.log"
            Path(pvalue_log).parent.mkdir(parents=True, exist_ok=True)
            with open(pvalue_log, "w") as f:
                subprocess.run(pvalue_cmd, stdout=f, stderr=subprocess.STDOUT)
            trim_file_to_head_tail(pvalue_log)

    phase_durations["phase3_summary_plots"] = time.perf_counter() - phase3_start
    print(f"PHASE 3 elapsed: {format_duration(phase_durations['phase3_summary_plots'])}")

    total_elapsed = time.perf_counter() - run_start
    phase_durations["total"] = total_elapsed

    print("\n" + "=" * 80)
    print("ALL PHASES COMPLETE")
    print(f"  Processed {len(configs)} (era, region) combinations")
    print(f"  Total jobs: {len(all_jobs)}")
    print(f"  GoodnessOfFit failures: {failed}")
    print("=" * 80)
    print("TIMING SUMMARY")
    print(f"  Phase 1 (collect):            {format_duration(phase_durations.get('phase1_collect', 0))}")
    if "phase1_5_workspaces" in phase_durations:
        print(f"  Phase 1.5 (workspaces):       {format_duration(phase_durations['phase1_5_workspaces'])}")
    print(f"  Phase 2 (gof):                {format_duration(phase_durations.get('phase2_gof', 0))}")
    print(f"  Phase 3 (summary plots):      {format_duration(phase_durations.get('phase3_summary_plots', 0))}")
    print(f"  Total runtime:                {format_duration(phase_durations.get('total', 0))}")
    print("=" * 80)

    return 1 if failed > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
