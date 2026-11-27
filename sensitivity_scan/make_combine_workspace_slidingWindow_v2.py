#!/usr/bin/env python3
"""
Sliding-Window Combine Workspace and Datacard Generator (v2).
Implements:
- Input: Full-spectrum binned datasets (0.3 - 20 GeV in 5 MeV bins) from 261106
- Dynamic sliding window containing 95% signal envelope from tabella_SR_CR_5MeV.csv / records.json
- Non-resonant background in SR: 6th degree Chebyshev polynomial (extensible)
- Simultaneous Control Regions (CRs) for resonances (omega_phi, charmonium, upsilon)
  - Preliminary fit once per era/CR to freeze resonance mean, sigma, and CR continuum shape
  - Double Crystal Ball models for ALL resonances (including J/psi) with tail parameters fixed to signal model formulas
  - Resonant tail leakages into SR via acceptance transfer factors
  - Exact analytic C0 event density continuity constraint ONLY when SR and CR are contiguous
- Partitioned into region0, region1, region2 without overlaps for full downstream compatibility
"""

import os
import sys
import json
import math
import shutil
import argparse
import subprocess
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
from typing import Any, Optional, Union, List, Dict
import ROOT as R

# Ensure CMSSW / Combine libraries are available
R.gROOT.SetBatch(True)
R.RooMsgService.instance().setGlobalKillBelow(R.RooFit.WARNING)

# Import CR fitting utility and region definitions
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from scripts.utilities.fit_cr_regions import CR_DEFINITIONS, LUMI_MAP, get_or_run_cr_fit, get_tails_from_workspace, build_cr_definitions, reload_cr_definitions
from scripts.utilities.cr_definitions import get_cr_definitions, set_cr_definitions_file
from scripts.utilities.region_definitions import (
    get_mass_region,
    get_region_mass_ranges,
    load_region_config,
    resolve_config_path,
    backup_region_config,
)

RECORDS_PATH = SCRIPT_DIR / "../astra_sensitivity/sliding-window/scan_261106/records.json"
CSV_PATH = SCRIPT_DIR / "../astra_sensitivity/sliding-window/docs/tabella_SR_CR_5MeV.csv"

# Non-overlapping mass partitioning loaded dynamically from region_definitions.json
REGION_MASS_RANGES = get_region_mass_ranges()

