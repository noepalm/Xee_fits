#!/usr/bin/env python3
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import glob
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import time

# Background functions for the sliding window envelope
BKG_FUNCTION_NAMES = {0: "chebyshev", 1: "logpoly"}
BKG_FUNCTION_LABELS = {"chebyshev": "Chebyshev", "logpoly": "Logpoly"}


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


def get_mass_range(region):
    ranges = {
        "region0": {"min": 0.3, "min_limit": 0.4, "max": 2.4, "max_limit": 2.2},
        "region1": {"min": 2.0, "min_limit": 2.2, "max": 7.0, "max_limit": 6.5},
        "region2": {"min": 6.0, "min_limit": 6.0, "max": 11.5, "max_limit": 11.0},
    }
    return ranges.get(region, {"min": 0.4, "min_limit": 0.5, "max": 12.0, "max_limit": 12.0})


def format_duration(seconds):
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def get_run_mode_label(expect_signal):
    """Return run label used in output folders and filenames."""
    if isinstance(expect_signal, str) and expect_signal.strip().lower() == "limits":
        return "signal_injected_limits"
    try:
        val = float(expect_signal)
    except (ValueError, TypeError):
        return str(expect_signal)
    if abs(val) <= 1e-12:
        return "no_signal"
    if val < 1:
        return f"signal_injected_mu{val:.2f}"
    else:
        return f"signal_injected_mu{val:.0f}"


def extract_expected_50_limit(mass, era, cat_name="inclusive", workdir=None, outfolder=None, fit_tag=None):
    """
    Extract the expected 50% (median) mu limit for a given mass and era from Combine output ROOT files.
    Strictly enforces era matching (e.g. allYears -> allYears, 2022 -> 2022).
    Throws a RuntimeError with NO FALLBACK if the limit is not found.
    """
    import ROOT
    ROOT.gROOT.SetBatch(True)
    ROOT.RooMsgService.instance().setGlobalKillBelow(ROOT.RooFit.WARNING)

    search_dirs = []
    if workdir:
        search_dirs.append(Path(workdir))
    if outfolder:
        out_p = Path(outfolder)
        # Search mu0 directory where limits are harvested/copied
        # e.g., if outfolder is .../bias_test, limits are in .../mu0/inclusive_{era}/M{mass}
        mu0_dir = out_p.parent / "mu0" / f"{cat_name}_{era}" / f"M{mass:g}"
        search_dirs.append(mu0_dir)
        mu0_dir2 = out_p.parent / "mu0" / f"{cat_name}_{era}" / f"M{mass:.2f}"
        search_dirs.append(mu0_dir2)
        mu0_dir3 = out_p.parent / "mu0" / f"{cat_name}_{era}" / f"M{mass:.1f}"
        search_dirs.append(mu0_dir3)

    target_path = None
    for sdir in search_dirs:
        if not sdir.exists():
            continue

        fit_tag_label = f"_{fit_tag}" if fit_tag else ""
        cands = [
            sdir / f"higgsCombine_{cat_name}_{era}{fit_tag_label}.HybridNew.mH120.root",
            sdir / f"higgsCombine_{cat_name}_{era}{fit_tag_label}.AsymptoticLimits.mH120.root",
            sdir / f"higgsCombine_{cat_name}_{era}.HybridNew.mH120.root",
            sdir / f"higgsCombine_{cat_name}_{era}.AsymptoticLimits.mH120.root",
        ]
        for c in cands:
            if c.is_file() and c.stat().st_size > 500:
                target_path = str(c)
                break
        if target_path:
            break

        # Check glob within sdir (excluding intermediate point/chunk files)
        pattern_hyb = list(sdir.glob(f"higgsCombine_{cat_name}_{era}*.HybridNew.mH120.root"))
        pattern_asym = list(sdir.glob(f"higgsCombine_{cat_name}_{era}*.AsymptoticLimits.mH120.root"))
        valid_hyb = [str(f) for f in pattern_hyb if "_point_" not in f.name and "_chunk_" not in f.name and ".quant" not in f.name and f.stat().st_size > 500]
        valid_asym = [str(f) for f in pattern_asym if "_point_" not in f.name and "_chunk_" not in f.name and ".quant" not in f.name and f.stat().st_size > 500]
        if valid_hyb:
            target_path = valid_hyb[0]
            break
        elif valid_asym:
            target_path = valid_asym[0]
            break

    if not target_path:
        searched_paths = "\n    ".join(str(d) for d in search_dirs)
        raise RuntimeError(
            f"ERROR: Expected 50% mu limit for mass M{mass:g} in era '{era}' ({cat_name}) was not found!\n"
            f"  Searched locations:\n    {searched_paths}\n"
            f"NO FALLBACK BEHAVIOR: You gotta run limits first (e.g. using run_limits_parallel.py with --eras {era})!"
        )

    f = ROOT.TFile.Open(target_path)
    if not f or f.IsZombie():
        raise RuntimeError(f"ERROR: Failed to open ROOT file: {target_path}")

    t = f.Get("limit")
    if not t:
        f.Close()
        raise RuntimeError(f"ERROR: TTree 'limit' not found in ROOT file: {target_path}")

    limit_val = None
    for entry in t:
        if abs(entry.quantileExpected - 0.5) < 1e-3:
            limit_val = float(entry.limit)
            break
    f.Close()

    if limit_val is None:
        raise RuntimeError(
            f"ERROR: Expected 50% quantile (quantileExpected=0.5) not found in {target_path}!\n"
            f"NO FALLBACK BEHAVIOR: You gotta run limits first!"
        )

    return limit_val, target_path


LOG_MAX_BYTES = 800 * 1024

HEADER_PATTERN = re.compile(
    r"^(?:(?:SKIP:[^\n]*|#.*)\r?\n)*(={40,}\r?\n.*?\r?\n={40,}\r?\n)",
    re.DOTALL,
)


def split_header_and_body(text: str):
    m = HEADER_PATTERN.match(text)
    if m:
        header = m.group(0)
        body = text[len(header):]
        return header, body
    return "", text