def parse_mass_selector(selector):
    """Parse mass selection syntax.

    Supported syntax:
      - "min:max" for an inclusive mass range
      - "m1,m2,m3" for an explicit list of mass points
      - "m" for a single mass point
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

def load_sliding_window_records(input_path=None):
    """
    Load and parse sliding window records from JSON or CSV.
    Supports:
      - .json file (list of records with 'eligible', 'mass', 'sr_segments', 'selected_CRs')
      - .csv file (table with columns 'Massa [GeV]', 'SR effettiva [GeV]', 'CR scelte')
      - directory containing records.json or tabella_SR_CR_5MeV.csv
    If input_path is not specified, falls back to default reference files:
      - RECORDS_PATH (JSON)
      - CSV_PATH (CSV)
    """
    p = None
    if input_path:
        p = Path(input_path)
        if p.is_dir():
            if (p / "records.json").exists():
                p = p / "records.json"
            elif (p / "tabella_SR_CR_5MeV.csv").exists():
                p = p / "tabella_SR_CR_5MeV.csv"
            else:
                raise FileNotFoundError(f"Directory {p} contains neither records.json nor tabella_SR_CR_5MeV.csv")
        if not p.exists():
            raise FileNotFoundError(f"Specified window definitions file not found: {p}")
    else:
        if RECORDS_PATH.exists():
            p = RECORDS_PATH
        elif CSV_PATH.exists():
            p = CSV_PATH
        else:
            raise FileNotFoundError(f"Could not find default sliding window definitions in {RECORDS_PATH} or {CSV_PATH}")

    print(f">> Loading sliding window definitions from: {p}")

    if p.suffix == ".json":
        data = json.loads(p.read_text())
        recs = [r for r in data if r.get("eligible", False)]
        return {round(float(r["mass"]), 2): r for r in recs}
    elif p.suffix == ".csv":
        import csv
        recs = {}
        with open(p, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                m = round(float(row["Massa [GeV]"]), 2)
                # Parse SR effective
                sr_text = row["SR effettiva [GeV]"].replace(" ", "").split("∪")
                sr_segs = []
                for seg in sr_text:
                    parts = seg.split("–")
                    sr_segs.append([float(parts[0]), float(parts[1])])
                # Parse CRs
                crs = [c.strip() for c in row["CR scelte"].split(",") if c.strip()]
                recs[m] = {
                    "eligible": True,
                    "mass": m,
                    "sr_segments": sr_segs,
                    "selected_CRs": crs,
                }
        return recs
    else:
        raise ValueError(f"Unsupported file format for window definitions: {p} (expected .json or .csv)")


def is_cr_flag_enabled(cr_name: str, flag_val: Any) -> bool:
    """Determine whether a flag is enabled for a specific CR.
    Supports bool, None, str ('all', 'true', cr_name), and list/tuple/set."""
    if flag_val is None:
        return False
    if isinstance(flag_val, bool):
        return flag_val
    if isinstance(flag_val, str):
        s = flag_val.strip().lower()
        if s in ["all", "true", "yes", "1"]:
            return True
        if s in ["none", "false", "no", "0", ""]:
            return False
        return cr_name.lower() == s
    if isinstance(flag_val, (list, tuple, set)):
        items = [str(x).strip().lower() for x in flag_val]
        if len(items) == 0 or "all" in items or "true" in items:
            return True
        return cr_name.lower() in items
    return False


def build_datacard_for_mass(
    mass,
    era,
    record,
    dataset_path,
    cr_fit_cache,
    outfolder,
    sr_degree=4,
    envelope=False,
    bkg_type="chebyshev",
    signal_multiplier=1.0,
    with_syst=True,
    data=True,
    binned=True,
    no_c0=None,
    c1=None,
    float_cr_bkg=None,
    no_cr=False,
    no_cr_channels=False,
):
    """
    Construct workspace and datacard for a single mass point and era.
    """
    m_val = float(mass)
    mass_str = f"{m_val:.1f}" if round(m_val, 1) == round(m_val, 2) else f"{m_val:.2f}"
    region = get_mass_region(m_val)

    sr_segs = record["sr_segments"]
    sr_lo, sr_hi = sr_segs[0][0], sr_segs[0][1]
    sr_len = sr_hi - sr_lo
    bw = 0.005
    sr_nbins = int(round(sr_len / bw))

    selected_crs = [] if no_cr else record["selected_CRs"]
    cr_for_channels = [] if (no_cr or no_cr_channels) else selected_crs

    # Open base input dataset
    f_in = R.TFile.Open(dataset_path, "READ")
    if not f_in or f_in.IsZombie():
        raise FileNotFoundError(f"Cannot open dataset file: {dataset_path}")
    w_in = f_in.Get("w")
    m_orig = w_in.var("mass")
    d_orig = w_in.data("data_obs")

    # Target workspace
    ws = R.RooWorkspace("w")
    keep = []

    def _imp(obj):
        getattr(ws, "import")(obj, R.RooFit.RecycleConflictNodes(), R.RooFit.Silence())

    def _imp_data(d):
        getattr(ws, "import")(d)

    # 1. Slice SR data
    mass_sr = R.RooRealVar(f"mass_SR_{era}", f"m(e^{{+}}e^{{-}}) [GeV]", (sr_lo + sr_hi) / 2.0, sr_lo, sr_hi)
    mass_sr.setBins(sr_nbins)
    _imp(mass_sr)

    d_sr = R.RooDataHist(f"data_obs_ch_SR_{era}", f"data_obs_ch_SR_{era}", R.RooArgList(mass_sr))
    for i in range(sr_nbins):
        val = sr_lo + (i + 0.5) * bw
        m_orig.setVal(val)
        wt = d_orig.weight(R.RooArgSet(m_orig))
        mass_sr.setVal(val)
        d_sr.add(R.RooArgSet(mass_sr), wt)
    _imp_data(d_sr)

    # 2. Slice CR data and setup CR observables
    cr_mass_vars = {}
    cr_data_hists = {}
    cr_contiguous = None

    for cr in cr_for_channels:
        cr_cfg = CR_DEFINITIONS[cr]
        clo, chi = cr_cfg["low"], cr_cfg["high"]
        clen = chi - clo
        cnbins = int(round(clen / bw))

        m_cr_var = R.RooRealVar(f"mass_CR_{cr}_{era}", f"m(e^{{+}}e^{{-}}) [GeV]", (clo + chi) / 2.0, clo, chi)
        m_cr_var.setBins(cnbins)
        _imp(m_cr_var)
        cr_mass_vars[cr] = m_cr_var

        d_cr_hist = R.RooDataHist(f"data_obs_ch_CR_{cr}_{era}", f"data_obs_ch_CR_{cr}_{era}", R.RooArgList(m_cr_var))
        for i in range(cnbins):
            val = clo + (i + 0.5) * bw
            m_orig.setVal(val)
            wt = d_orig.weight(R.RooArgSet(m_orig))
            m_cr_var.setVal(val)
            d_cr_hist.add(R.RooArgSet(m_cr_var), wt)
        _imp_data(d_cr_hist)
        cr_data_hists[cr] = d_cr_hist

        # Check contiguity with SR
        c0_disabled = is_cr_flag_enabled(cr, no_c0)
        if not c0_disabled and (abs(sr_lo - chi) < 1e-4 or abs(sr_hi - clo) < 1e-4):
            cr_contiguous = cr

    # 3. Non-resonant background in CRs
    cr_bkg_pdfs = {}
    cr_bkg_norms = {}
    cr_bkg_shape_vars = {}

    for cr in cr_for_channels:
        cr_fit = cr_fit_cache[cr]
        cr_cfg = CR_DEFINITIONS[cr]
        m_cr_var = cr_mass_vars[cr]
        c_type = cr_cfg.get("continuum_type", "constant").lower()
        clo, chi = cr_cfg["low"], cr_cfg["high"]
        clen = chi - clo
        float_this_cr_bkg = is_cr_flag_enabled(cr, float_cr_bkg)

        if c_type == "exponential":
            slope_val = cr_fit["continuum"]["slope"]
            if float_this_cr_bkg:
                slope_var = R.RooRealVar(f"slope_{cr}_{era}", f"slope_{cr}_{era}", slope_val, slope_val - 5.0, slope_val + 5.0)
            else:
                slope_var = R.RooConstVar(f"slope_{cr}_{era}", "", slope_val)
            keep.append(slope_var)
            cr_bkg_shape_vars[cr] = [slope_var]
            bkg_cr_pdf = R.RooExponential(f"bkg_ch_CR_{cr}_{era}", f"bkg_ch_CR_{cr}_{era}", m_cr_var, slope_var)
        elif c_type in ["logpoly2", "logpol2"]:
            a1_val = cr_fit["continuum"].get("a1", 0.0)
            a2_val = cr_fit["continuum"].get("a2", 0.0)
            if float_this_cr_bkg:
                a1_var = R.RooRealVar(f"a1_CR_{cr}_{era}", f"a1_CR_{cr}_{era}", a1_val, -15.0, 15.0)
                a2_var = R.RooRealVar(f"a2_CR_{cr}_{era}", f"a2_CR_{cr}_{era}", a2_val, -15.0, 15.0)
            else:
                a1_var = R.RooConstVar(f"a1_CR_{cr}_{era}", "", a1_val)
                a2_var = R.RooConstVar(f"a2_CR_{cr}_{era}", "", a2_val)
            keep.extend([a1_var, a2_var])
            cr_bkg_shape_vars[cr] = [a1_var, a2_var]
            t_expr = f"((2.0*(@0 - {clo:.12f})/{clen:.12f}) - 1.0)"
            formula_logpoly2 = f"exp(@1*{t_expr} + @2*pow({t_expr}, 2))"
            bkg_cr_pdf = R.RooGenericPdf(f"bkg_ch_CR_{cr}_{era}", f"bkg_ch_CR_{cr}_{era}", formula_logpoly2, R.RooArgList(m_cr_var, a1_var, a2_var))
        elif c_type in ["logpoly3", "logpol3"]:
            a1_val = cr_fit["continuum"].get("a1", 0.0)
            a2_val = cr_fit["continuum"].get("a2", 0.0)
            a3_val = cr_fit["continuum"].get("a3", 0.0)
            if float_this_cr_bkg:
                a1_var = R.RooRealVar(f"a1_CR_{cr}_{era}", f"a1_CR_{cr}_{era}", a1_val, -15.0, 15.0)
                a2_var = R.RooRealVar(f"a2_CR_{cr}_{era}", f"a2_CR_{cr}_{era}", a2_val, -15.0, 15.0)
                a3_var = R.RooRealVar(f"a3_CR_{cr}_{era}", f"a3_CR_{cr}_{era}", a3_val, -15.0, 15.0)
            else:
                a1_var = R.RooConstVar(f"a1_CR_{cr}_{era}", "", a1_val)
                a2_var = R.RooConstVar(f"a2_CR_{cr}_{era}", "", a2_val)
                a3_var = R.RooConstVar(f"a3_CR_{cr}_{era}", "", a3_val)
            keep.extend([a1_var, a2_var, a3_var])
            cr_bkg_shape_vars[cr] = [a1_var, a2_var, a3_var]
            t_expr = f"((2.0*(@0 - {clo:.12f})/{clen:.12f}) - 1.0)"
            formula_logpoly3 = f"exp(@1*{t_expr} + @2*pow({t_expr}, 2) + @3*pow({t_expr}, 3))"
            bkg_cr_pdf = R.RooGenericPdf(f"bkg_ch_CR_{cr}_{era}", f"bkg_ch_CR_{cr}_{era}", formula_logpoly3, R.RooArgList(m_cr_var, a1_var, a2_var, a3_var))
        else:  # flat constant
            cr_bkg_shape_vars[cr] = []
            bkg_cr_pdf = R.RooPolynomial(f"bkg_ch_CR_{cr}_{era}", f"bkg_ch_CR_{cr}_{era}", m_cr_var, R.RooArgList())

        keep.append(bkg_cr_pdf)
        _imp(bkg_cr_pdf)
        cr_bkg_pdfs[cr] = bkg_cr_pdf

        n_cr_yield = max(cr_fit["continuum"]["yield"], 1.0)
        norm_cr = R.RooRealVar(f"norm_CR_{cr}_dy_{era}", f"norm_CR_{cr}_dy_{era}", 1.0, 0.0, 5.0)
        _imp(norm_cr)
        cr_bkg_norms[cr] = norm_cr

    # 4. Non-resonant background in SR (Chebyshev and/or Log-polynomial)
    sr_is_right = False
    m_boundary = None
    anchor = 0.0
    mu_c1_var = None
    P_cr_var = None
    I_cr_var = None
    c1_active = False

    if cr_contiguous is not None:
        cont_cr_cfg = CR_DEFINITIONS[cr_contiguous]
        clo, chi = cont_cr_cfg["low"], cont_cr_cfg["high"]
        clen = chi - clo
        m_boundary = sr_lo if abs(sr_lo - chi) < 1e-4 else sr_hi
        sr_is_right = abs(sr_lo - chi) < 1e-4  # CR is left, SR is right
        anchor = -1.0 if sr_is_right else 1.0
        t_bnd = 1.0 if sr_is_right else -1.0
        c_type = cont_cr_cfg.get("continuum_type", "constant").lower()
        c1_active = is_cr_flag_enabled(cr_contiguous, c1)
        float_cont_cr_bkg = is_cr_flag_enabled(cr_contiguous, float_cr_bkg)

        if c_type == "exponential":
            slope_var = cr_bkg_shape_vars[cr_contiguous][0]
            if float_cont_cr_bkg:
                mu_c1_var = R.RooFormulaVar(f"mu_c1_{cr_contiguous}_{era}", f"({sr_len / 2.0:.12f}) * @0", R.RooArgList(slope_var))
                delta_m = clen if sr_is_right else 0.0
                P_cr_var = R.RooFormulaVar(f"P_CR_{cr_contiguous}_{era}", f"exp(@0 * {delta_m:.12f})", R.RooArgList(slope_var))
                I_cr_var = R.RooFormulaVar(f"I_CR_{cr_contiguous}_{era}", f"(exp(@0 * {clen:.12f}) - 1.0) / @0", R.RooArgList(slope_var))
            else:
                s_val = slope_var.getVal()
                mu_c1_val = (sr_len / 2.0) * s_val
                p_val = math.exp(s_val * (clen if sr_is_right else 0.0))
                i_val = (math.expm1(s_val * clen) / s_val) if abs(s_val) > 1e-9 else clen
                mu_c1_var = R.RooConstVar(f"mu_c1_{cr_contiguous}_{era}", "", mu_c1_val)
                P_cr_var = R.RooConstVar(f"P_CR_{cr_contiguous}_{era}", "", p_val)
                I_cr_var = R.RooConstVar(f"I_CR_{cr_contiguous}_{era}", "", i_val)
        elif c_type in ["logpoly2", "logpol2"]:
            a1_var, a2_var = cr_bkg_shape_vars[cr_contiguous]
            if float_cont_cr_bkg:
                mu_c1_expr = f"({sr_len / clen:.12f}) * (@0 + ({2.0 * t_bnd:.1f}) * @1)"
                mu_c1_var = R.RooFormulaVar(f"mu_c1_{cr_contiguous}_{era}", mu_c1_expr, R.RooArgList(a1_var, a2_var))
                p_expr = f"exp(({t_bnd:.1f}) * @0 + @1)"
                P_cr_var = R.RooFormulaVar(f"P_CR_{cr_contiguous}_{era}", p_expr, R.RooArgList(a1_var, a2_var))
                nodes, weights = np.polynomial.legendre.leggauss(8)
                quad_terms = [f"({w:.12f} * exp(@0 * ({u:.12f}) + @1 * ({u**2:.12f})))" for u, w in zip(nodes, weights)]
                i_expr = f"({clen / 2.0:.12f} * (" + " + ".join(quad_terms) + "))"
                I_cr_var = R.RooFormulaVar(f"I_CR_{cr_contiguous}_{era}", i_expr, R.RooArgList(a1_var, a2_var))
            else:
                a1_val = a1_var.getVal()
                a2_val = a2_var.getVal()
                mu_c1_val = (sr_len / clen) * (a1_val + 2.0 * t_bnd * a2_val)
                p_val = math.exp(a1_val * t_bnd + a2_val)
                nodes, weights = np.polynomial.legendre.leggauss(8)
                i_val = (clen / 2.0) * sum(w * math.exp(a1_val * u + a2_val * (u**2)) for u, w in zip(nodes, weights))
                mu_c1_var = R.RooConstVar(f"mu_c1_{cr_contiguous}_{era}", "", mu_c1_val)
                P_cr_var = R.RooConstVar(f"P_CR_{cr_contiguous}_{era}", "", p_val)
                I_cr_var = R.RooConstVar(f"I_CR_{cr_contiguous}_{era}", "", i_val)
        elif c_type in ["logpoly3", "logpol3"]:
            a1_var, a2_var, a3_var = cr_bkg_shape_vars[cr_contiguous]
            if float_cont_cr_bkg:
                mu_c1_expr = f"({sr_len / clen:.12f}) * (@0 + ({2.0 * t_bnd:.1f}) * @1 + 3.0 * @2)"
                mu_c1_var = R.RooFormulaVar(f"mu_c1_{cr_contiguous}_{era}", mu_c1_expr, R.RooArgList(a1_var, a2_var, a3_var))
                p_expr = f"exp(({t_bnd:.1f}) * @0 + @1 + ({t_bnd:.1f}) * @2)"
                P_cr_var = R.RooFormulaVar(f"P_CR_{cr_contiguous}_{era}", p_expr, R.RooArgList(a1_var, a2_var, a3_var))
                nodes, weights = np.polynomial.legendre.leggauss(8)
                quad_terms = [f"({w:.12f} * exp(@0 * ({u:.12f}) + @1 * ({u**2:.12f}) + @2 * ({u**3:.12f})))" for u, w in zip(nodes, weights)]
                i_expr = f"({clen / 2.0:.12f} * (" + " + ".join(quad_terms) + "))"
                I_cr_var = R.RooFormulaVar(f"I_CR_{cr_contiguous}_{era}", i_expr, R.RooArgList(a1_var, a2_var, a3_var))
            else:
                a1_val = a1_var.getVal()
                a2_val = a2_var.getVal()
                a3_val = a3_var.getVal()
                mu_c1_val = (sr_len / clen) * (a1_val + 2.0 * t_bnd * a2_val + 3.0 * a3_val)
                p_val = math.exp(a1_val * t_bnd + a2_val + a3_val * t_bnd)
                nodes, weights = np.polynomial.legendre.leggauss(8)
                i_val = (clen / 2.0) * sum(w * math.exp(a1_val * u + a2_val * (u**2) + a3_val * (u**3)) for u, w in zip(nodes, weights))
                mu_c1_var = R.RooConstVar(f"mu_c1_{cr_contiguous}_{era}", "", mu_c1_val)
                P_cr_var = R.RooConstVar(f"P_CR_{cr_contiguous}_{era}", "", p_val)
                I_cr_var = R.RooConstVar(f"I_CR_{cr_contiguous}_{era}", "", i_val)
        else:
            mu_c1_var = R.RooConstVar(f"mu_c1_{cr_contiguous}_{era}", "", 0.0)
            P_cr_var = R.RooConstVar(f"P_CR_{cr_contiguous}_{era}", "", 1.0)
            I_cr_var = R.RooConstVar(f"I_CR_{cr_contiguous}_{era}", "", clen)

        keep.extend([mu_c1_var, P_cr_var, I_cr_var])

    # 4a. Candidate 1: Chebyshev polynomial
    c_cheb = []
    if envelope or bkg_type == "chebyshev":
        if c1_active and cr_contiguous is not None:
            c1_cheb = R.RooRealVar(f"c1_SR_{era}", f"c1_SR_{era}", -0.5, -2.0, 2.0)
            keep.append(c1_cheb)
            c_cheb_higher = []
            for k in range(3, sr_degree + 1):
                c_k = R.RooRealVar(f"c{k}_SR_{era}", f"c{k}_SR_{era}", 0.0, -1.5, 1.5)
                keep.append(c_k)
                c_cheb_higher.append(c_k)

            mu_idx = len(c_cheb_higher) + 1
            if sr_is_right:
                terms_prime = [f"{(-1)**(j-1) * j * j} * @{j-2}" for j in range(3, sr_degree + 1)]
                str_prime = " + ".join(terms_prime) if terms_prime else "0.0"
                terms_poly = [f"{(-1)**j} * @{j-2}" for j in range(3, sr_degree + 1)]
                str_poly = " + ".join(terms_poly) if terms_poly else "0.0"
                expr_c2 = f"((@0 + ({str_prime})) - @{mu_idx} * (1.0 - @0 + ({str_poly}))) / (4.0 + @{mu_idx})"
            else:
                terms_prime = [f"{j * j} * @{j-2}" for j in range(3, sr_degree + 1)]
                str_prime = " + ".join(terms_prime) if terms_prime else "0.0"
                terms_poly = [f"@{j-2}" for j in range(3, sr_degree + 1)]
                str_poly = " + ".join(terms_poly) if terms_poly else "0.0"
                expr_c2 = f"(@{mu_idx} * (1.0 + @0 + ({str_poly})) - (@0 + ({str_prime}))) / (4.0 - @{mu_idx})"

            c2_cheb = R.RooFormulaVar(f"c2_SR_{era}", expr_c2, R.RooArgList(c1_cheb, *c_cheb_higher, mu_c1_var))
            keep.append(c2_cheb)
            c_cheb = [c1_cheb, c2_cheb] + c_cheb_higher
            print(f">> C1 continuity active for Chebyshev: c2_SR_{era} constrained to CR slope (var: {mu_c1_var.GetName()})")
        else:
            for k in range(1, sr_degree + 1):
                c_k = R.RooRealVar(
                    f"c{k}_SR_{era}", f"c{k}_SR_{era}",
                    -0.5 if k == 1 else 0.0,
                    -2.0 if k == 1 else -1.5,
                    2.0 if k == 1 else 1.5,
                )
                keep.append(c_k)
                c_cheb.append(c_k)

        pdf_cheb = R.RooChebychev(f"bkg_cheb_ch_SR_{era}", f"bkg_cheb_ch_SR_{era}", mass_sr, R.RooArgList(*c_cheb))
        keep.append(pdf_cheb)

        # Boundary evaluation (t = -1 if SR is right, +1 if SR is left)
        if sr_is_right:
            expr_p_cheb = "1.0" + "".join(f" {'+' if k % 2 == 0 else '-'} @{k-1}" for k in range(1, sr_degree + 1))
        else:
            expr_p_cheb = "1.0" + "".join(f" + @{k-1}" for k in range(1, sr_degree + 1))
        P_cheb = R.RooFormulaVar(f"P_cheb_SR_{era}", expr_p_cheb, R.RooArgList(*c_cheb))
        keep.append(P_cheb)

        # Analytic integral over [sr_lo, sr_hi]
        even_indices = [k for k in range(2, sr_degree + 1, 2)]
        divisors = [k * k - 1.0 for k in even_indices]
        expr_i_cheb = f"({sr_len:.12f} * (1.0" + "".join(f" - @{j}/{divisors[j]:.1f}" for j in range(len(even_indices))) + "))"
        I_cheb = R.RooFormulaVar(f"I_cheb_SR_{era}", expr_i_cheb, R.RooArgList(*[c_cheb[k - 1] for k in even_indices]))
        keep.append(I_cheb)

    # 4b. Candidate 2: Log-polynomial
    c_logpoly = []
    if envelope or bkg_type == "logpoly":
        if c1_active and cr_contiguous is not None:
            c_logpoly_higher = []
            for k in range(2, sr_degree + 1):
                c_k = R.RooRealVar(f"c_log{k}_SR_{era}", f"c_log{k}_SR_{era}", 0.0, -8.0, 8.0)
                keep.append(c_k)
                c_logpoly_higher.append(c_k)

            t_bound = -1.0 if sr_is_right else 1.0
            terms_c1 = [f"({k * (t_bound**(k-1)):.1f} * @{k-2})" for k in range(2, sr_degree + 1)]
            str_c1 = " + ".join(terms_c1)
            mu_idx = len(c_logpoly_higher)
            expr_c1 = f"(@{mu_idx} - ({str_c1}))"
            c1_logpoly = R.RooFormulaVar(f"c_log1_SR_{era}", expr_c1, R.RooArgList(*c_logpoly_higher, mu_c1_var))
            keep.append(c1_logpoly)
            c_logpoly = [c1_logpoly] + c_logpoly_higher
            print(f">> C1 continuity active for Log-poly: c_log1_SR_{era} constrained to CR slope (var: {mu_c1_var.GetName()})")
        else:
            for k in range(1, sr_degree + 1):
                c_k = R.RooRealVar(f"c_log{k}_SR_{era}", f"c_log{k}_SR_{era}", 0.0, -8.0, 8.0)
                keep.append(c_k)
                c_logpoly.append(c_k)

        t_expr = f"((2.0*(@0 - {sr_lo:.12f})/{sr_len:.12f}) - 1.0)"
        exp_terms = " + ".join(f"@{k}*(pow({t_expr}, {k}) - ({anchor**k:.12f}))" for k in range(1, sr_degree + 1))
        formula_logpoly = f"exp({exp_terms})"
        pdf_logpoly = R.RooGenericPdf(f"bkg_logpoly_ch_SR_{era}", f"bkg_logpoly_ch_SR_{era}", formula_logpoly, R.RooArgList(mass_sr, *c_logpoly))
        keep.append(pdf_logpoly)

        # Analytic quadrature integral over [sr_lo, sr_hi] using 8-point Gauss-Legendre
        nodes, weights = np.polynomial.legendre.leggauss(8)
        quad_terms = []
        for u, w in zip(nodes, weights):
            poly_u = " + ".join(f"@{k-1}*({u**k:.12f} - ({anchor**k:.12f}))" for k in range(1, sr_degree + 1))
            quad_terms.append(f"({w:.12f} * exp({poly_u}))")
        expr_i_logpoly = f"({sr_len/2.0:.12f} * (" + " + ".join(quad_terms) + "))"
        I_logpoly = R.RooFormulaVar(f"I_logpoly_SR_{era}", expr_i_logpoly, R.RooArgList(*c_logpoly))
        keep.append(I_logpoly)

    # 5. C0 Continuity Constraint and Normalization
    if cr_contiguous is not None:
        n_cr_nominal_val = max(cr_fit_cache[cr_contiguous]["continuum"]["yield"], 1.0)
        N_cr_nominal_const = R.RooConstVar(f"N_CR_nominal_{cr_contiguous}_{era}", "", n_cr_nominal_val)
        keep.append(N_cr_nominal_const)

        if envelope or bkg_type == "chebyshev":
            norm_sr_cheb_formula = "max(1.0, (@0 * @1 * max(1e-6, @2) * max(1e-6, @3)) / (max(1e-6, @4) * max(1e-6, @5)))"
            norm_sr_cheb = R.RooFormulaVar(
                f"norm_SR_cheb_{era}", norm_sr_cheb_formula,
                R.RooArgList(cr_bkg_norms[cr_contiguous], N_cr_nominal_const, P_cr_var, I_cheb, P_cheb, I_cr_var)
            )
            keep.append(norm_sr_cheb)

        if envelope or bkg_type == "logpoly":
            norm_sr_logpoly_formula = "max(1.0, (@0 * @1 * max(1e-6, @2) * max(1e-6, @3)) / max(1e-6, @4))"
            norm_sr_logpoly = R.RooFormulaVar(
                f"norm_SR_logpoly_{era}", norm_sr_logpoly_formula,
                R.RooArgList(cr_bkg_norms[cr_contiguous], N_cr_nominal_const, P_cr_var, I_logpoly, I_cr_var)
            )
            keep.append(norm_sr_logpoly)

        print(f">> C0 continuity active with {cr_contiguous} at {m_boundary:.4f} GeV")
    else:
        # Non-contiguous: SR continuum yield is free and independent
        n_sr_init = max(d_sr.sumEntries() * 0.95, 1.0)
        norm_sr_free = R.RooRealVar(f"norm_SR_dy_{era}", f"norm_SR_dy_{era}", n_sr_init, 0.0, 5.0 * n_sr_init)
        keep.append(norm_sr_free)
        print(f">> No contiguous CR: SR continuum floats independently")

    # Select active PDF and import into workspace
    if envelope:
        cat_idx = R.RooCategory(f"CMS_EXO25020_bkgEnvelopeIdx_{era}", f"CMS_EXO25020_bkgEnvelopeIdx_{era}")
        bkg_sr_pdf = R.RooMultiPdf(f"bkg_ch_SR_{era}", f"bkg_ch_SR_{era}", cat_idx, R.RooArgList(pdf_cheb, pdf_logpoly))
        _imp(cat_idx)
        _imp(bkg_sr_pdf)
        keep.extend([cat_idx, bkg_sr_pdf])

        if cr_contiguous is not None:
            norm_sr = R.RooFormulaVar(
                f"bkg_ch_SR_{era}_norm", "@0 == 0 ? @1 : @2",
                R.RooArgList(cat_idx, norm_sr_cheb, norm_sr_logpoly)
            )
            _imp(norm_sr)
            keep.append(norm_sr)
        print(f">> Created RooMultiPdf envelope [Chebyshev, Log-poly] for SR")

    elif bkg_type == "logpoly":
        pdf_logpoly.SetName(f"bkg_ch_SR_{era}")
        pdf_logpoly.SetTitle(f"bkg_ch_SR_{era}")
        bkg_sr_pdf = pdf_logpoly
        _imp(bkg_sr_pdf)
        keep.append(bkg_sr_pdf)

        if cr_contiguous is not None:
            norm_sr_logpoly.SetName(f"bkg_ch_SR_{era}_norm")
            norm_sr_logpoly.SetTitle(f"bkg_ch_SR_{era}_norm")
            norm_sr = norm_sr_logpoly
            _imp(norm_sr)
            keep.append(norm_sr)
        else:
            _imp(norm_sr_free)
        print(f">> Created standalone Log-polynomial deg {sr_degree} for SR")

    else:  # chebyshev (default)
        pdf_cheb.SetName(f"bkg_ch_SR_{era}")
        pdf_cheb.SetTitle(f"bkg_ch_SR_{era}")
        bkg_sr_pdf = pdf_cheb
        _imp(bkg_sr_pdf)
        keep.append(bkg_sr_pdf)

        if cr_contiguous is not None:
            norm_sr_cheb.SetName(f"bkg_ch_SR_{era}_norm")
            norm_sr_cheb.SetTitle(f"bkg_ch_SR_{era}_norm")
            norm_sr = norm_sr_cheb
            _imp(norm_sr)
            keep.append(norm_sr)
        else:
            _imp(norm_sr_free)
        print(f">> Created standalone Chebyshev deg {sr_degree} for SR")

    # 6. Resonances in CR and SR (Double Crystal Balls with fixed signal tails)
    res_rates = {}  # {res_name: {channel: rate}}
    res_list_all = []

    # Common mass observable for computing unnormalized integrals across ranges
    mass_ref = ws.factory("mass[3.5, 0.3, 20.0]")
    mass_ref.setRange(f"sr_{mass_str}", sr_lo, sr_hi)

    for cr in selected_crs:
        cr_fit = cr_fit_cache[cr]
        mass_ref.setRange(f"cr_{cr}", CR_DEFINITIONS[cr]["low"], CR_DEFINITIONS[cr]["high"])

        for rname, rfit in cr_fit["resonances"].items():
            res_list_all.append(rname)
            mean_val = rfit["mean"]
            sigma_val = rfit["sigma"]
            tails = rfit["tails"]

            # CR shape (only when CR channels are included in workspace)
            if cr in cr_mass_vars:
                cb_cr = ws.factory(
                    f"RooCrystalBall::cb_{rname}_ch_CR_{cr}_{era}(mass_CR_{cr}_{era}, "
                    f"{mean_val:.6f}, {sigma_val:.6f}, "
                    f"{tails['alphaL']:.6f}, {tails['nL']:.6f}, {tails['alphaR']:.6f}, {tails['nR']:.6f})"
                )
                keep.append(cb_cr)

            # SR shape (tail leakage)
            cb_sr = ws.factory(
                f"RooCrystalBall::cb_{rname}_ch_SR_{era}(mass_SR_{era}, "
                f"{mean_val:.6f}, {sigma_val:.6f}, "
                f"{tails['alphaL']:.6f}, {tails['nL']:.6f}, {tails['alphaR']:.6f}, {tails['nR']:.6f})"
            )
            keep.append(cb_sr)

            # Acceptances via RooRealIntegral on common reference variable
            cb_ref = ws.factory(
                f"RooCrystalBall::cb_ref_{rname}_{cr}_{era}(mass, "
                f"{mean_val:.6f}, {sigma_val:.6f}, "
                f"{tails['alphaL']:.6f}, {tails['nL']:.6f}, {tails['alphaR']:.6f}, {tails['nR']:.6f})"
            )
            keep.append(cb_ref)

            i_cr = cb_ref.createIntegral(R.RooArgSet(mass_ref), R.RooFit.Range(f"cr_{cr}")).getVal()
            i_sr = cb_ref.createIntegral(R.RooArgSet(mass_ref), R.RooFit.Range(f"sr_{mass_str}")).getVal()
            tau_sr = (i_sr / i_cr) if i_cr > 1e-9 else 0.0

            n_cr_nominal = max(rfit["yield"], 1.0)
            n_sr_nominal = max(n_cr_nominal * tau_sr, 1e-6)

            res_rates[rname] = {
                f"ch_CR_{cr}_{era}": n_cr_nominal,
                f"ch_SR_{era}": n_sr_nominal,
                "tau_sr": tau_sr,
                "parent_cr": cr,
            }
            print(f"   Resonance {rname:10s}: CR rate={n_cr_nominal:.1f}, SR rate={n_sr_nominal:.2e} (transfer factor={tau_sr:.2e})")

    # 7. Signal Model
    orig_zd = w_in.pdf(f"Zd_M{mass_str}_{era}")
    if not orig_zd:
        raise RuntimeError(f"Signal PDF Zd_M{mass_str}_{era} not found in workspace")

    # Read signal parameter variables/formulas from input workspace
    mean_sig_obj = w_in.obj(f"mean_test_M{mass_str.replace('.', 'p')}_{era}")
    sigma_sig_obj = w_in.obj(f"sigma_test_M{mass_str.replace('.', 'p')}_{era}")
    al_sig_obj = w_in.obj(f"alphaL_test_M{mass_str.replace('.', 'p')}_{era}")
    nl_sig_obj = w_in.obj(f"nL_test_M{mass_str.replace('.', 'p')}_{era}")
    ar_sig_obj = w_in.obj(f"alphaR_test_M{mass_str.replace('.', 'p')}_{era}")
    nr_sig_obj = w_in.obj(f"nR_test_M{mass_str.replace('.', 'p')}_{era}")

    # Import dependent signal parameters and systematics
    for param_obj in [mean_sig_obj, sigma_sig_obj, al_sig_obj, nl_sig_obj, ar_sig_obj, nr_sig_obj]:
        if param_obj:
            _imp(param_obj)

    # Signal in SR
    sig_sr = R.RooCrystalBall(
        f"Zd_ch_SR_{era}", f"Zd_ch_SR_{era}",
        mass_sr, mean_sig_obj, sigma_sig_obj, al_sig_obj, nl_sig_obj, ar_sig_obj, nr_sig_obj
    )
    _imp(sig_sr)
    keep.append(sig_sr)

    # Signal in CRs (if any)
    for cr in cr_for_channels:
        m_cr_var = cr_mass_vars[cr]
        sig_cr = R.RooCrystalBall(
            f"Zd_ch_CR_{cr}_{era}", f"Zd_ch_CR_{cr}_{era}",
            m_cr_var, mean_sig_obj, sigma_sig_obj, al_sig_obj, nl_sig_obj, ar_sig_obj, nr_sig_obj
        )
        _imp(sig_cr)
        keep.append(sig_cr)

    # Compute signal acceptances
    mass_ref.setRange("sig_full", 0.3, 20.0)
    mass_ref.setRange(f"sig_sr_{mass_str}", sr_lo, sr_hi)
    m_orig.setRange("sig_full", 0.3, 20.0)
    m_orig.setRange(f"sig_sr_{mass_str}", sr_lo, sr_hi)
    i_full = orig_zd.createIntegral(R.RooArgSet(m_orig), R.RooFit.Range("sig_full")).getVal()
    i_sr_sig = orig_zd.createIntegral(R.RooArgSet(m_orig), R.RooFit.Range(f"sig_sr_{mass_str}")).getVal()
    acc_sr_sig = (i_sr_sig / i_full) if i_full > 0 else 0.95

    zd_exp_var = w_in.var(f"Zd_M{mass_str}_expected_{era}")
    n_zd_tot = (zd_exp_var.getVal() if zd_exp_var else 1.0) * signal_multiplier
    r_zd_sr = max(n_zd_tot * acc_sr_sig, 1e-6)

    acc_cr_sigs = {}
    sig_rates = {f"ch_SR_{era}": r_zd_sr}
    for cr in cr_for_channels:
        mass_ref.setRange(f"sig_cr_{cr}", CR_DEFINITIONS[cr]["low"], CR_DEFINITIONS[cr]["high"])
        m_orig.setRange(f"sig_cr_{cr}", CR_DEFINITIONS[cr]["low"], CR_DEFINITIONS[cr]["high"])
        i_cr_sig = orig_zd.createIntegral(R.RooArgSet(m_orig), R.RooFit.Range(f"sig_cr_{cr}")).getVal()
        acc_cr = (i_cr_sig / i_full) if i_full > 0 else 0.0
        acc_cr_sigs[cr] = acc_cr
        sig_rates[f"ch_CR_{cr}_{era}"] = max(n_zd_tot * acc_cr, 1e-6)

    # Dynamic signal acceptance transfer factors accounting for shape systematics (CMS_scale_e, CMS_EXO25020_signalModelSigmaNuisance)
    int_zd_sr = orig_zd.createIntegral(R.RooArgSet(m_orig), R.RooFit.NormSet(R.RooArgSet(m_orig)), R.RooFit.Range(f"sig_sr_{mass_str}"))
    norm_zd_sr = R.RooFormulaVar(
        f"Zd_ch_SR_{era}_norm",
        f"Zd_ch_SR_{era}_norm",
        f"max(1e-6, @0 / {max(acc_sr_sig, 1e-12):.12f})",
        R.RooArgList(int_zd_sr)
    )
    _imp(norm_zd_sr)
    keep.append((int_zd_sr, norm_zd_sr))

    for cr in cr_for_channels:
        acc_cr = acc_cr_sigs[cr]
        if acc_cr < 1e-4:
            # Leakage into this CR is negligible (< 0.01%); fix norm to 1.0 to avoid numerical instability
            norm_zd_cr = ws.factory(f"Zd_ch_CR_{cr}_{era}_norm[1.0]")
            keep.append(norm_zd_cr)
        else:
            int_zd_cr = orig_zd.createIntegral(R.RooArgSet(m_orig), R.RooFit.NormSet(R.RooArgSet(m_orig)), R.RooFit.Range(f"sig_cr_{cr}"))
            norm_zd_cr = R.RooFormulaVar(
                f"Zd_ch_CR_{cr}_{era}_norm",
                f"Zd_ch_CR_{cr}_{era}_norm",
                f"max(1e-6, @0 / {acc_cr:.12f})",
                R.RooArgList(int_zd_cr)
            )
            _imp(norm_zd_cr)
            keep.append((int_zd_cr, norm_zd_cr))

    print(f">> Signal Zd M{mass_str}: total exp={n_zd_tot:.2f}, SR acc={acc_sr_sig:.4f} (rate={r_zd_sr:.2f})")

    # 8. Import metadata and luminosity variables
    lumi_val = LUMI_MAP.get(era, 7.73)
    lumi = R.RooRealVar(f"luminosity_{era}", f"luminosity_{era}", lumi_val)
    lumi.setConstant(True)
    _imp(lumi)

    for v in w_in.allVars():
        vname = v.GetName()
        if vname != "mass" and not ws.var(vname):
            _imp(v)

    # 9. Save input ROOT workspace
    mass_dir = os.path.join(outfolder, "ee", mass_str)
    os.makedirs(mass_dir, exist_ok=True)
    input_root_file = os.path.join(mass_dir, f"Xee_ee_{era}.input.root")
    ws.writeToFile(input_root_file, True)
    print(f">> Saved input workspace: {input_root_file}")

    # 10. Generate Datacard (Xee_ee_4_{era}.txt)
    # Channels: ch_SR_{era} and ch_CR_{cr}_{era}
    all_channels = [f"ch_SR_{era}"] + [f"ch_CR_{cr}_{era}" for cr in cr_for_channels]
    obs_events = [d_sr.sumEntries()] + [cr_data_hists[cr].sumEntries() for cr in cr_for_channels]

    # Systematic uncertainties helper
    def id_syst_for_mass(variation="electronID"):
        nom_var = w_in.var(f"Zd_M{mass_str}_expected_{era}")
        dn_var = w_in.var(f"Zd_M{mass_str}_expected_{variation}_down_{era}")
        up_var = w_in.var(f"Zd_M{mass_str}_expected_{variation}_up_{era}")
        nominal = nom_var.getVal() if nom_var else 1.0
        down = dn_var.getVal() if dn_var else nominal
        up = up_var.getVal() if up_var else nominal
        if nominal <= 0:
            return (1.0, 1.0)
        return (down / nominal, up / nominal)

    lumi1_uncertainties = {
        "2022": 1.0138,
        "2022EE": 1.0138,
        "2023": 1.0117,
        "2023BPix": 1.0117,
    }

    card_lines = [
        f"imax {len(all_channels)} number of bins",
        "jmax * number of processes minus 1",
        "kmax * number of nuisance parameters",
        "-" * 80,
    ]

    # Shapes mapping
    # In SR:
    card_lines.append(f"shapes data_obs ch_SR_{era}  Xee_ee_{era}.input.root w:data_obs_ch_SR_{era}")
    card_lines.append(f"shapes dy       ch_SR_{era}  Xee_ee_{era}.input.root w:bkg_ch_SR_{era}")
    card_lines.append(f"shapes Zd       ch_SR_{era}  Xee_ee_{era}.input.root w:Zd_ch_SR_{era}")
    for res in res_list_all:
        card_lines.append(f"shapes {res:9s} ch_SR_{era}  Xee_ee_{era}.input.root w:cb_{res}_ch_SR_{era}")

    # In CRs:
    for cr in cr_for_channels:
        ch_name = f"ch_CR_{cr}_{era}"
        card_lines.append(f"shapes data_obs {ch_name}  Xee_ee_{era}.input.root w:data_obs_{ch_name}")
        card_lines.append(f"shapes dy       {ch_name}  Xee_ee_{era}.input.root w:bkg_{ch_name}")
        card_lines.append(f"shapes Zd       {ch_name}  Xee_ee_{era}.input.root w:Zd_{ch_name}")
        for res in res_list_all:
            if res_rates[res]["parent_cr"] == cr:
                card_lines.append(f"shapes {res:9s} {ch_name}  Xee_ee_{era}.input.root w:cb_{res}_{ch_name}")

    card_lines.append("-" * 80)
    card_lines.append("bin          " + "  ".join(f"{ch:20s}" for ch in all_channels))
    card_lines.append("observation  " + "  ".join(f"{n:<20.1f}" for n in obs_events))
    card_lines.append("-" * 80)

    # Process table
    table_channels = []
    table_procs = []
    table_pids = []
    table_rates = []

    # SR channel processes
    sr_procs = ["Zd", "dy"] + res_list_all
    for idx, pr in enumerate(sr_procs):
        table_channels.append(f"ch_SR_{era}")
        table_procs.append(pr)
        table_pids.append(idx if pr == "Zd" else (idx if pr == "dy" else idx + 1))
        if pr == "Zd":
            table_rates.append(sig_rates[f"ch_SR_{era}"])
        elif pr == "dy":
            table_rates.append(1.0 if cr_contiguous is not None else d_sr.sumEntries() * 0.95)
        else:
            table_rates.append(res_rates[pr][f"ch_SR_{era}"])

    # CR channels processes
    for cr in cr_for_channels:
        ch_name = f"ch_CR_{cr}_{era}"
        cr_procs = ["Zd", "dy"] + [r for r in res_list_all if res_rates[r]["parent_cr"] == cr]
        for idx, pr in enumerate(cr_procs):
            table_channels.append(ch_name)
            table_procs.append(pr)
            table_pids.append(idx if pr == "Zd" else (idx if pr == "dy" else idx + 1))
            if pr == "Zd":
                table_rates.append(sig_rates[ch_name])
            elif pr == "dy":
                table_rates.append(max(cr_fit_cache[cr]["continuum"]["yield"], 1.0))
            else:
                table_rates.append(res_rates[pr][ch_name])

    card_lines.append("bin          " + "  ".join(f"{ch:20s}" for ch in table_channels))
    card_lines.append("process      " + "  ".join(f"{pr:20s}" for pr in table_procs))
    card_lines.append("process      " + "  ".join(f"{pid:<20d}" for pid in table_pids))
    card_lines.append("rate         " + "  ".join(f"{r:<20.4f}" for r in table_rates))
    card_lines.append("-" * 80)

    # Systematics
    if with_syst:
        id_dn, id_up = id_syst_for_mass("electronID")
        re_dn, re_up = id_syst_for_mass("reco")
        tr_dn, tr_up = id_syst_for_mass("trigger")

        def make_syst_row(syst_name, syst_type, val_str):
            entries = []
            for ch, pr in zip(table_channels, table_procs):
                if pr == "Zd":
                    entries.append(f"{val_str:20s}")
                else:
                    entries.append(f"{'-':20s}")
            return f"{syst_name:35s} {syst_type:6s} " + "  ".join(entries)

        card_lines.append(make_syst_row("CMS_eff_e_id", "lnN", f"{id_dn:.6f}/{id_up:.6f}"))
        card_lines.append(make_syst_row("CMS_eff_e_reco", "lnN", f"{re_dn:.6f}/{re_up:.6f}"))
        card_lines.append(make_syst_row("CMS_eff_trigger_e", "lnN", f"{tr_dn:.6f}/{tr_up:.6f}"))
        card_lines.append(make_syst_row("lumi_1", "lnN", f"{lumi1_uncertainties.get(era, 1.0138):.4f}"))

        card_lines.append("CMS_scale_e      param 0 1")
        card_lines.append(f"CMS_EXO25020_signalModelSigmaNuisance_{era}      param 0 1")

    # RateParams for non-resonant continuum and resonances
    # 1. Contiguous CR continuum: rateParam for CR dy, automatically propagates to SR via bkg_ch_SR_{era}_norm
    if cr_contiguous is not None:
        init_norm_cr = cr_bkg_norms[cr_contiguous].getVal()
        card_lines.append(f"norm_CR_{cr_contiguous}_dy_{era} rateParam ch_CR_{cr_contiguous}_{era} dy 1.0 [0,5]")
    else:
        card_lines.append(f"norm_SR_dy_{era} rateParam ch_SR_{era} dy 1.0 [0,5]")

    # Other non-contiguous CR continuum normalizations
    for cr in cr_for_channels:
        if cr != cr_contiguous:
            card_lines.append(f"norm_CR_{cr}_dy_{era} rateParam ch_CR_{cr}_{era} dy 1.0 [0,5]")

    # 2. Resonances: rateParams shared across CR and SR (or frozen to CR prefit yield when --no_cr_channels)
    if not no_cr_channels:
        for res in res_list_all:
            card_lines.append(f"CMS_EXO25020_bkgScale_{res}_{era} rateParam * {res} 1 [0,10]")

    # 3. Discrete profiling index for background envelope (if active)
    if envelope:
        card_lines.append(f"CMS_EXO25020_bkgEnvelopeIdx_{era} discrete")

    # 4. Floating CR continuum shape parameters (if active for that CR)
    for cr in cr_for_channels:
        if is_cr_flag_enabled(cr, float_cr_bkg):
            for svar in cr_bkg_shape_vars.get(cr, []):
                if isinstance(svar, R.RooRealVar):
                    card_lines.append(f"{svar.GetName()} flatParam")

    # Write datacard file
    card_path = os.path.join(mass_dir, f"Xee_ee_4_{era}.txt")
    with open(card_path, "w") as f_card:
        f_card.write("\n".join(card_lines) + "\n")
    print(f">> Wrote datacard: {card_path}")

    f_in.Close()
    return card_path


def convert_datacard_to_workspace(card_path):
    """Run text2workspace.py to convert datacard to ROOT workspace."""
    workdir = os.path.dirname(card_path)
    card_name = os.path.basename(card_path)
    ws_name = card_name.replace(".txt", ".root")

    import shutil
    t2w_bin = shutil.which("text2workspace.py")
    if not t2w_bin:
        cand = "/eos/home-n/npalmeri/DiEleAnalyzer/combine/CMSSW_14_1_0_pre4/bin/el9_amd64_gcc12/text2workspace.py"
        if os.path.exists(cand):
            t2w_bin = cand
        else:
            t2w_bin = "text2workspace.py"

    cmd = [t2w_bin, card_name, "-o", ws_name]
    try:
        proc = subprocess.run(
            cmd, cwd=workdir, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120
        )
        return (True, f"OK: {card_path}")
    except subprocess.CalledProcessError as e:
        return (False, f"FAILED: {card_path}\n{e.output}")
    except subprocess.TimeoutExpired:
        return (False, f"TIMEOUT: {card_path}")


def parse_mass_selector(selector):
    """Parse mass selection syntax.

    Supported syntax:
      - "min:max" for an inclusive mass range
      - "m1,m2,m3" for an explicit list of mass points
      - "m" for a single mass point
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