def make_log_header(
    cmd,
    ret,
    start_dt: datetime.datetime,
    end_dt: datetime.datetime,
    elapsed: float,
) -> str:
    banner = "=" * 80
    cmd_str = " ".join(cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
    meta = (
        f"START:   {start_dt.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"END:     {end_dt.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"ELAPSED: {elapsed:.2f}s ({format_duration(elapsed)})\n"
        f"CMD:     {cmd_str}\n"
        f"RET:     {ret}\n"
    )
    return f"{banner}\n{meta}{banner}\n"


def decode_output(out) -> str:
    """Ensure output is always a decoded string with real newlines."""
    if out is None:
        return ""
    if isinstance(out, bytes):
        return out.decode("utf-8", errors="replace")
    return str(out)


def format_log_section(
    cmd,
    output,
    ret,
    start_dt: datetime.datetime,
    end_dt: datetime.datetime,
    elapsed: float,
    max_bytes: int = LOG_MAX_BYTES,
) -> str:
    header = make_log_header(cmd, ret, start_dt, end_dt, elapsed)
    if isinstance(header, bytes):
        header_str = header.decode("utf-8", errors="replace")
        header_bytes = header
    else:
        header_str = str(header)
        header_bytes = header_str.encode("utf-8", errors="replace")

    if isinstance(output, bytes):
        output_str = output.decode("utf-8", errors="replace")
        output_bytes = output
    else:
        output_str = str(output)
        output_bytes = output_str.encode("utf-8", errors="replace")

    prefix = b"[... log trimmed; showing tail only ...]\n"

    if len(header_bytes) + len(output_bytes) <= max_bytes:
        body = output_str
    else:
        budget = max(0, max_bytes - len(header_bytes) - len(prefix))
        if budget > 0:
            tail_bytes = output_bytes[-budget:]
            tail_str = tail_bytes.decode("utf-8", errors="replace")
            if "\n" in tail_str:
                parts = tail_str.split("\n", 1)
                if parts[1]:
                    tail_str = parts[1]
            body = prefix.decode("utf-8") + tail_str
        else:
            body = prefix.decode("utf-8")

    if not body.endswith("\n"):
        body += "\n"
    return f"{header_str}{body}"


def write_log_with_tail(path, text, max_bytes=LOG_MAX_BYTES):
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

    header, body = split_header_and_body(text_str)
    prefix = b"[... log trimmed; showing tail only ...]\n"

    if header:
        header_bytes = header.encode("utf-8", errors="replace") if isinstance(header, str) else header
        body_bytes = body.encode("utf-8", errors="replace") if isinstance(body, str) else body
        tail_budget = max(0, max_bytes - len(header_bytes) - len(prefix))
        if tail_budget > 0:
            tail = body_bytes[-tail_budget:]
            tail_str = tail.decode("utf-8", errors="replace")
            if "\n" in tail_str:
                parts = tail_str.split("\n", 1)
                if parts[1]:
                    tail_str = parts[1]
            trimmed = header_bytes + prefix + tail_str.encode("utf-8", errors="replace")
        else:
            trimmed = header_bytes + prefix
    else:
        tail_budget = max(0, max_bytes - len(prefix))
        if tail_budget > 0:
            tail = data[-tail_budget:]
            tail_str = tail.decode("utf-8", errors="replace")
            if "\n" in tail_str:
                parts = tail_str.split("\n", 1)
                if parts[1]:
                    tail_str = parts[1]
            trimmed = prefix + tail_str.encode("utf-8", errors="replace")
        else:
            trimmed = prefix

    with open(path, "wb") as f:
        f.write(trimmed)


class LoggedProcessError(subprocess.CalledProcessError):
    def __init__(self, returncode, cmd, output=None, stderr=None, section=""):
        super().__init__(returncode, cmd, output=output, stderr=stderr)
        self.section = section


def run_logged_command(
    cmd,
    *,
    cwd=None,
    timeout=1200,
    logger_copy_from=None,
    logger_copy_to=None,
    max_bytes=LOG_MAX_BYTES,
):
    start_dt = datetime.datetime.now()
    t0 = time.perf_counter()
    timed_out = False

    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
        elapsed = time.perf_counter() - t0
        end_dt = datetime.datetime.now()
        ret = proc.returncode
        output = decode_output(proc.stdout if proc.stdout is not None else "")
    except subprocess.TimeoutExpired as e:
        elapsed = time.perf_counter() - t0
        end_dt = datetime.datetime.now()
        ret = "TIMEOUT"
        output = decode_output(e.stdout if e.stdout is not None else "")
        timed_out = True

    section = format_log_section(cmd, output, ret, start_dt, end_dt, elapsed, max_bytes=max_bytes)

    if logger_copy_from and logger_copy_to:
        src = Path(logger_copy_from)
        if src.exists():
            shutil.copy2(str(src), str(logger_copy_to))

    if timed_out:
        raise LoggedProcessError(-1, cmd, output=output, section=section)
    elif ret != 0:
        raise LoggedProcessError(ret, cmd, output=output, section=section)

    return section, output


def parse_mass_selector(selector):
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
        return {"mode": "range", "min": m_min, "max": m_max}
    if "," in s:
        values = [v.strip() for v in s.split(",") if v.strip()]
        if not values:
            raise ValueError(f"Invalid mass list syntax: '{selector}'.")
        return {"mode": "list", "points": sorted({float(v) for v in values})}
    return {"mode": "list", "points": [float(s)]}


def mass_is_selected(mass, selector):
    if not selector:
        return True
    if selector["mode"] == "range":
        return selector["min"] <= mass <= selector["max"]
    eps = 1e-6
    return any(abs(mass - p) < eps for p in selector["points"])


def get_envelope_parameters(card_path, era):
    """Detect RooMultiPdf category parameter names from datacard."""
    params = []
    if os.path.exists(card_path):
        try:
            with open(card_path, "r") as f:
                content = f.read()
                for line in content.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] == "discrete":
                        params.append(parts[0])
        except Exception:
            pass
    if params:
        return params
    if era == "allYears":
        return [f"CMS_EXO25020_bkgEnvelopeIdx_{y}" for y in ["2022", "2022EE", "2023", "2023BPix"]]
    return [f"CMS_EXO25020_bkgEnvelopeIdx_{era}"]


def format_envelope_freeze_args(pdf_params, idx=None, include_r0=False, extra_freeze=None, extra_set=None):
    """Format --setParameters and --freezeParameters flags for envelope parameters and extra parameters."""
    set_parts = []
    freeze_parts = []
    if include_r0:
        set_parts.append("r=0")
        freeze_parts.append("r")
    if idx is not None:
        set_parts.extend([f"{p}={idx}" for p in pdf_params])
        freeze_parts.extend(list(pdf_params))
    if extra_set:
        for s in str(extra_set).split(","):
            s = s.strip()
            if s and s not in set_parts:
                set_parts.append(s)
    if extra_freeze:
        for f in str(extra_freeze).split(","):
            f = f.strip()
            if f and f not in freeze_parts:
                freeze_parts.append(f)
    args = []
    if set_parts:
        args.extend(["--setParameters", ",".join(set_parts)])
    if freeze_parts:
        args.extend(["--freezeParameters", ",".join(freeze_parts)])
    return args


# ============================================================================
# Phase Execution Functions
# ============================================================================

def run_bkg_fits_job(job):
    """Run B-only MultiDimFit for each background function (per mass point)."""
    workdir = str(Path(job["workdir"]).resolve())
    txt_file = job["txt_file"]
    root_file = job["root_file"]
    cat_name = job["cat_name"]
    era = job["era"]
    region = job["region"]
    mass = job["mass"]
    fit_tag_label = job["fit_tag_label"]
    caching = job.get("caching", True)
    expect_signal = float(job.get("expect_signal", 0.0))
    run_mode_label = job.get("run_mode_label", "no_signal")

    job_log_path = os.path.join(workdir, f"bias_bkg_fits_{cat_name}{fit_tag_label}_{era}_{run_mode_label}.log")
    job_log_sections = []

    card_path = os.path.join(workdir, txt_file)
    root_path = os.path.join(workdir, root_file)
    pdf_params = get_envelope_parameters(card_path, era)

    # Ensure workspace exists
    if not os.path.exists(root_path) or not caching:
        basedir = job.get("basedir", os.getcwd())
        try:
            section, _ = run_logged_command(["text2workspace.py", card_path, "-o", root_path], cwd=basedir, timeout=600)
            job_log_sections.append(section)
        except LoggedProcessError:
            try:
                section, _ = run_logged_command(["text2workspace.py", txt_file], cwd=workdir, timeout=600)
                job_log_sections.append(section)
            except LoggedProcessError as e:
                job_log_sections.append(e.section)
                write_log_with_tail(job_log_path, "".join(job_log_sections))
                return (False, f"text2workspace failed for {cat_name} M{mass} ({era}, {region}); see {job_log_path}")
    else:
        job_log_sections.append(f"SKIP: workspace exists, not running text2workspace: {root_path}\n")

    # Fit B-only for each candidate truth model (Chebyshev, Logpoly)
    for truth_idx, truth_name in BKG_FUNCTION_NAMES.items():
        n_suffix = f"_{cat_name}{fit_tag_label}_{truth_name}_{era}_Bonly"
        ws_dst = os.path.join(workdir, f"higgsCombine{n_suffix}.MultiDimFit.mH120.root")
        fit_log = os.path.join(workdir, f"fitMultiDimFit_Bonly_{cat_name}{fit_tag_label}_{truth_name}_{era}_{run_mode_label}.log")

        if caching and os.path.exists(ws_dst):
            job_log_sections.append(f"SKIP: cached B-only workspace exists for {truth_name} at M{mass}: {ws_dst}\n")
            continue

        extra_freeze = job.get("freeze_parameters", "")
        extra_set = job.get("set_parameters", "")
        cmd = [
            "combine", "-M", "MultiDimFit",
            root_file,
            "--saveWorkspace",
        ] + format_envelope_freeze_args(pdf_params, truth_idx, include_r0=True, extra_freeze=extra_freeze, extra_set=extra_set) + [
            "--cminDefaultMinimizerStrategy", "0",
            "--robustFit", "1",
            "-n", n_suffix,
            "-v", "0",
        ]

        try:
            section, _ = run_logged_command(cmd, cwd=workdir, timeout=600)
            job_log_sections.append(section)
            write_log_with_tail(fit_log, section)
        except LoggedProcessError as e:
            job_log_sections.append(e.section)
            if fit_log:
                write_log_with_tail(fit_log, e.section)
            write_log_with_tail(job_log_path, "".join(job_log_sections))
            return (False, f"MultiDimFit B-only ({truth_name}) failed for {cat_name} M{mass} ({era}, {region}); see {fit_log}")

    write_log_with_tail(job_log_path, "".join(job_log_sections))
    return (True, f"OK B-only fits: {cat_name} M{mass} ({era}, {region})")


def run_generate_toys_job(job):
    """Generate toys per mass point from the B-only post-fit MultiDimFit snapshot."""
    workdir = str(Path(job["workdir"]).resolve())
    cat_name = job["cat_name"]
    era = job["era"]
    region = job["region"]
    mass = job["mass"]
    fit_tag_label = job["fit_tag_label"]
    n_toys = int(job.get("n_toys", 100))
    caching = job.get("caching", True)
    expect_signal = float(job.get("expect_signal", 0.0))
    seed = int(job.get("seed", 123456))
    run_mode_label = job.get("run_mode_label") or get_run_mode_label(expect_signal)

    job_log = Path(workdir) / f"generate_toys_{cat_name}{fit_tag_label}_{era}_{run_mode_label}.log"
    sections = [
        f"Injected signal r: {expect_signal:.4f} (mode: {run_mode_label})\n"
    ]

    for truth_idx, truth_name in BKG_FUNCTION_NAMES.items():
        truth_label = BKG_FUNCTION_LABELS[truth_name]
        ws_name = f"higgsCombine_{cat_name}{fit_tag_label}_{truth_name}_{era}_Bonly.MultiDimFit.mH120.root"
        ws_path = Path(workdir) / ws_name

        if not ws_path.exists():
            write_log_with_tail(job_log, "".join(sections))
            return (False, f"Missing B-only workspace for truth {truth_name} at M{mass}: {ws_path}")

        n_label = f".toys_true{truth_label}_{cat_name}_{era}_{run_mode_label}"
        toys_pattern = str(Path(workdir) / f"higgsCombine{n_label}.GenerateOnly.mH120.*.root")

        if caching and glob.glob(toys_pattern):
            sections.append(f"SKIP: cached toys exist for {truth_label} at M{mass}: {toys_pattern}\n")
            continue

        gen_cmd = [
            "combine", "-M", "GenerateOnly",
            str(ws_path),
            "-t", str(n_toys),
            "-s", str(seed),
            "-n", n_label,
            "--expectSignal", str(expect_signal),
            "--saveToys",
            "--snapshotName", "MultiDimFit",
            "--toysFrequentist",
            "--bypassFrequentistFit",
            "-v", "0",
        ]
        if job.get("set_parameters"):
            gen_cmd.extend(["--setParameters", str(job["set_parameters"])])
        if job.get("freeze_parameters"):
            gen_cmd.extend(["--freezeParameters", str(job["freeze_parameters"])])

        try:
            section, _ = run_logged_command(gen_cmd, cwd=workdir, timeout=900)
            sections.append(section)
        except LoggedProcessError as e:
            sections.append(e.section)
            write_log_with_tail(job_log, "".join(sections))
            return (
                False,
                f"GenerateOnly failed for true {truth_label} ({cat_name}, {era}, {region}, M{mass}); see {job_log}",
            )

    write_log_with_tail(job_log, "".join(sections))
    return (True, f"OK toys: {cat_name} M{mass} ({era}, {region})")


def run_sb_single_fit_subjob(subjob):
    """Run an individual S+B fit on toys for a specific (truth, fit) combination."""
    workdir = str(Path(subjob["workdir"]).resolve())
    cat_name = subjob["cat_name"]
    era = subjob["era"]
    region = subjob["region"]
    mass = subjob["mass"]
    fit_tag_label = subjob["fit_tag_label"]
    fit_toys = int(subjob["fit_toys"])
    outfolder = subjob["outfolder"]
    caching = subjob.get("caching", True)
    expect_signal = float(subjob.get("expect_signal", 0.0))
    single_toy_only = bool(subjob.get("single_toy_only", False))
    run_mode_label = subjob.get("run_mode_label") or get_run_mode_label(expect_signal)
    r_min = float(subjob.get("r_min", -80.0))
    r_max = float(subjob.get("r_max", 80.0))
    timeout = int(subjob.get("timeout", 3600))

    truth_idx = subjob["truth_idx"]
    truth_name = subjob["truth_name"]
    truth_label = subjob["truth_label"]
    fit_idx = subjob["fit_idx"]
    fit_name = subjob["fit_name"]
    fit_label = subjob["fit_label"]
    toys_file = subjob["toys_file"]

    dest_mass_dir = Path(outfolder) / f"{cat_name}_{era}" / run_mode_label / f"M{mass}"
    dest_mass_dir.mkdir(parents=True, exist_ok=True)

    mode_prefix = "toyplot_" if single_toy_only else ""
    subjob_log = os.path.join(
        workdir,
        f"bias_{mode_prefix}sb_fit_truth{truth_label}_fit{fit_label}_{cat_name}_{era}_{run_mode_label}.log",
    )
    sections = []

    card_path = os.path.join(workdir, f"Xee_ee_{subjob['cat_id']}_{era}.txt")
    pdf_params = get_envelope_parameters(card_path, era)

    # Use the B-only fit workspace for the fit function, which contains the snapshot MultiDimFit
    if fit_label == "Envelope":
        fit_ws_name = f"higgsCombine_{cat_name}{fit_tag_label}_chebyshev_{era}_Bonly.MultiDimFit.mH120.root"
        fit_ws_path = os.path.join(workdir, fit_ws_name)
    else:
        fit_ws_name = f"higgsCombine_{cat_name}{fit_tag_label}_{fit_name}_{era}_Bonly.MultiDimFit.mH120.root"
        fit_ws_path = os.path.join(workdir, fit_ws_name)
    if not os.path.exists(fit_ws_path):
        write_log_with_tail(subjob_log, f"Missing fit workspace: {fit_ws_path}\n")
        return (False, f"Missing workspace for fit {fit_label} at M{mass}: {fit_ws_path}")

    files_to_copy = []

    extra_freeze = subjob.get("freeze_parameters", "")
    extra_set = subjob.get("set_parameters", "")
    freeze_args = format_envelope_freeze_args(
        pdf_params, fit_idx, include_r0=False, extra_freeze=extra_freeze, extra_set=extra_set
    )

    if not single_toy_only:
        n_label = f".bias_truth{truth_label}_fit{fit_label}_{cat_name}_{era}_{run_mode_label}_alt"
        out_name = f"higgsCombine{n_label}.FitDiagnostics.mH120.123456.root"
        out_path = os.path.join(workdir, out_name)
        out_dst = str(dest_mass_dir / out_name)
        fitdiag_name = f"fitDiagnostics{n_label}.root"
        fitdiag_path = os.path.join(workdir, fitdiag_name)
        fitdiag_dst = str(dest_mass_dir / fitdiag_name)

        if caching and os.path.exists(out_dst) and os.path.exists(fitdiag_dst):
            sections.append(f"SKIP: cached S+B fit exists: {out_dst}\n")
            files_to_copy.append(out_path)
            files_to_copy.append(fitdiag_path)
        else:
            cmd = [
                "combine", "-M", "FitDiagnostics",
                fit_ws_path,
            ] + freeze_args + [
                "--rMin", str(r_min),
                "--rMax", str(r_max),
                "--toysFile", toys_file,
                "-t", str(fit_toys),
                "-n", n_label,
                "--snapshotName", "MultiDimFit",
                "--toysFrequentist",
                "--bypassFrequentistFit",
                "--skipBOnlyFit",
                "--cminDefaultMinimizerStrategy", "0",
                "--X-rtd", "MINIMIZER_freezeDisassociatedParams",
                "--robustFit", "1",
                "--saveWorkspace",
                "-v", "0",
            ]
            if fit_label == "Envelope":
                cmd.append("--cminRunAllDiscreteCombinations")

            try:
                section, _ = run_logged_command(cmd, cwd=workdir, timeout=timeout)
                sections.append(section)
            except LoggedProcessError as e:
                sections.append(e.section)
                write_log_with_tail(subjob_log, "".join(sections))
                return (
                    False,
                    f"S+B fit failed for truth {truth_label}, fit {fit_label}, M{mass} ({era}, {region}); see {subjob_log}",
                )

            if os.path.exists(out_path):
                files_to_copy.append(out_path)
            if os.path.exists(fitdiag_path):
                files_to_copy.append(fitdiag_path)

    # Single-toy fit pass (with shapes) for representative toy plotting
    n_label_toy = f".toyfit_truth{truth_label}_fit{fit_label}_{cat_name}_{era}_{run_mode_label}_alt"
    toy_out_name = f"higgsCombine{n_label_toy}.FitDiagnostics.mH120.123456.root"
    toy_out_path = os.path.join(workdir, toy_out_name)
    toy_out_dst = str(dest_mass_dir / toy_out_name)
    toy_fitdiag_name = f"fitDiagnostics{n_label_toy}.root"
    toy_fitdiag_path = os.path.join(workdir, toy_fitdiag_name)
    toy_fitdiag_dst = str(dest_mass_dir / toy_fitdiag_name)

    if caching and os.path.exists(toy_fitdiag_dst):
        sections.append(f"SKIP: cached toy-plot fit exists: {toy_fitdiag_dst}\n")
        files_to_copy.append(toy_fitdiag_path)
        files_to_copy.append(toy_out_path)
    else:
        cmd_toy = [
            "combine", "-M", "FitDiagnostics",
            fit_ws_path,
        ] + freeze_args + [
            "--rMin", str(r_min),
            "--rMax", str(r_max),
            "--toysFile", toys_file,
            "-t", "1",
            "-n", n_label_toy,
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
        if fit_label == "Envelope":
            cmd_toy.append("--cminRunAllDiscreteCombinations")
        try:
            section, _ = run_logged_command(cmd_toy, cwd=workdir, timeout=600)
            sections.append(section)
        except LoggedProcessError as e:
            sections.append(e.section)
            write_log_with_tail(subjob_log, "".join(sections))
            return (
                False,
                f"Toy-plot S+B fit failed for truth {truth_label}, fit {fit_label}, M{mass} ({era}, {region}); see {subjob_log}",
            )

        if os.path.exists(toy_out_path):
            files_to_copy.append(toy_out_path)
        if os.path.exists(toy_fitdiag_path):
            files_to_copy.append(toy_fitdiag_path)

    write_log_with_tail(subjob_log, "".join(sections))

    if os.path.exists(subjob_log):
        shutil.copy2(subjob_log, str(dest_mass_dir))
    for src in files_to_copy:
        if os.path.exists(src):
            shutil.copy2(src, str(dest_mass_dir))

    return (True, f"OK sb-fit: truth {truth_label}, fit {fit_label}, {cat_name} M{mass} ({era}, {region})")


def is_sb_subjob_cached(subjob):
    if not subjob.get("caching", True):
        return False
    cat_name = subjob["cat_name"]
    era = subjob["era"]
    mass = subjob["mass"]
    outfolder = subjob["outfolder"]
    expect_signal = float(subjob.get("expect_signal", 0.0))
    run_mode_label = subjob.get("run_mode_label") or get_run_mode_label(expect_signal)
    truth_label = subjob["truth_label"]
    fit_label = subjob["fit_label"]

    dest_mass_dir = Path(outfolder) / f"{cat_name}_{era}" / run_mode_label / f"M{mass}"
    n_label = f".bias_truth{truth_label}_fit{fit_label}_{cat_name}_{era}_{run_mode_label}_alt"
    combine_out = dest_mass_dir / f"higgsCombine{n_label}.FitDiagnostics.mH120.123456.root"
    fitdiag_out = dest_mass_dir / f"fitDiagnostics{n_label}.root"
    return combine_out.exists() and fitdiag_out.exists()


def select_debugging_masses(all_valid_masses, debug_masses_arg=None, target_count=10):
    """
    Select masses for debugging plots (B-only overlay and toy plots).
    If debug_masses_arg is specified (e.g. '0.5' or '0.5,1.2'), finds the closest valid mass point(s).
    Otherwise, subsamples ~target_count (default 10) evenly spaced mass points across the range.
    """
    if not all_valid_masses:
        return []

    sorted_masses = sorted(all_valid_masses)

    if debug_masses_arg:
        chosen = []
        for token in str(debug_masses_arg).split(","):
            token = token.strip()
            if not token:
                continue
            try:
                target_m = float(token)
            except ValueError:
                continue
            closest_m = min(sorted_masses, key=lambda m: abs(m - target_m))
            if abs(closest_m - target_m) < 0.2:
                if closest_m not in chosen:
                    chosen.append(closest_m)
        return sorted(chosen)

    if len(sorted_masses) <= target_count:
        return sorted_masses

    step = len(sorted_masses) / float(target_count)
    chosen_indices = [int(round(i * step)) for i in range(target_count)]
    chosen_indices = [min(max(idx, 0), len(sorted_masses) - 1) for idx in chosen_indices]
    chosen = []
    for idx in chosen_indices:
        m = sorted_masses[idx]
        if m not in chosen:
            chosen.append(m)
    return chosen


def extract_single_toy(src_toys_path, toy_idx, dst_single_toy_path):
    """
    Extract a single toy dataset (toy_{toy_idx}) from a multi-toy GenerateOnly file
    and save it as 'toys/toy_1' in a new ROOT file so Combine can fit it with -t 1.
    """
    import ROOT
    f_in = ROOT.TFile.Open(str(src_toys_path), "READ")
    if not f_in or f_in.IsZombie():
        return False
    toys_dir = f_in.Get("toys")
    if not toys_dir:
        f_in.Close()
        return False
    toy_obj = toys_dir.Get(f"toy_{toy_idx}")
    if not toy_obj:
        toy_obj = toys_dir.Get("toy_1")
        if not toy_obj:
            f_in.Close()
            return False

    toy_snap = toys_dir.Get(f"toy_{toy_idx}_snapshot") or toys_dir.Get("toy_1_snapshot")

    f_out = ROOT.TFile.Open(str(dst_single_toy_path), "RECREATE")
    out_dir = f_out.mkdir("toys")
    out_dir.cd()
    toy_clone = toy_obj.Clone("toy_1")
    toy_clone.Write("toy_1")
    if toy_snap:
        snap_clone = toy_snap.Clone("toy_1_snapshot")
        snap_clone.Write("toy_1_snapshot")
    f_out.Close()
    f_in.Close()
    return True


def ensure_single_toy_fit(
    workdir,
    cat_name,
    cat_id,
    era,
    region,
    mass,
    fit_tag_label,
    run_mode_label,
    truth_label,
    fit_name,
    fit_label,
    fit_idx,
    toys_file,
    toy_index,
    r_min=-80.0,
    r_max=80.0,
    freeze_parameters="",
    set_parameters="",
    caching=True,
):
    """
    Ensure that a single-toy FitDiagnostics ROOT file with shapes_fit_s exists for (truth, fit, toy_index).
    Returns path to the fitDiagnostics ROOT file, or None on failure.
    """
    import ROOT
    abs_workdir = os.path.abspath(workdir)
    n_label_toy = f".toyfit_truth{truth_label}_fit{fit_label}_{cat_name}_{era}_{run_mode_label}_toy{toy_index}_alt"
    toy_fitdiag_name = f"fitDiagnostics{n_label_toy}.root"
    toy_fitdiag_path = os.path.join(abs_workdir, toy_fitdiag_name)

    # Check caching if existing file already has shapes_fit_s
    if caching and os.path.exists(toy_fitdiag_path):
        tf_chk = ROOT.TFile.Open(toy_fitdiag_path, "READ")
        if tf_chk and not tf_chk.IsZombie():
            has_shapes = tf_chk.Get("shapes_fit_s") is not None
            tf_chk.Close()
            if has_shapes:
                return toy_fitdiag_path

    # Fit workspace path
    target_fit_ws = "chebyshev" if fit_label == "Envelope" else fit_name
    ws_cands = [
        os.path.join(abs_workdir, f"higgsCombine_{cat_name}{fit_tag_label}_{target_fit_ws}_{era}_Bonly.MultiDimFit.mH120.root"),
        os.path.join(abs_workdir, f"higgsCombine_{cat_name}_{target_fit_ws}_{era}_Bonly.MultiDimFit.mH120.root"),
    ]
    fit_ws_path = None
    for cand in ws_cands:
        if os.path.exists(cand):
            fit_ws_path = os.path.abspath(cand)
            break
    if not fit_ws_path:
        print(f"WARNING: Fit workspace missing: tried {ws_cands}")
        return None

    card_path = os.path.join(abs_workdir, f"Xee_ee_{cat_id}_{era}.txt")
    pdf_params = get_envelope_parameters(card_path, era)
    freeze_args = format_envelope_freeze_args(
        pdf_params, fit_idx, include_r0=False, extra_freeze=freeze_parameters, extra_set=set_parameters
    )

    # Extract single toy to local /tmp with absolute path
    single_toy_path = f"/tmp/tmp_single_toy_{cat_name}_{era}_{region}_M{mass:g}_{truth_label}_toy{toy_index}.root"
    ok = extract_single_toy(toys_file, toy_index, single_toy_path)
    if not ok:
        print(f"WARNING: Could not extract toy {toy_index} from {toys_file}")
        return None

    cmd_toy = [
        "combine", "-M", "FitDiagnostics",
        fit_ws_path,
    ] + freeze_args + [
        "--rMin", str(r_min),
        "--rMax", str(r_max),
        "--toysFile", single_toy_path,
        "-t", "1",
        "-n", n_label_toy,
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
    if fit_label == "Envelope":
        cmd_toy.append("--cminRunAllDiscreteCombinations")

    log_file = os.path.join(abs_workdir, f"toyfit_truth{truth_label}_fit{fit_label}_{era}_toy{toy_index}.log")
    try:
        section, _ = run_logged_command(cmd_toy, cwd=abs_workdir, timeout=600)
        with open(log_file, "w") as f_l:
            f_l.write(section)
    except Exception as e:
        print(f"WARNING: Single-toy FitDiagnostics failed for toy {toy_index} (M{mass}, {truth_label}, {fit_label}): {e}")

    if os.path.exists(single_toy_path):
        try:
            os.remove(single_toy_path)
        except OSError:
            pass

    if os.path.exists(toy_fitdiag_path):
        tf_chk = ROOT.TFile.Open(toy_fitdiag_path, "READ")
        if tf_chk and not tf_chk.IsZombie():
            has_shapes = tf_chk.Get("shapes_fit_s") is not None
            tf_chk.Close()
            if has_shapes:
                return toy_fitdiag_path

    print(f"WARNING: shapes_fit_s missing in {toy_fitdiag_path}")
    return None


# ============================================================================
# Main Entry Point
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="Sliding Window Bias Test Execution Script")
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
    parser.add_argument("--no_reweight", action="store_true", help="Do not use reweighting")
    parser.add_argument("--plot_only", action="store_true", help="Only generate plots")
    parser.add_argument("--data", action="store_true", help="Run on data instead of MC")
    parser.add_argument("--binned", action="store_true", help="Use binned datasets")
    parser.add_argument(
        "--eras",
        nargs="+",
        default=[],
        choices=["2022", "2022EE", "2023", "2023BPix", "allYears"],
        help="One or more eras to process",
    )
    parser.add_argument("--jobs", type=int, default=8, help="Number of parallel jobs")
    parser.add_argument("--no_caching", action="store_false", dest="caching", help="Disable caching")
    parser.add_argument(
        "--expectSignal",
        "--expectedSignal",
        dest="expectSignal",
        type=str,
        default="0.0",
        help="Signal strength injected during toy generation, or 'limits' to inject 50%% expected limit per mass point (default: 0.0)",
    )
    parser.add_argument(
        "--n_toys",
        "--ntoys",
        type=int,
        default=100,
        help="Number of toys per true background function (default: 100)",
    )
    parser.add_argument(
        "--rMin",
        type=float,
        default=-80.0,
        help="Minimum r in FitDiagnostics (default: -80)",
    )
    parser.add_argument(
        "--rMax",
        type=float,
        default=80.0,
        help="Maximum r in FitDiagnostics (default: 80)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=123456,
        help="RNG seed for toy generation (default: 123456)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=3600,
        help="Timeout in seconds for Combine FitDiagnostics jobs (default: 3600)",
    )
    parser.add_argument(
        "--mass_selector",
        default="",
        help="Optional mass selector: 'min:max' for range, or 'm1,m2,m3' for explicit points.",
    )
    parser.add_argument(
        "--freeze_parameters", "--freezeParameters",
        default="",
        help="Comma-separated list of parameter names to freeze in Combine fits",
    )
    parser.add_argument(
        "--set_parameters", "--setParameters",
        default="",
        help="Comma-separated list of parameter values to set in Combine fits (e.g. param1=0,param2=1)",
    )
    parser.add_argument(
        "--fit_envelope",
        action="store_true",
        help="Also run native Combine Envelope fit on toys as a 3rd model",
    )
    parser.add_argument(
        "--include_envelope",
        action="store_true",
        help="Include Envelope 3rd curve in summary plots",
    )
    parser.add_argument(
        "--debug_masses", "--debug-masses",
        default="",
        help="Comma-separated list of mass values (e.g. '0.5' or '0.5,1.2') to generate debugging plots for. If omitted, ~10 evenly spaced points are chosen.",
    )
    parser.add_argument(
        "--toy_index", "--toy-index",
        type=int,
        default=None,
        help="Specific toy index to use for toy+fit overlay plots. If omitted, a random toy index is sampled per mass.",
    )

    args = parser.parse_args()
    run_start = time.perf_counter()
    phase_durations = {}

    try:
        mass_selector = parse_mass_selector(args.mass_selector)
    except ValueError as e:
        print(f"ERROR: {e}")
        return 2

    is_limits_mode = (str(args.expectSignal).strip().lower() == "limits")
    if is_limits_mode:
        base_run_mode_label = "signal_injected_limits"
        expected_signal_float = None
    else:
        try:
            expected_signal_float = float(args.expectSignal)
            base_run_mode_label = get_run_mode_label(expected_signal_float)
        except ValueError:
            print(f"ERROR: Invalid --expectSignal value: '{args.expectSignal}'. Must be a float or 'limits'.")
            return 2

    run_mode_label = f"{base_run_mode_label}__{args.fit_tag}" if args.fit_tag else base_run_mode_label

    ALL_VALID_ERAS = ["2022", "2022EE", "2023", "2023BPix", "allYears"]
    regions = [r for r in args.regions if r in ["region0", "region1", "region2"]] if args.regions else ["region0"]
    eras = [e for e in args.eras if e in ALL_VALID_ERAS] if args.eras else ["2022"]

    folder_path = f"{args.folder_tag}/" if args.folder_tag else ""
    fit_tag_label = f"_{args.fit_tag}" if args.fit_tag else ""
    basedir = os.getcwd()

    print("=" * 80)
    print("SLIDING WINDOW BIAS STUDY PIPELINE")
    print("=" * 80)
    print(f"  Folder tag: {args.folder_tag if args.folder_tag else '(none)'}")
    print(f"  Tag: {args.tag if args.tag else '(none)'}")
    print(f"  Fit tag: {args.fit_tag if args.fit_tag else '(none)'}")
    print(f"  Data: {args.data}")
    print(f"  Binned: {args.binned}")
    print(f"  Eras: {', '.join(eras)}")
    print(f"  Regions: {', '.join(regions)}")
    print(f"  Category: {args.category}")
    print(f"  Caching: {args.caching}")
    print(f"  Injected signal r: {'limits (median expected limit per mass point)' if is_limits_mode else args.expectSignal}")
    print(f"  Toys per function: {args.n_toys}")
    print(f"  Fit range r: [{args.rMin}, {args.rMax}]")
    print(f"  Envelope models: {list(BKG_FUNCTION_LABELS.values())}")
    print(f"  Parallel jobs: {args.jobs}")
    print("=" * 80)

    configs = []
    for era in eras:
        for region in regions:
            input_folder = f"cards/{folder_path}cards_{region}"
            if args.no_reweight:
                input_folder += "_noReweight"
            if args.data:
                input_folder += "_data"
            if args.tag:
                input_folder += f"_{args.tag}"

            outfolder = f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{folder_path}fitDiagnostics_grid"
            if args.data:
                outfolder += "_data"
            elif not args.no_reweight:
                outfolder += "_reweight_categories"
            else:
                outfolder += "_noReweight"
            if args.tag:
                outfolder += f"_{args.tag}"
            outfolder += "/bias_test"

            configs.append({
                "era": era,
                "region": region,
                "input_folder": input_folder,
                "outfolder": outfolder,
            })

    all_jobs = []

    def run_plot_phase():
        print("\n" + "=" * 80)
        print("PHASE 5: Generating Bias Summaries and Toy Fit Plots")
        print("=" * 80 + "\n")
        phase5_start = time.perf_counter()

        era_to_outfolder = {}
        for cfg in configs:
            era_to_outfolder.setdefault(cfg["era"], cfg["outfolder"])

        # Run summary bias plotting script
        for era in eras:
            outfolder = era_to_outfolder[era]
            for cat_id in get_all_category_ids(args.category):
                cat_name = get_category_name(cat_id)
                cat_out = f"{outfolder}/{cat_name}_{era}/{run_mode_label}"
                Path(cat_out).mkdir(parents=True, exist_ok=True)

                if is_limits_mode:
                    era_jobs = [j for j in all_jobs if j["era"] == era and j["cat_name"] == cat_name]
                    signals_map = {f"{j['mass']:g}": j["expect_signal"] for j in era_jobs}
                    if not signals_map:
                        # If running with --plot_only, reconstruct signals_map from disk
                        mass_dirs = [d for d in Path(cat_out).iterdir() if d.is_dir() and d.name.startswith("M")]
                        for d in mass_dirs:
                            try:
                                mval = float(d.name[1:])
                                lim_val, _ = extract_expected_50_limit(
                                    mass=mval,
                                    era=era,
                                    cat_name=cat_name,
                                    workdir=None,
                                    outfolder=outfolder,
                                    fit_tag=args.fit_tag,
                                )
                                signals_map[f"{mval:g}"] = lim_val
                            except Exception:
                                pass
                    inj_json_path = Path(cat_out) / "injected_signals.json"
                    with open(inj_json_path, "w") as f_inj:
                        json.dump({
                            "is_limits_mode": True,
                            "era": era,
                            "category": cat_name,
                            "run_mode_label": run_mode_label,
                            "signals": signals_map,
                        }, f_inj, indent=2)

                plot_cmd = [
                    "python3",
                    f"{basedir}/scripts/utilities/plot_bias_test_result__slidingWindow.py",
                    "-i", cat_out,
                    "-o", cat_out,
                    "-c", cat_name,
                    "--era", era,
                    "--nominal_r", ("limits" if is_limits_mode else str(args.expectSignal)),
                    "-r",
                ] + regions

                if args.fit_tag:
                    plot_cmd.extend(["-t", args.fit_tag])
                if args.include_envelope or args.fit_envelope:
                    plot_cmd.append("--include_envelope")

                log_path = f"{cat_out}/bias_summary_{'_'.join(regions)}{fit_tag_label}.log"
                print(f"Plotting bias summary for {cat_name} {era} {regions} -> {cat_out}")
                with open(log_path, "w") as f:
                    subprocess.run(plot_cmd, stdout=f, stderr=subprocess.STDOUT)

        # ====================================================================
        # Debugging Plots: B-only Fit Overlays & Toy+Fit Overlays
        # ====================================================================
        for cfg in configs:
            era = cfg["era"]
            region = cfg["region"]
            input_folder = cfg["input_folder"]
            outfolder = cfg["outfolder"]
            ee_input_dir = Path(input_folder) / "ee"
            if not ee_input_dir.exists():
                continue

            for cat_id in get_all_category_ids(args.category):
                cat_name = get_category_name(cat_id)
                cat_out_base = f"{outfolder}/{cat_name}_{era}/{run_mode_label}"
                bonly_out = f"{cat_out_base}/bonly_fits"
                toy_out = f"{cat_out_base}/toy_fits"
                Path(bonly_out).mkdir(parents=True, exist_ok=True)
                Path(toy_out).mkdir(parents=True, exist_ok=True)

                mass_dirs = [d for d in ee_input_dir.iterdir() if d.is_dir() and d.name.replace(".", "").replace("-", "").isdigit()]
                mass_range = get_mass_range(region)
                valid_masses = []
                for d in mass_dirs:
                    try:
                        mval = float(d.name)
                        if mass_range["min_limit"] <= mval <= mass_range["max_limit"] and mass_is_selected(mval, mass_selector):
                            valid_masses.append((mval, d))
                    except ValueError:
                        continue
                valid_masses.sort(key=lambda x: x[0])

                if not valid_masses:
                    continue

                all_mvals = [m for m, _ in valid_masses]
                debug_masses = select_debugging_masses(all_mvals, debug_masses_arg=args.debug_masses, target_count=10)
                selected_pairs = [(m, d) for m, d in valid_masses if m in debug_masses]

                print(
                    f"\nDebugging plots for {cat_name} {era} {region}: selected {len(selected_pairs)} masses: "
                    f"{', '.join([f'M{m:g}' for m, _ in selected_pairs])}"
                )

                # 1. B-only Fit Overlay Plots
                for sel_mass, local_mass_dir in selected_pairs:
                    mass_str = f"{sel_mass:g}"
                    bonly_cmd = [
                        "python3",
                        f"{basedir}/scripts/utilities/plot_bonly_overlay__slidingWindow.py",
                        "-i", str(local_mass_dir),
                        "-o", bonly_out,
                        "-m", mass_str,
                        "-c", cat_name,
                        "-e", era,
                        "-r", region,
                    ]
                    if args.fit_tag:
                        bonly_cmd.extend(["-t", args.fit_tag])

                    bonly_log = f"{bonly_out}/bonly_overlay_{cat_name}_{region}_{era}_M{mass_str}{fit_tag_label}.log"
                    with open(bonly_log, "w") as f_b:
                        subprocess.run(bonly_cmd, stdout=f_b, stderr=subprocess.STDOUT)

                # 2. Toy + S+B Fit Plots
                selected_txt = Path(toy_out) / f"toy_fit_selected_masses_{region}{fit_tag_label}.txt"
                with open(selected_txt, "w") as sf:
                    sf.write(f"Run mode: {run_mode_label}\n")
                    sf.write(f"Category: {cat_name}\n")
                    sf.write(f"Era: {era}\n")
                    sf.write(f"Region: {region}\n")
                    sf.write("Selected masses and toys for toy+fit plotting:\n")

                for sel_mass, local_mass_dir in selected_pairs:
                    mass_str = f"{sel_mass:g}"

                    # Determine toy index: user-specified or randomly chosen per mass
                    if args.toy_index is not None:
                        sel_toy_idx = int(args.toy_index)
                    else:
                        rng = random.Random(args.seed + int(round(sel_mass * 100)))
                        sel_toy_idx = rng.randint(1, max(1, min(args.n_toys, 50)))

                    with open(selected_txt, "a") as sf:
                        sf.write(f"  - M{sel_mass:g}: toy_{sel_toy_idx}\n")

                    for truth_idx, truth_name in BKG_FUNCTION_NAMES.items():
                        truth_label = BKG_FUNCTION_LABELS[truth_name]
                        toy_cands = [
                            local_mass_dir / f"higgsCombine.toys_true{truth_label}_{cat_name}_{era}_{run_mode_label}.GenerateOnly.mH120.*.root",
                            local_mass_dir / f"higgsCombine.toys_true{truth_label}_{cat_name}_{era}_{base_run_mode_label}.GenerateOnly.mH120.*.root",
                            local_mass_dir / f"higgsCombine.toys_true{truth_label}_{cat_name}_{era}_*.GenerateOnly.mH120.*.root",
                        ]
                        toy_matches = []
                        for tc in toy_cands:
                            matches = sorted(glob.glob(str(tc)), key=os.path.getmtime, reverse=True)
                            if matches:
                                toy_matches = matches
                                break
                        if not toy_matches:
                            print(f"WARNING: No toys found for M{mass_str} truth {truth_label} in {local_mass_dir}")
                            continue
                        toys_file = toy_matches[0]

                        fit_candidates = [
                            (fit_idx, fit_name, BKG_FUNCTION_LABELS[fit_name]) for fit_idx, fit_name in BKG_FUNCTION_NAMES.items()
                        ]
                        if args.fit_envelope:
                            fit_candidates.append((None, "envelope", "Envelope"))

                        toy_candidates_to_try = [sel_toy_idx]
                        if args.toy_index is None:
                            toy_candidates_to_try.extend([(sel_toy_idx + i - 1) % 50 + 1 for i in range(1, 6)])

                        chosen_toy_idx = None
                        sb_files = []
                        fit_labels = []

                        for test_toy_idx in toy_candidates_to_try:
                            candidate_sb_files = []
                            candidate_fit_labels = []
                            all_ok = True
                            for fit_idx, fit_name, fit_lbl in fit_candidates:
                                fitdiag_file = ensure_single_toy_fit(
                                    workdir=str(local_mass_dir),
                                    cat_name=cat_name,
                                    cat_id=cat_id,
                                    era=era,
                                    region=region,
                                    mass=sel_mass,
                                    fit_tag_label=fit_tag_label,
                                    run_mode_label=run_mode_label,
                                    truth_label=truth_label,
                                    fit_name=fit_name,
                                    fit_label=fit_lbl,
                                    fit_idx=fit_idx,
                                    toys_file=toys_file,
                                    toy_index=test_toy_idx,
                                    r_min=args.rMin,
                                    r_max=args.rMax,
                                    freeze_parameters=args.freeze_parameters,
                                    set_parameters=args.set_parameters,
                                    caching=args.caching,
                                )
                                if fitdiag_file and os.path.exists(fitdiag_file):
                                    candidate_sb_files.append(str(fitdiag_file))
                                    candidate_fit_labels.append(fit_lbl)
                                else:
                                    all_ok = False
                                    break
                            if all_ok and len(candidate_sb_files) == len(fit_candidates):
                                chosen_toy_idx = test_toy_idx
                                sb_files = candidate_sb_files
                                fit_labels = candidate_fit_labels
                                break

                        if not sb_files or chosen_toy_idx is None:
                            print(f"WARNING: No valid S+B fit shapes for M{mass_str} truth {truth_label} in {era}")
                            continue

                        toy_plot_cmd = [
                            "python3",
                            f"{basedir}/scripts/utilities/plot_toy_fit.py",
                            "--toy-file", str(toys_file),
                            "--sb-files",
                        ] + sb_files + [
                            "--fit-labels", *fit_labels,
                            "--toy-index", str(chosen_toy_idx),
                            "--category", cat_name,
                            "--era", era,
                            "--region", region,
                            "--mass", mass_str,
                            "--truth-label", truth_label,
                            "--run-label", base_run_mode_label,
                            "-o", toy_out,
                        ]
                        if args.fit_tag:
                            toy_plot_cmd.extend(["-t", args.fit_tag])

                        toy_plot_log = f"{toy_out}/toy_fit_{region}_M{mass_str}_truth{truth_label}_toy{chosen_toy_idx}_{run_mode_label}{fit_tag_label}.log"
                        with open(toy_plot_log, "w") as f_toy:
                            subprocess.run(toy_plot_cmd, stdout=f_toy, stderr=subprocess.STDOUT)

        phase_durations["phase5_plots"] = time.perf_counter() - phase5_start
        print(f"PHASE 5 elapsed: {format_duration(phase_durations['phase5_plots'])}")

    if args.plot_only:
        print("Plot-only mode enabled: skipping fit & toy generation phases")
        run_plot_phase()
        return 0

    # ========================================================================
    # PHASE 1: Collect B-only fit jobs for every mass point in sliding window
    # ========================================================================
    print("\n" + "=" * 80)
    print("PHASE 1: Collecting B-only fit jobs across sliding windows")
    print("=" * 80)
    phase1_start = time.perf_counter()

    all_jobs = []
    for config in configs:
        era = config["era"]
        region = config["region"]
        input_folder = config["input_folder"]
        ee_dir = Path(input_folder) / "ee"

        if not ee_dir.exists():
            print(f"  WARNING: Directory does not exist: {ee_dir}")
            continue

        mass_range = get_mass_range(region)
        mass_dirs = [d for d in ee_dir.iterdir() if d.is_dir() and d.name.replace(".", "").replace("-", "").isdigit()]
        mass_dirs = sorted(mass_dirs, key=lambda d: float(d.name))

        for cat_id in get_all_category_ids(args.category):
            cat_name = get_category_name(cat_id)
            txt_file = f"Xee_ee_{cat_id}_{era}.txt"
            root_file = f"Xee_ee_{cat_id}_{era}.root"

            for mass_dir in mass_dirs:
                mass = float(mass_dir.name)
                if mass < mass_range["min_limit"] or mass > mass_range["max_limit"]:
                    continue
                if not mass_is_selected(mass, mass_selector):
                    continue
                if not (mass_dir / txt_file).exists():
                    if era == "allYears":
                        all_years = ["2022", "2022EE", "2023", "2023BPix"]
                        year_card_names = [f"Xee_ee_{cat_id}_{y}.txt" for y in all_years]
                        if all((mass_dir / y).exists() for y in year_card_names):
                            combine_cards_cmd = ["combineCards.py"] + year_card_names
                            try:
                                with open(mass_dir / txt_file, "w") as f:
                                    subprocess.run(combine_cards_cmd, cwd=str(mass_dir.resolve()), stdout=f, check=True)
                            except Exception as e:
                                print(f"Warning: Failed to create allYears card at M{mass}: {e}")
                                continue
                        else:
                            continue
                    else:
                        continue

                if is_limits_mode:
                    injected_mu, limit_file_path = extract_expected_50_limit(
                        mass=mass,
                        era=era,
                        cat_name=cat_name,
                        workdir=str(mass_dir.resolve()),
                        outfolder=config["outfolder"],
                        fit_tag=args.fit_tag,
                    )
                    job_expect_signal = injected_mu
                else:
                    job_expect_signal = expected_signal_float

                all_jobs.append({
                    "workdir": str(mass_dir.resolve()),
                    "txt_file": txt_file,
                    "root_file": root_file,
                    "cat_id": cat_id,
                    "cat_name": cat_name,
                    "era": era,
                    "region": region,
                    "mass": mass,
                    "fit_tag_label": fit_tag_label,
                    "run_mode_label": run_mode_label,
                    "n_toys": args.n_toys,
                    "caching": args.caching,
                    "expect_signal": job_expect_signal,
                    "is_limits_mode": is_limits_mode,
                    "seed": args.seed,
                    "r_min": args.rMin,
                    "r_max": args.rMax,
                    "freeze_parameters": args.freeze_parameters,
                    "set_parameters": args.set_parameters,
                    "basedir": basedir,
                })

    phase_durations["phase1_collect"] = time.perf_counter() - phase1_start
    print(f"Collected {len(all_jobs)} sliding-window mass points")
    print(f"PHASE 1 elapsed: {format_duration(phase_durations['phase1_collect'])}")

    if is_limits_mode and all_jobs:
        print("\n" + "=" * 80)
        print("INJECTED SIGNAL VALUES (50% EXPECTED LIMITS) PER MASS POINT:")
        print("=" * 80)
        for job in all_jobs:
            print(f"  M{job['mass']:<5g} | Era: {job['era']:<8} | Region: {job['region']:<8} | Injected r = {job['expect_signal']:.4f}")
        signals = [j["expect_signal"] for j in all_jobs]
        print(f">> Overall tested range: [{min(signals):.4f}, {max(signals):.4f}] (mean: {sum(signals)/len(signals):.4f})")
        print("=" * 80 + "\n")

    if not all_jobs:
        print("No valid mass points found!")
        return 0

    # ========================================================================
    # PHASE 2: Run B-only MultiDimFit per mass point
    # ========================================================================
    print("\n" + "=" * 80)
    print(f"PHASE 2: Running B-only fits ({len(all_jobs)} mass points x {len(BKG_FUNCTION_NAMES)} functions) on {args.jobs} workers")
    print("=" * 80 + "\n")
    phase2_start = time.perf_counter()

    bkg_completed = 0
    bkg_failed = 0
    successful_bkg_jobs = []

    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        futures = {executor.submit(run_bkg_fits_job, job): job for job in all_jobs}
        for future in as_completed(futures):
            job = futures[future]
            try:
                success, msg = future.result()
                if success:
                    bkg_completed += 1
                    successful_bkg_jobs.append(job)
                    if bkg_completed % 10 == 0 or bkg_completed == len(all_jobs):
                        print(f"B-only progress: {bkg_completed}/{len(all_jobs)} completed ({bkg_failed} failed)")
                else:
                    bkg_failed += 1
                    print(f"FAILED B-only fit: {msg}")
            except Exception as e:
                bkg_failed += 1
                print(f"EXCEPTION B-only fit {job['cat_name']} M{job['mass']} ({job['era']}, {job['region']}): {e}")

    print(f"PHASE 2 complete: {bkg_completed} completed, {bkg_failed} failed")
    phase_durations["phase2_bkg_fits"] = time.perf_counter() - phase2_start
    print(f"PHASE 2 elapsed: {format_duration(phase_durations['phase2_bkg_fits'])}")

    # ========================================================================
    # PHASE 3: Generate toys per mass point from snapshots
    # ========================================================================
    print("\n" + "=" * 80)
    print(f"PHASE 3: Generating frequentist toys ({len(successful_bkg_jobs)} mass points x {len(BKG_FUNCTION_NAMES)} truth models)")
    print("=" * 80 + "\n")
    phase3_start = time.perf_counter()

    toys_completed = 0
    toys_failed = 0
    successful_toy_jobs = []

    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        futures = {executor.submit(run_generate_toys_job, job): job for job in successful_bkg_jobs}
        for future in as_completed(futures):
            job = futures[future]
            try:
                success, msg = future.result()
                if success:
                    toys_completed += 1
                    successful_toy_jobs.append(job)
                    if toys_completed % 10 == 0 or toys_completed == len(successful_bkg_jobs):
                        print(f"Toys progress: {toys_completed}/{len(successful_bkg_jobs)} completed ({toys_failed} failed)")
                else:
                    toys_failed += 1
                    print(f"FAILED toy generation: {msg}")
            except Exception as e:
                toys_failed += 1
                print(f"EXCEPTION toys {job['cat_name']} M{job['mass']} ({job['era']}, {job['region']}): {e}")

    print(f"PHASE 3 complete: {toys_completed} completed, {toys_failed} failed")
    phase_durations["phase3_toys"] = time.perf_counter() - phase3_start
    print(f"PHASE 3 elapsed: {format_duration(phase_durations['phase3_toys'])}")

    # ========================================================================
    # PHASE 4: Run S+B fits for all (truth, fit) combinations on each mass point
    # ========================================================================
    print("\n" + "=" * 80)
    print("PHASE 4: Running S+B fits on mass-point toys")
    print("=" * 80 + "\n")
    phase4_start = time.perf_counter()

    sb_subjobs = []
    cfg_lookup = {(cfg["era"], cfg["region"]): cfg["outfolder"] for cfg in configs}

    for job in successful_toy_jobs:
        era = job["era"]
        region = job["region"]
        mass = job["mass"]
        workdir = job["workdir"]
        cat_name = job["cat_name"]
        cat_id = job["cat_id"]
        outfolder = cfg_lookup.get((era, region), "")

        # Look for the generated toys for each truth model
        for truth_idx, truth_name in BKG_FUNCTION_NAMES.items():
            truth_label = BKG_FUNCTION_LABELS[truth_name]
            toy_pattern = os.path.join(
                workdir,
                f"higgsCombine.toys_true{truth_label}_{cat_name}_{era}_{run_mode_label}.GenerateOnly.mH120.*.root",
            )
            toy_matches = sorted(glob.glob(toy_pattern), key=os.path.getmtime, reverse=True)
            if not toy_matches:
                continue
            toys_file = toy_matches[0]

            fit_models = list(BKG_FUNCTION_NAMES.items())
            if args.fit_envelope:
                fit_models.append((None, "envelope"))

            for fit_idx, fit_name in fit_models:
                fit_label = "Envelope" if fit_idx is None else BKG_FUNCTION_LABELS[fit_name]
                sb_subjobs.append({
                    "workdir": workdir,
                    "cat_id": cat_id,
                    "cat_name": cat_name,
                    "era": era,
                    "region": region,
                    "mass": mass,
                    "fit_tag_label": fit_tag_label,
                    "run_mode_label": job.get("run_mode_label", run_mode_label),
                    "fit_toys": args.n_toys,
                    "outfolder": outfolder,
                    "caching": args.caching,
                    "expect_signal": job["expect_signal"],
                    "is_limits_mode": job.get("is_limits_mode", False),
                    "truth_idx": truth_idx,
                    "truth_name": truth_name,
                    "truth_label": truth_label,
                    "fit_idx": fit_idx,
                    "fit_name": fit_name,
                    "fit_label": fit_label,
                    "toys_file": toys_file,
                    "single_toy_only": False,
                    "r_min": args.rMin,
                    "r_max": args.rMax,
                    "timeout": args.timeout,
                    "freeze_parameters": args.freeze_parameters,
                    "set_parameters": args.set_parameters,
                    "root_file": job["root_file"],
                })

    print(f"Total fine-grained S+B fit subjobs queued: {len(sb_subjobs)}")

    sb_to_run = []
    sb_cached_count = 0
    for subjob in sb_subjobs:
        if is_sb_subjob_cached(subjob):
            sb_cached_count += 1
        else:
            sb_to_run.append(subjob)

    if sb_cached_count > 0:
        print(f"  {sb_cached_count} S+B subjobs using cached results")
    if sb_to_run:
        print(f"  {len(sb_to_run)} S+B subjobs to compute")

    sb_completed = 0
    sb_failed = 0

    if sb_to_run:
        with ThreadPoolExecutor(max_workers=args.jobs) as executor:
            futures = {executor.submit(run_sb_single_fit_subjob, subjob): subjob for subjob in sb_to_run}
            for future in as_completed(futures):
                subjob = futures[future]
                try:
                    success, msg = future.result()
                    if success:
                        sb_completed += 1
                        if sb_completed % 20 == 0 or sb_completed == len(sb_to_run):
                            print(f"S+B progress: {sb_completed}/{len(sb_to_run)} completed ({sb_failed} failed)")
                    else:
                        sb_failed += 1
                        print(f"FAILED sb-fit: {msg}")
                except Exception as e:
                    sb_failed += 1
                    print(
                        f"EXCEPTION sb-fit truth {subjob['truth_label']} fit {subjob['fit_label']} "
                        f"M{subjob['mass']} ({subjob['era']}, {subjob['region']}): {e}"
                    )

    print(f"PHASE 4 complete: {sb_completed} computed, {sb_cached_count} cached, {sb_failed} failed")
    phase_durations["phase4_sb_fits"] = time.perf_counter() - phase4_start
    print(f"PHASE 4 elapsed: {format_duration(phase_durations['phase4_sb_fits'])}")

    # ========================================================================
    # PHASE 5: Plotting
    # ========================================================================
    run_plot_phase()

    total_elapsed = time.perf_counter() - run_start
    print("\n" + "=" * 80)
    print("ALL PHASES COMPLETED")
    print(f"  Total runtime: {format_duration(total_elapsed)}")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