def main():
    parser = argparse.ArgumentParser(description="Build sliding-window Combine workspaces and datacards (v2).")
    parser.add_argument("--region", "-r", type=str, default="all", choices=["all", "region0", "region1", "region2"])
    parser.add_argument("--era", type=str, default="2022", choices=["2022", "2022EE", "2023", "2023BPix", "all"])
    parser.add_argument(
        "--masses", "--mass", "--mass_select", "--mass_selector", "--points",
        dest="masses",
        type=str,
        default=None,
        help="Optional mass selector: 'min:max' for range, or 'm1,m2,m3' for explicit points (single value 'm' is also accepted).",
    )
    parser.add_argument("--folder_tag", type=str, default="261108", help="Output folder tag")
    parser.add_argument("--dataset_folder_tag", type=str, default="261106", help="Input dataset folder tag")
    parser.add_argument("--tag", type=str, default="envelope_allCorrections", help="Tag to append to cards folder name")
    parser.add_argument("--sr_degree", type=int, default=4, help="Degree of background polynomial in SR (default: 4)")
    parser.add_argument("--envelope", action="store_true", default=False, help="Include both Chebyshev and Log-polynomial in a RooMultiPdf envelope (default: False)")
    parser.add_argument("--bkg_type", type=str, default="chebyshev", choices=["chebyshev", "logpoly"], help="SR background function type when envelope is not active (default: chebyshev)")
    parser.add_argument("--signal_multiplier", "-s", type=float, default=1.0, help="Signal multiplier")
    parser.add_argument("--data", action="store_true", default=True, help="Run on data")
    parser.add_argument("--binned", action="store_true", default=True, help="Use binned datasets")
    parser.add_argument("--withSyst", action="store_true", default=True, help="Include systematics")
    parser.add_argument("--no_syst", action="store_false", dest="withSyst", help="Disable systematics")
    parser.add_argument("--refit_cr", action="store_true", help="Force refitting of CRs even if cache exists")
    parser.add_argument("--plot_cr", action="store_true", default=False, help="Generate plots of preliminary CR fits")
    parser.add_argument("--float_tails", nargs="*", default=None, help="Resonances to float tails for preliminary CR fits")
    parser.add_argument("--tail_variation", type=float, nargs="+", default=[0.10], help="Allowed fractional variation for floating tails (default: 0.10)")
    parser.add_argument("--float_mean", "--float_means", dest="float_mean", nargs="*", default=None, help="Resonances to float mean for preliminary CR fits")
    parser.add_argument("--mean_variation", type=float, nargs="+", default=None, help="Allowed fractional variation for floating mean (e.g. 0.05 for +-5%%)")
    parser.add_argument("--float_sigma", "--float_sigmas", dest="float_sigma", nargs="*", default=None, help="Resonances to float sigma for preliminary CR fits")
    parser.add_argument("--sigma_variation", type=float, nargs="+", default=None, help="Allowed fractional variation for floating sigma (e.g. 0.20 for +-20%%)")
    parser.add_argument("--no_c0", nargs="*", default=None, help="Disable C0 continuity constraint. Optionally specify specific CR names (e.g. --no_c0 omega_phi), or pass without arguments to disable for all CRs.")
    parser.add_argument("--c1", nargs="*", default=None, help="Enable C1 continuity constraint on SR background derivative at CR boundary. Optionally specify specific CR names (e.g. --c1 upsilon), or pass without arguments for all CRs.")
    parser.add_argument("--regions_config", type=str, default=None, help="Path to custom region definitions JSON (default: scripts/utilities/region_definitions.json)")
    parser.add_argument("--cr_definitions", "--cr_config", dest="cr_definitions", type=str, default=None, help="Path to custom CR definitions JSON (default: scripts/utilities/cr_definitions.json)")
    parser.add_argument("--float_cr_bkg", "--float_cr_continuum", dest="float_cr_bkg", nargs="*", default=None, help="Float CR non-resonant continuum shape in Combine datacard. Optionally specify specific CR names (e.g. --float_cr_bkg upsilon), or pass without arguments for all CRs (default: None, frozen).")
    parser.add_argument("--window_definitions", "--sr_definitions", "--records", dest="window_definitions", type=str, default=None, help="Path to sliding window definitions file (.json or .csv) or directory (default: reference files)")
    parser.add_argument("--no_cr", "--skip_cr", "--no_crs", "--skip_crs", dest="no_cr", action="store_true", default=False, help="Skip Control Regions altogether (no CR prefit, no CR channels, no resonant backgrounds)")
    parser.add_argument("--no_cr_channels", "--sr_only_with_resonances", dest="no_cr_channels", action="store_true", default=False, help="Run CR prefits to build and freeze resonant tail shapes/normalizations in the SR, but exclude CR channels from the workspace/datacard")
    parser.add_argument("--jobs", "-j", type=int, default=4, help="Number of parallel jobs for text2workspace")
    args = parser.parse_args()

    eras = ["2022", "2022EE", "2023", "2023BPix"] if args.era == "all" else [args.era]
    records = load_sliding_window_records(args.window_definitions)

    # Resolve active region configuration (CLI arg if provided, else default region_definitions.json)
    active_regions_cfg = resolve_config_path(args.regions_config)
    global REGION_MASS_RANGES
    REGION_MASS_RANGES = get_region_mass_ranges(active_regions_cfg)

    # Resolve active CR configuration (CLI arg if provided, else default cr_definitions.json)
    if args.cr_definitions:
        set_cr_definitions_file(args.cr_definitions)
        reload_cr_definitions(args.cr_definitions)

    # Back up region and CR definitions to output EOS cards directory
    eos_cards_dir = SCRIPT_DIR / "cards" / args.folder_tag
    eos_cards_dir.mkdir(parents=True, exist_ok=True)
    backup_region_config(eos_cards_dir, active_regions_cfg)

    # Back up CR definitions to cards directory
    active_cr_json = Path(args.cr_definitions).resolve() if args.cr_definitions else (SCRIPT_DIR / "scripts/utilities/cr_definitions.json")
    if active_cr_json.is_file():
        shutil.copy2(active_cr_json, eos_cards_dir / "cr_definitions.json")

    # Also back up inside sliding_window_definitions
    sw_def_dir = eos_cards_dir / "sliding_window_definitions"
    sw_def_dir.mkdir(parents=True, exist_ok=True)
    backup_region_config(sw_def_dir, active_regions_cfg)
    if active_cr_json.is_file():
        shutil.copy2(active_cr_json, sw_def_dir / "cr_definitions.json")
    if args.window_definitions:
        w_path = Path(args.window_definitions)
        if w_path.is_file():
            dst = sw_def_dir / w_path.name
            if w_path.resolve() != dst.resolve():
                shutil.copy2(w_path, dst)

    # Also back up to web output EOS folder if directory exists
    web_base = Path(f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.folder_tag}")
    if web_base.exists():
        backup_region_config(web_base, active_regions_cfg)
        if active_cr_json.is_file():
            shutil.copy2(active_cr_json, web_base / "cr_definitions.json")

    # Filter masses
    if args.masses:
        mass_selector = parse_mass_selector(args.masses)
        selected_masses = [m for m in sorted(records.keys()) if mass_is_selected(m, mass_selector)]
    else:
        selected_masses = sorted(records.keys())

    if args.region != "all":
        selected_masses = [m for m in selected_masses if get_mass_region(m, active_regions_cfg) == args.region]

    print(f">> Selected {len(selected_masses)} masses: {selected_masses}")
    print(f">> Eras: {eras}")

    cr_cache_dir = f"cr_fits/{args.folder_tag}"
    out_plot_dir = f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.folder_tag}/fitDiagnostics_grid_data_{args.tag}_binned/mu0/cr_fits"

    all_cards = []

    for era in eras:
        dataset_path = f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/background_modelling/datasets/{args.dataset_folder_tag}/{era}/dataset_data_region_full_binned_data_allCorrections_{era}_full.root"

        # Ensure common input root file is written for downstream tools (e.g. plot_limits_result.py)
        for reg in (["region0", "region1", "region2"] if args.region == "all" else [args.region]):
            reg_outfolder = f"cards/{args.folder_tag}/cards_{reg}{'_data' if args.data else ''}_{args.tag}{'_binned' if args.binned else ''}"
            common_dir = os.path.join(reg_outfolder, "ee", "common")
            os.makedirs(common_dir, exist_ok=True)
            common_input = os.path.join(common_dir, f"Xee_ee_{era}.input.root")
            if not os.path.exists(common_input):
                f_ds = R.TFile.Open(dataset_path, "READ")
                w_ds = f_ds.Get("w")
                lumi_val = LUMI_MAP.get(era, 7.73) if args.data else 58.6
                lumi_var = R.RooRealVar(f"luminosity_{era}", f"luminosity_{era}", lumi_val)
                getattr(w_ds, "import")(lumi_var)
                w_ds.writeToFile(common_input, True)
                f_ds.Close()
                print(f">> Created common input file: {common_input}")

        # 1. Ensure all CR fits are performed/loaded for this era (unless --no_cr)
        cr_fit_cache = {}
        if not args.no_cr:
            print(f"\n{'='*70}\n>> Loading/Running preliminary CR fits for era {era}\n{'='*70}")
            for cr in ["omega_phi", "charmonium", "upsilon"]:
                cr_fit_cache[cr] = get_or_run_cr_fit(
                    cr_name=cr,
                    era=era,
                    dataset_path=dataset_path,
                    cache_dir=cr_cache_dir,
                    refit=args.refit_cr,
                    plot=args.plot_cr,
                    out_plot_dir=out_plot_dir,
                    float_tails=args.float_tails,
                    tail_variation=args.tail_variation,
                    float_mean=args.float_mean,
                    mean_variation=args.mean_variation,
                    float_sigma=args.float_sigma,
                    sigma_variation=args.sigma_variation,
                    config_path=args.cr_definitions,
                )
        else:
            print(f"\n{'='*70}\n>> Skipping CRs (--no_cr): building SR-only workspaces for era {era}\n{'='*70}")

        # 2. Build workspaces and datacards for each mass point
        for m in selected_masses:
            rec = records[m]
            region = get_mass_region(m, active_regions_cfg)

            outfolder = f"cards/{args.folder_tag}/cards_{region}{'_data' if args.data else ''}_{args.tag}{'_binned' if args.binned else ''}"
            os.makedirs(outfolder, exist_ok=True)

            print(f"\n>> Building workspace for mass {m:.2f} GeV ({era}, {region})...")
            card_path = build_datacard_for_mass(
                mass=m,
                era=era,
                record=rec,
                dataset_path=dataset_path,
                cr_fit_cache=cr_fit_cache,
                outfolder=outfolder,
                sr_degree=args.sr_degree,
                envelope=args.envelope,
                bkg_type=args.bkg_type,
                signal_multiplier=args.signal_multiplier,
                with_syst=args.withSyst,
                data=args.data,
                binned=args.binned,
                no_c0=args.no_c0,
                c1=args.c1,
                float_cr_bkg=args.float_cr_bkg,
                no_cr=args.no_cr,
                no_cr_channels=args.no_cr_channels,
            )
            all_cards.append(card_path)

    # 3. Convert all datacards to ROOT workspaces in parallel
    print(f"\n{'='*70}\n>> Converting {len(all_cards)} datacards to workspaces using {args.jobs} jobs...\n{'='*70}")
    t0 = time.time()
    failed = []
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        future_map = {executor.submit(convert_datacard_to_workspace, cp): cp for cp in all_cards}
        for future in as_completed(future_map):
            ok, msg = future.result()
            if not ok:
                failed.append(msg)
                print(f">> ERROR: {msg}")
            else:
                print(f">> {msg}")

    dt = time.time() - t0
    print(f"\n>> Finished workspace conversions in {dt:.1f} seconds. Failed: {len(failed)}")
    if failed:
        print(">> Failures summary:")
        for f in failed:
            print(f)
        sys.exit(1)


if __name__ == "__main__":
    main()
