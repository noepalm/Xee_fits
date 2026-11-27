#!/usr/bin/env python3
"""
Preliminary Control Region (CR) Fitter for Xee Analysis.
Fits the 3 resonance control regions:
  - omega_phi:   [0.650, 1.155] GeV (omega, phi + exponential continuum)
  - charmonium:  [2.800, 4.000] GeV (jpsi, psi2s + exponential continuum)
  - upsilon:     [9.095, 10.505] GeV (upsilon1s, upsilon2s + flat continuum)
Extracts and freezes:
  - Resonances mean and sigma
  - Continuum shape parameter (slope for exponential, 0 for flat)
  - Nominal yields in the CR
Saves parameters to JSON cache and generates publication-quality fit plots.
"""

import os
import sys
import json
import math
import argparse
from datetime import datetime
from pathlib import Path
import ROOT as R

script_dir = Path(__file__).resolve().parent
if str(script_dir) not in sys.path:
    sys.path.insert(0, str(script_dir))

from cr_definitions import CR_DEFINITIONS as BASE_CR_DEFINITIONS, LUMI_MAP, get_cr_definitions, set_cr_definitions_file

R.gROOT.SetBatch(True)
R.RooMsgService.instance().setGlobalKillBelow(R.RooFit.WARNING)


def build_cr_definitions(config_path=None):
    """Build CR definitions dictionary with ROOT colors initialized."""
    raw_defs = get_cr_definitions(config_path)
    defs = json.loads(json.dumps(raw_defs))
    for cr_cfg in defs.values():
        for r in cr_cfg.get("resonances", []):
            if "color_root" in r:
                c_str = r["color_root"]
                if "+" in c_str:
                    base_c, off = c_str.split("+")
                    r["color"] = getattr(R, base_c.strip()) + int(off.strip())
                else:
                    r["color"] = getattr(R, c_str.strip())
            elif "color_hex" in r:
                r["color"] = R.TColor.GetColor(r["color_hex"])
            else:
                r["color"] = R.kBlue
    return defs


CR_DEFINITIONS = build_cr_definitions()


def reload_cr_definitions(config_path=None):
    """Reload active CR definitions globally in-place with ROOT colors initialized."""
    new_defs = build_cr_definitions(config_path)
    CR_DEFINITIONS.clear()
    CR_DEFINITIONS.update(new_defs)
    return CR_DEFINITIONS


def get_tails_from_workspace(w, era, m_res):
    """Retrieve tail parameters (alphaL, nL, alphaR, nR) linearly interpolated from workspace."""
    tails = {}
    for param in ["alphaL", "nL", "alphaR", "nR"]:
        p0_obj = w.obj(f"{param}_fit_par0_{era}")
        p1_obj = w.obj(f"{param}_fit_par1_{era}")
        if not p0_obj or not p1_obj:
            raise ValueError(f"Could not find {param}_fit_par0/1_{era} in workspace")
        p0 = p0_obj.getVal()
        p1 = p1_obj.getVal()
        tails[param] = float(p0 + p1 * m_res)
    return tails


def should_float_param_for(rname, float_param):
    """Determine whether a parameter (tails, mean, sigma) should float for a given resonance."""
    if not float_param:
        return False
    if isinstance(float_param, bool):
        return float_param
    if isinstance(float_param, str):
        s = float_param.strip().lower()
        if s in ["all", "true", "yes", "1"]:
            return True
        if s in ["none", "false", "no", "0", ""]:
            return False
        return rname.lower() == s
    if isinstance(float_param, (list, tuple, set)):
        items = [str(x).strip().lower() for x in float_param]
        if "all" in items:
            return True
        if "none" in items:
            return False
        return rname.lower() in items
    return False


def should_float_tails_for(rname, float_tails):
    """Determine whether tail parameters should float for a given resonance."""
    return should_float_param_for(rname, float_tails)


def should_float_mean_for(rname, float_mean):
    """Determine whether mean parameter should float for a given resonance."""
    return should_float_param_for(rname, float_mean)


def should_float_sigma_for(rname, float_sigma):
    """Determine whether sigma parameter should float for a given resonance."""
    return should_float_param_for(rname, float_sigma)


def resolve_variation_for_resonance(rname, r_idx, variation, float_selection, cr_resonances=None):
    """
    Resolve the fractional variation for a given resonance.
    Supports:
      - None -> None
      - float/int -> float
      - dict -> variation.get(rname.lower())
      - list/tuple:
          * if len == 1: variation[0]
          * if float_selection has explicit resonance names and len(variation) == len(float_selection):
                maps according to the resonance's position in float_selection
          * if float_selection has 'all' and cr_resonances is provided and len(variation) == len(cr_resonances):
                maps according to the resonance's position in cr_resonances
          * fallback: variation[r_idx] if r_idx < len(variation) else variation[0]
    """
    if variation is None:
        return None
    if isinstance(variation, (int, float)):
        return float(variation)
    if isinstance(variation, dict):
        return variation.get(rname.lower())
    if isinstance(variation, (list, tuple)):
        if len(variation) == 0:
            return None
        if len(variation) == 1:
            return float(variation[0])
        # Check matching with float_selection list
        if isinstance(float_selection, (list, tuple)):
            norm_sel = [str(x).strip().lower() for x in float_selection]
            if "all" not in norm_sel and rname.lower() in norm_sel:
                idx = norm_sel.index(rname.lower())
                if idx < len(variation):
                    return float(variation[idx])
            elif "all" in norm_sel and cr_resonances is not None and len(variation) == len(cr_resonances):
                cr_names = [r["name"].lower() if isinstance(r, dict) else str(r).lower() for r in cr_resonances]
                if rname.lower() in cr_names:
                    idx = cr_names.index(rname.lower())
                    return float(variation[idx])
        if r_idx is not None and r_idx < len(variation):
            return float(variation[r_idx])
        return float(variation[0])
    return None


def check_boundary_proximity(var, tol=1e-3):
    """
    Check if a RooRealVar is at or extremely close to its allowed range boundaries.
    Returns (at_boundary: bool, bound_type: 'LOWER'|'UPPER'|None, val: float, bound_val: float).
    """
    if not isinstance(var, R.RooRealVar) or var.isConstant():
        return False, None, 0.0, 0.0
    if not var.hasMin() or not var.hasMax():
        return False, None, 0.0, 0.0
    val = var.getVal()
    lo = var.getMin()
    hi = var.getMax()
    rng = hi - lo
    if rng <= 0:
        return False, None, val, val

    threshold = max(tol * rng, 1e-5)
    dist_lo = val - lo
    dist_hi = hi - val

    if dist_lo <= threshold:
        return True, "LOWER", val, lo
    if dist_hi <= threshold:
        return True, "UPPER", val, hi
    return False, None, val, (lo if dist_lo < dist_hi else hi)


def write_cr_fit_log(
    cr_name, era, out_dir, result_dict, fit_res, boundary_warnings, res_fit_params, slope_var, n_cont_var
):
    """Log all fit results to a dedicated log file in the plots directory."""
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(out_dir, f"cr_fit_{cr_name}_{era}.log")
    cfg = CR_DEFINITIONS[cr_name]
    low, high = cfg["low"], cfg["high"]

    lines = []
    lines.append("=" * 80)
    lines.append(f"CONTROL REGION FIT REPORT: {cr_name} ({era})")
    lines.append("=" * 80)
    lines.append(f"Date & Time:         {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Control Region:      {cr_name} ({cfg['label']})")
    lines.append(f"Data-taking Era:     {era}")
    lines.append(f"Mass Range:          [{low:.3f}, {high:.3f}] GeV")
    lines.append(f"Observed Events:     {result_dict['events_in_CR']:.0f}")
    lines.append(f"Fit Status:          {result_dict['fit_status']} (0 = Converged successfully)")
    lines.append(f"Covariance Quality:  {result_dict['cov_qual']} (3 = Full accurate covariance matrix)")
    lines.append(f"Estimated Dist. Min: {result_dict['edm']:.2e}")
    lines.append("")

    if boundary_warnings:
        lines.append("!" * 80)
        lines.append("WARNING: THE FOLLOWING PARAMETER(S) ARE AT THEIR BOUNDARY LIMITS:")
        for w in boundary_warnings:
            lines.append(f"  [!] {w}")
        lines.append("!" * 80)
        lines.append("")
    else:
        lines.append("Boundary Check: All floating parameters are comfortably within their allowed ranges.")
        lines.append("")

    lines.append("-" * 80)
    lines.append("RESONANCES")
    lines.append("-" * 80)
    for rname, rdata in res_fit_params.items():
        m_v = rdata["mean_var"]
        s_v = rdata["sigma_var"]
        y_v = rdata["yield_var"]
        is_floating = rdata["floating_tails"]
        res_info = rdata["info"]

        lines.append(f"Resonance: {rname} ({res_info['title']})")
        lines.append(f"  PDG Mass:    {res_info['pdg_mass']:.5f} GeV")
        if rdata.get("floating_mean", False):
            lines.append(f"  Fitted Mean: {m_v.getVal():.5f} +/- {m_v.getError():.5f} GeV  [allowed: {m_v.getMin():.4f}, {m_v.getMax():.4f}]")
        else:
            lines.append(f"  Mean:        {m_v.getVal():.5f} GeV (Fixed to PDG)")
        if rdata.get("floating_sigma", False):
            lines.append(f"  Fitted Sigma:{s_v.getVal():.5f} +/- {s_v.getError():.5f} GeV  [allowed: {s_v.getMin():.4f}, {s_v.getMax():.4f}]")
        else:
            lines.append(f"  Sigma:       {s_v.getVal():.5f} GeV (Fixed)")
        lines.append(f"  Fitted Yield:{y_v.getVal():.1f} +/- {y_v.getError():.1f} events")

        if is_floating:
            lines.append(f"  Tail Parameters (Floating within allowed range):")
            for p in ["alphaL", "nL", "alphaR", "nR"]:
                pv = rdata["tail_vars"][p]
                is_at_bnd, bnd_type, val, bnd_val = check_boundary_proximity(pv)
                warn_s = f" *** AT {bnd_type} BOUNDARY ({bnd_val:.5f}) ***" if is_at_bnd else ""
                lines.append(f"    {p:7s}: {val:.5f} +/- {pv.getError():.5f}  [range: {pv.getMin():.5f}, {pv.getMax():.5f}]{warn_s}")
        else:
            tails = rdata["tails"]
            lines.append(f"  Tail Parameters (Fixed to signal model):")
            lines.append(f"    alphaL = {tails['alphaL']:.5f}")
            lines.append(f"    nL     = {tails['nL']:.5f}")
            lines.append(f"    alphaR = {tails['alphaR']:.5f}")
            lines.append(f"    nR     = {tails['nR']:.5f}")
        lines.append("")

    lines.append("-" * 80)
    lines.append("CONTINUUM BACKGROUND")
    lines.append("-" * 80)
    c_type = cfg.get("continuum_type", "constant").lower()
    lines.append(f"  Continuum Model: {cfg.get('continuum_type', 'constant')}")
    if c_type == "exponential" and slope_var:
        lines.append(f"  Slope:           {slope_var.getVal():.5f} +/- {slope_var.getError():.5f}  [range: {slope_var.getMin():.1f}, {slope_var.getMax():.1f}]")
    elif c_type in ["logpoly2", "logpol2"]:
        c_dict = result_dict.get("continuum", {})
        lines.append(f"  a1 (linear):     {c_dict.get('a1', 0.0):.5f} +/- {c_dict.get('a1_error', 0.0):.5f}")
        lines.append(f"  a2 (quadratic):  {c_dict.get('a2', 0.0):.5f} +/- {c_dict.get('a2_error', 0.0):.5f}")
    elif c_type in ["logpoly3", "logpol3"]:
        c_dict = result_dict.get("continuum", {})
        lines.append(f"  a1 (linear):     {c_dict.get('a1', 0.0):.5f} +/- {c_dict.get('a1_error', 0.0):.5f}")
        lines.append(f"  a2 (quadratic):  {c_dict.get('a2', 0.0):.5f} +/- {c_dict.get('a2_error', 0.0):.5f}")
        lines.append(f"  a3 (cubic):      {c_dict.get('a3', 0.0):.5f} +/- {c_dict.get('a3_error', 0.0):.5f}")
    else:
        lines.append(f"  Slope:           0.0 (flat constant)")
    lines.append(f"  Continuum Yield: {n_cont_var.getVal():.1f} +/- {n_cont_var.getError():.1f} events")
    lines.append("")

    lines.append("-" * 80)
    lines.append("MINUIT COVARIANCE & CORRELATION MATRIX")
    lines.append("-" * 80)
    float_pars = fit_res.floatParsFinal()
    n_pars = float_pars.getSize()
    lines.append(f"{'Parameter':30s} " + " ".join(f"{i:>8d}" for i in range(n_pars)))
    for i in range(n_pars):
        p_i = float_pars.at(i)
        corrs = [f"{fit_res.correlation(p_i, float_pars.at(j)):8.3f}" for j in range(n_pars)]
        lines.append(f"{i:2d}. {p_i.GetName():26s} " + " ".join(corrs))
    lines.append("")
    lines.append("=" * 80)

    log_content = "\n".join(lines) + "\n"
    with open(log_path, "w") as f_out:
        f_out.write(log_content)
    print(f">> Saved CR fit detailed log to: {log_path}")

    # Also save JSON companion in out_dir
    json_path = os.path.join(out_dir, f"cr_fit_{cr_name}_{era}.json")
    with open(json_path, "w") as f_json:
        json.dump(result_dict, f_json, indent=2)

    # Append to cr_fits_summary.log in out_dir
    summary_path = os.path.join(out_dir, "cr_fits_summary.log")
    summary_entry = (
        f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] CR={cr_name:10s} Era={era:8s} "
        f"Status={result_dict['fit_status']} Cov={result_dict['cov_qual']} EDM={result_dict['edm']:.2e} "
        f"Events={result_dict['events_in_CR']:.0f} "
        f"BoundaryWarns={len(boundary_warnings)}\n"
    )
    with open(summary_path, "a") as f_sum:
        f_sum.write(summary_entry)


def run_cr_fit(
    cr_name,
    era,
    dataset_path,
    cache_dir="cr_fits",
    plot=True,
    out_plot_dir=None,
    float_tails=None,
    tail_variation=0.10,
    float_mean=None,
    mean_variation=None,
    mean_range=None,
    float_sigma=None,
    sigma_variation=None,
    sigma_range=None,
    config_path=None,
):
    """
    Fit a single control region for a given era.
    Returns dictionary of fitted parameters and status.
    """
    defs = build_cr_definitions(config_path)
    if cr_name not in defs:
        raise ValueError(f"Unknown CR name: {cr_name}. Available: {list(defs.keys())}")

    cfg = defs[cr_name]
    low, high = cfg["low"], cfg["high"]
    bw = 0.005
    nbins = int(round((high - low) / bw))

    f_in = R.TFile.Open(dataset_path, "READ")
    if not f_in or f_in.IsZombie():
        raise FileNotFoundError(f"Could not open dataset file: {dataset_path}")
    w_in = f_in.Get("w")
    if not w_in:
        raise RuntimeError(f"Workspace 'w' not found in {dataset_path}")

    m_orig = w_in.var("mass")
    d_orig = w_in.data("data_obs")

    # Slice data into CR range
    ws = R.RooWorkspace(f"ws_cr_{cr_name}_{era}")
    m_cr = R.RooRealVar("mass", "m_{ee} [GeV]", (low + high) / 2.0, low, high)
    m_cr.setBins(nbins)
    getattr(ws, "import")(m_cr)

    d_cr = R.RooDataHist(f"data_cr_{cr_name}_{era}", f"data_cr_{cr_name}_{era}", R.RooArgList(m_cr))
    for i in range(nbins):
        val = low + (i + 0.5) * bw
        m_orig.setVal(val)
        wt = d_orig.weight(R.RooArgSet(m_orig))
        m_cr.setVal(val)
        d_cr.add(R.RooArgSet(m_cr), wt)
    getattr(ws, "import")(d_cr)

    n_tot = d_cr.sumEntries()
    keep = []

    # Build resonance models
    res_pdfs = []
    res_yields = []
    res_fit_params = {}

    for i, res_info in enumerate(cfg["resonances"]):
        rname = res_info["name"]
        m_pdg = res_info["pdg_mass"]
        tails = get_tails_from_workspace(w_in, era, m_pdg)

        # Resolve variations for this resonance
        this_mean_var = resolve_variation_for_resonance(rname, i, mean_variation, float_mean, cfg["resonances"])
        this_sigma_var = resolve_variation_for_resonance(rname, i, sigma_variation, float_sigma, cfg["resonances"])
        this_tail_var = resolve_variation_for_resonance(rname, i, tail_variation, float_tails, cfg["resonances"])

        # Mean parameter: floating within tolerance/range if requested for this resonance, else fixed
        float_mean_this = should_float_mean_for(rname, float_mean)
        if float_mean_this:
            if mean_range is not None:
                m_lo, m_hi = mean_range
            elif this_mean_var is not None:
                m_lo = min(m_pdg * (1.0 - this_mean_var), m_pdg * (1.0 + this_mean_var))
                m_hi = max(m_pdg * (1.0 - this_mean_var), m_pdg * (1.0 + this_mean_var))
            else:
                m_lo, m_hi = res_info["mean_range"]
            mean_var = R.RooRealVar(
                f"mean_{rname}_{era}", f"mean_{rname}_{era}",
                m_pdg, m_lo, m_hi
            )
        else:
            mean_var = R.RooRealVar(
                f"mean_{rname}_{era}", f"mean_{rname}_{era}",
                m_pdg, max(0.1, m_pdg * 0.5), m_pdg * 2.0
            )
            mean_var.setConstant(True)

        # Sigma parameter: floating within tolerance/range if requested for this resonance, else fixed
        float_sigma_this = should_float_sigma_for(rname, float_sigma)
        s_init = res_info["sigma_init"]
        if float_sigma_this:
            if sigma_range is not None:
                s_lo, s_hi = sigma_range
            elif this_sigma_var is not None:
                s_lo = min(s_init * (1.0 - this_sigma_var), s_init * (1.0 + this_sigma_var))
                s_hi = max(s_init * (1.0 - this_sigma_var), s_init * (1.0 + this_sigma_var))
            else:
                s_lo, s_hi = res_info["sigma_range"]
            sigma_var = R.RooRealVar(
                f"sigma_{rname}_{era}", f"sigma_{rname}_{era}",
                s_init, s_lo, s_hi
            )
        else:
            sigma_var = R.RooRealVar(
                f"sigma_{rname}_{era}", f"sigma_{rname}_{era}",
                s_init, max(1e-4, s_init * 0.1), s_init * 10.0
            )
            sigma_var.setConstant(True)

        # Tail parameters: floating within tolerance if requested for this resonance, else fixed
        float_this = should_float_tails_for(rname, float_tails)
        tail_vars = {}
        if float_this:
            eff_tail_var = this_tail_var if this_tail_var is not None else 0.10
            for p in ["alphaL", "nL", "alphaR", "nR"]:
                val = tails[p]
                lo = min(val * (1.0 - eff_tail_var), val * (1.0 + eff_tail_var))
                hi = max(val * (1.0 - eff_tail_var), val * (1.0 + eff_tail_var))
                p_var = R.RooRealVar(f"{p}_{rname}_{era}", f"{p}_{rname}_{era}", val, lo, hi)
                tail_vars[p] = p_var
                keep.append(p_var)
            al_c = tail_vars["alphaL"]
            nl_c = tail_vars["nL"]
            ar_c = tail_vars["alphaR"]
            nr_c = tail_vars["nR"]
        else:
            al_c = R.RooConstVar(f"alphaL_{rname}_{era}", "", tails["alphaL"])
            nl_c = R.RooConstVar(f"nL_{rname}_{era}", "", tails["nL"])
            ar_c = R.RooConstVar(f"alphaR_{rname}_{era}", "", tails["alphaR"])
            nr_c = R.RooConstVar(f"nR_{rname}_{era}", "", tails["nR"])
            keep.extend([al_c, nl_c, ar_c, nr_c])

        keep.extend([mean_var, sigma_var])

        cb_pdf = R.RooCrystalBall(
            f"cb_{rname}_{era}", res_info["title"],
            m_cr, mean_var, sigma_var, al_c, nl_c, ar_c, nr_c
        )
        keep.append(cb_pdf)

        n_init = cfg["init_fractions"][i] * n_tot
        y_var = R.RooRealVar(f"n_{rname}_{era}", f"n_{rname}_{era}", n_init, 0.0, 2.0 * n_tot)
        keep.append(y_var)

        res_pdfs.append(cb_pdf)
        res_yields.append(y_var)
        res_fit_params[rname] = {
            "mean_var": mean_var,
            "sigma_var": sigma_var,
            "yield_var": y_var,
            "tails": tails,
            "tail_vars": tail_vars if float_this else None,
            "floating_tails": float_this,
            "floating_mean": float_mean_this,
            "floating_sigma": float_sigma_this,
            "tail_variation": this_tail_var,
            "mean_variation": this_mean_var,
            "sigma_variation": this_sigma_var,
            "info": res_info,
        }

    # Build continuum model
    c_type = cfg.get("continuum_type", "constant").lower()
    slope_var = None
    a1_var = None
    a2_var = None
    a3_var = None

    if c_type == "exponential":
        slope_init = -2.0 if cr_name == "omega_phi" else -2.0
        slope_var = R.RooRealVar(f"slope_{cr_name}_{era}", f"slope_{cr_name}_{era}", slope_init, -15.0, 5.0)
        cont_pdf = R.RooExponential(f"bkg_{cr_name}_{era}", "Continuum", m_cr, slope_var)
        keep.extend([slope_var, cont_pdf])
    elif c_type in ["logpoly2", "logpol2"]:
        clen = high - low
        t_expr = f"((2.0*(@0 - {low:.12f})/{clen:.12f}) - 1.0)"
        a1_var = R.RooRealVar(f"a1_{cr_name}_{era}", f"a1_{cr_name}_{era}", -0.5, -15.0, 15.0) #-0.5
        a2_var = R.RooRealVar(f"a2_{cr_name}_{era}", f"a2_{cr_name}_{era}", 0, -15.0, 15.0) #0
        formula_logpoly2 = f"exp(@1*{t_expr} + @2*pow({t_expr}, 2))"
        cont_pdf = R.RooGenericPdf(f"bkg_{cr_name}_{era}", "Continuum", formula_logpoly2, R.RooArgList(m_cr, a1_var, a2_var))
        keep.extend([a1_var, a2_var, cont_pdf])
    elif c_type in ["logpoly3", "logpol3"]:
        clen = high - low
        t_expr = f"((2.0*(@0 - {low:.12f})/{clen:.12f}) - 1.0)"
        a1_var = R.RooRealVar(f"a1_{cr_name}_{era}", f"a1_{cr_name}_{era}", -0.5, -15.0, 15.0)
        a2_var = R.RooRealVar(f"a2_{cr_name}_{era}", f"a2_{cr_name}_{era}", 0.0, -15.0, 15.0)
        a3_var = R.RooRealVar(f"a3_{cr_name}_{era}", f"a3_{cr_name}_{era}", 0.0, -15.0, 15.0)
        formula_logpoly3 = f"exp(@1*{t_expr} + @2*pow({t_expr}, 2) + @3*pow({t_expr}, 3))"
        cont_pdf = R.RooGenericPdf(f"bkg_{cr_name}_{era}", "Continuum", formula_logpoly3, R.RooArgList(m_cr, a1_var, a2_var, a3_var))
        keep.extend([a1_var, a2_var, a3_var, cont_pdf])
    else:  # constant
        cont_pdf = R.RooPolynomial(f"bkg_{cr_name}_{era}", "Continuum", m_cr, R.RooArgList())
        keep.append(cont_pdf)

    n_cont_init = cfg["init_fractions"][-1] * n_tot
    n_cont_var = R.RooRealVar(f"n_cont_{cr_name}_{era}", f"n_cont_{cr_name}_{era}", n_cont_init, 0.0, 2.0 * n_tot)
    keep.append(n_cont_var)

    all_pdfs = R.RooArgList(*res_pdfs, cont_pdf)
    all_yields = R.RooArgList(*res_yields, n_cont_var)
    model = R.RooAddPdf(f"model_CR_{cr_name}_{era}", "Total CR Model", all_pdfs, all_yields)
    keep.append(model)

    print(f">> Fitting CR '{cr_name}' for era {era} on {n_tot:.0f} data events...")
    fit_res = model.fitTo(
        d_cr,
        R.RooFit.Save(),
        R.RooFit.PrintLevel(-1),
        R.RooFit.Strategy(1),
        R.RooFit.Minimizer("Minuit2", "migrad"),
    )

    fit_status = int(fit_res.status())
    cov_qual = int(fit_res.covQual())
    edm = float(fit_res.edm())
    print(f">> Fit completed: status={fit_status}, covQual={cov_qual}, edm={edm:.2e}")

    # Boundary checks and warnings collection
    boundary_warnings = []
    for rname, rdata in res_fit_params.items():
        if rdata["floating_mean"]:
            is_bnd, btype, val, bval = check_boundary_proximity(rdata["mean_var"])
            if is_bnd:
                boundary_warnings.append(
                    f"{rname}: mean is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f}, range: [{rdata['mean_var'].getMin():.4f}, {rdata['mean_var'].getMax():.4f}])"
                )
        if rdata["floating_sigma"]:
            is_bnd, btype, val, bval = check_boundary_proximity(rdata["sigma_var"])
            if is_bnd:
                boundary_warnings.append(
                    f"{rname}: sigma is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f}, range: [{rdata['sigma_var'].getMin():.4f}, {rdata['sigma_var'].getMax():.4f}])"
                )
        if rdata["floating_tails"]:
            for p in ["alphaL", "nL", "alphaR", "nR"]:
                pv = rdata["tail_vars"][p]
                is_bnd, btype, val, bval = check_boundary_proximity(pv)
                if is_bnd:
                    boundary_warnings.append(
                        f"{rname}: tail parameter {p} is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f}, range: [{pv.getMin():.5f}, {pv.getMax():.5f}])"
                    )

    if slope_var:
        is_bnd, btype, val, bval = check_boundary_proximity(slope_var)
        if is_bnd:
            boundary_warnings.append(
                f"continuum slope is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f})"
            )
    if a1_var:
        is_bnd, btype, val, bval = check_boundary_proximity(a1_var)
        if is_bnd:
            boundary_warnings.append(f"continuum a1 is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f})")
    if a2_var:
        is_bnd, btype, val, bval = check_boundary_proximity(a2_var)
        if is_bnd:
            boundary_warnings.append(f"continuum a2 is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f})")
    if a3_var:
        is_bnd, btype, val, bval = check_boundary_proximity(a3_var)
        if is_bnd:
            boundary_warnings.append(f"continuum a3 is at {btype} BOUNDARY: {val:.5f} (limit: {bval:.5f})")

    # Collect fitted results
    cont_dict = {
        "type": c_type,
        "yield": float(n_cont_var.getVal()),
        "yield_error": float(n_cont_var.getError()),
    }
    if c_type == "exponential" and slope_var:
        cont_dict["slope"] = float(slope_var.getVal())
        cont_dict["slope_error"] = float(slope_var.getError())
    elif c_type in ["logpoly2", "logpol2"] and a1_var and a2_var:
        cont_dict["a1"] = float(a1_var.getVal())
        cont_dict["a1_error"] = float(a1_var.getError())
        cont_dict["a2"] = float(a2_var.getVal())
        cont_dict["a2_error"] = float(a2_var.getError())
        cont_dict["slope"] = float(a1_var.getVal())
        cont_dict["slope_error"] = float(a1_var.getError())
    elif c_type in ["logpoly3", "logpol3"] and a1_var and a2_var and a3_var:
        cont_dict["a1"] = float(a1_var.getVal())
        cont_dict["a1_error"] = float(a1_var.getError())
        cont_dict["a2"] = float(a2_var.getVal())
        cont_dict["a2_error"] = float(a2_var.getError())
        cont_dict["a3"] = float(a3_var.getVal())
        cont_dict["a3_error"] = float(a3_var.getError())
        cont_dict["slope"] = float(a1_var.getVal())
        cont_dict["slope_error"] = float(a1_var.getError())
    else:
        cont_dict["slope"] = 0.0
        cont_dict["slope_error"] = 0.0

    result_dict = {
        "cr_name": cr_name,
        "era": era,
        "range": [low, high],
        "fit_status": fit_status,
        "cov_qual": cov_qual,
        "edm": edm,
        "events_in_CR": float(n_tot),
        "boundary_warnings": boundary_warnings,
        "continuum": cont_dict,
        "resonances": {},
    }

    print(f"\n>> Fit Summary for CR '{cr_name}' ({era}):")
    for rname, rdata in res_fit_params.items():
        m_v = rdata["mean_var"]
        s_v = rdata["sigma_var"]
        y_v = rdata["yield_var"]
        is_floating = rdata["floating_tails"]

        tails_out = {
            "alphaL": float(rdata["tail_vars"]["alphaL"].getVal()) if is_floating else float(rdata["tails"]["alphaL"]),
            "nL": float(rdata["tail_vars"]["nL"].getVal()) if is_floating else float(rdata["tails"]["nL"]),
            "alphaR": float(rdata["tail_vars"]["alphaR"].getVal()) if is_floating else float(rdata["tails"]["alphaR"]),
            "nR": float(rdata["tail_vars"]["nR"].getVal()) if is_floating else float(rdata["tails"]["nR"]),
            "floating_tails": is_floating,
        }
        if is_floating:
            tails_out["errors"] = {
                p: float(rdata["tail_vars"][p].getError()) for p in ["alphaL", "nL", "alphaR", "nR"]
            }
            tails_out["ranges"] = {
                p: [float(rdata["tail_vars"][p].getMin()), float(rdata["tail_vars"][p].getMax())] for p in ["alphaL", "nL", "alphaR", "nR"]
            }
            tails_out["at_boundary"] = {
                p: check_boundary_proximity(rdata["tail_vars"][p])[1] for p in ["alphaL", "nL", "alphaR", "nR"]
            }

        result_dict["resonances"][rname] = {
            "mean": float(m_v.getVal()),
            "mean_error": float(m_v.getError()) if rdata["floating_mean"] else 0.0,
            "mean_range": [float(m_v.getMin()), float(m_v.getMax())] if (rdata["floating_mean"] and m_v.hasMin() and m_v.hasMax()) else [float(m_v.getVal()), float(m_v.getVal())],
            "floating_mean": rdata["floating_mean"],
            "mean_variation": rdata["mean_variation"],
            "sigma": float(s_v.getVal()),
            "sigma_error": float(s_v.getError()) if rdata["floating_sigma"] else 0.0,
            "sigma_range": [float(s_v.getMin()), float(s_v.getMax())] if (rdata["floating_sigma"] and s_v.hasMin() and s_v.hasMax()) else [float(s_v.getVal()), float(s_v.getVal())],
            "floating_sigma": rdata["floating_sigma"],
            "sigma_variation": rdata["sigma_variation"],
            "yield": float(y_v.getVal()),
            "yield_error": float(y_v.getError()),
            "tails": tails_out,
            "floating_tails": is_floating,
            "tail_variation": rdata["tail_variation"],
        }

        mean_str = f"mean={m_v.getVal():.5f} +- {m_v.getError():.5f}" if rdata["floating_mean"] else f"mean={m_v.getVal():.5f} (fixed)"
        sigma_str = f"sigma={s_v.getVal():.5f} +- {s_v.getError():.5f}" if rdata["floating_sigma"] else f"sigma={s_v.getVal():.5f} (fixed)"
        print(f"   {rname:10s}: {mean_str}, {sigma_str}, yield={y_v.getVal():.1f} +- {y_v.getError():.1f}")
        if is_floating:
            var_pct = f"{rdata['tail_variation'] * 100:.1f}%" if rdata['tail_variation'] is not None else "10.0%"
            print(f"               tail parameters (floating within +-{var_pct} of signal model):")
            for p in ["alphaL", "nL", "alphaR", "nR"]:
                pv = rdata["tail_vars"][p]
                is_bnd, btype, val, bval = check_boundary_proximity(pv)
                bnd_tag = f" --> [!] AT {btype} BOUNDARY ({bval:.5f})" if is_bnd else ""
                print(f"                 {p:7s}: {val:.5f} +- {pv.getError():.5f}  [range: {pv.getMin():.5f}, {pv.getMax():.5f}]{bnd_tag}")
        else:
            tails = rdata["tails"]
            print(f"               tail parameters (fixed): alphaL={tails['alphaL']:.4f}, nL={tails['nL']:.4f}, alphaR={tails['alphaR']:.4f}, nR={tails['nR']:.4f}")

    if c_type in ["logpoly2", "logpol2"] and a1_var and a2_var:
        print(f"   Continuum : logpoly2 (a1={a1_var.getVal():.5f} +- {a1_var.getError():.5f}, a2={a2_var.getVal():.5f} +- {a2_var.getError():.5f}), yield={n_cont_var.getVal():.1f} +- {n_cont_var.getError():.1f}")
    elif c_type in ["logpoly3", "logpol3"] and a1_var and a2_var and a3_var:
        print(f"   Continuum : logpoly3 (a1={a1_var.getVal():.5f} +- {a1_var.getError():.5f}, a2={a2_var.getVal():.5f} +- {a2_var.getError():.5f}, a3={a3_var.getVal():.5f} +- {a3_var.getError():.5f}), yield={n_cont_var.getVal():.1f} +- {n_cont_var.getError():.1f}")
    elif slope_var:
        print(f"   Continuum : slope={slope_var.getVal():.5f} +- {slope_var.getError():.5f}, yield={n_cont_var.getVal():.1f} +- {n_cont_var.getError():.1f}")
    else:
        print(f"   Continuum : flat (slope=0), yield={n_cont_var.getVal():.1f} +- {n_cont_var.getError():.1f}")

    if boundary_warnings:
        print("\n" + "!" * 80)
        print(f">> [WARNING] {len(boundary_warnings)} PARAMETER(S) AT BOUNDARY LIMIT in CR '{cr_name}' ({era}):")
        for w_msg in boundary_warnings:
            print(f"   [!] {w_msg}")
        print("!" * 80 + "\n")

    # Save to JSON cache
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"{cr_name}_{era}.json")
    with open(cache_path, "w") as f_json:
        json.dump(result_dict, f_json, indent=2)
    print(f">> Saved CR fit parameters to cache: {cache_path}")

    # Log fit results to file in same folder as plots
    log_dir = out_plot_dir if out_plot_dir else cache_dir
    write_cr_fit_log(
        cr_name=cr_name,
        era=era,
        out_dir=log_dir,
        result_dict=result_dict,
        fit_res=fit_res,
        boundary_warnings=boundary_warnings,
        res_fit_params=res_fit_params,
        slope_var=slope_var,
        n_cont_var=n_cont_var,
    )

    # Plot if requested
    if plot and out_plot_dir:
        plot_cr_fit(cr_name, era, m_cr, d_cr, model, cont_pdf, res_pdfs, res_fit_params, result_dict, out_plot_dir, cfg)

    f_in.Close()
    return result_dict


def plot_cr_fit(cr_name, era, m_cr, d_cr, model, cont_pdf, res_pdfs, res_fit_params, result_dict, out_plot_dir, cfg=None):
    """Generate publication-quality plot of the CR preliminary fit."""
    os.makedirs(out_plot_dir, exist_ok=True)
    if cfg is None:
        cfg = CR_DEFINITIONS[cr_name]
    low, high = cfg["low"], cfg["high"]

    R.gStyle.SetPadTickX(1)
    R.gStyle.SetPadTickY(1)

    c = R.TCanvas(f"c_cr_{cr_name}_{era}", f"CR Fit {cr_name} {era}", 800, 800)
    c.Divide(1, 2)

    # Top pad (Fit spectrum)
    c.cd(1)
    R.gPad.SetPad(0, 0.30, 1, 1.0)
    R.gPad.SetBottomMargin(0.002)
    R.gPad.SetLeftMargin(0.12)
    R.gPad.SetRightMargin(0.05)
    R.gPad.SetTopMargin(0.08)
    R.gPad.SetTickx(1)
    R.gPad.SetTicky(1)
    if cr_name in ["omega_phi", "charmonium"]:
        R.gPad.SetLogy()

    frame = m_cr.frame(low, high)
    frame.SetTitle("")
    frame.GetXaxis().SetTitle("")
    frame.GetXaxis().SetLabelSize(0)

    bw = (high - low) / m_cr.getBins()
    frame.GetYaxis().SetTitle(f"Events / {bw*1000:.1f} MeV")
    frame.GetYaxis().SetTitleSize(0.05)
    frame.GetYaxis().SetTitleOffset(1.1)

    d_cr.plotOn(frame, R.RooFit.DataError(R.RooAbsData.Poisson), R.RooFit.MarkerSize(0.6), R.RooFit.Name("data_obs"))

    # Total model curve
    model.plotOn(
        frame,
        R.RooFit.LineColor(R.kAzure + 1),
        R.RooFit.LineWidth(2),
        R.RooFit.Name("model_total"),
    )

    # Continuum curve
    model.plotOn(
        frame,
        R.RooFit.Components(cont_pdf.GetName()),
        R.RooFit.LineColor(R.kGray + 2),
        R.RooFit.LineWidth(2),
        R.RooFit.LineStyle(2),
        R.RooFit.Name("bkg_cont"),
    )

    # Resonance curves
    for rname, rdata in res_fit_params.items():
        pdf_name = f"cb_{rname}_{era}"
        rcolor = rdata["info"]["color"]
        model.plotOn(
            frame,
            R.RooFit.Components(pdf_name),
            R.RooFit.LineColor(rcolor),
            R.RooFit.LineWidth(2),
            R.RooFit.LineStyle(7),
            R.RooFit.Name(f"res_{rname}"),
        )

    # Re-draw data on top
    d_cr.plotOn(frame, R.RooFit.DataError(R.RooAbsData.Poisson), R.RooFit.MarkerSize(0.6))
    frame.Draw()

    # Change minimum/maximum y
    maximum_y = {"omega_phi": 2, "charmonium": 1.5, "upsilon": 1.3}
    frame.SetMaximum(frame.GetMaximum() * maximum_y.get(cr_name, 1.5))
    minimum_y = {"omega_phi": 70, "charmonium": 70, "upsilon": 1}
    frame.SetMinimum(minimum_y.get(cr_name, 0.1))

    # Legend
    leg = R.TLegend(0.55, 0.58, 0.92, 0.89)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextSize(0.035)
    leg.AddEntry("data_obs", "Observed Data", "lep")
    leg.AddEntry("model_total", "Total Fit", "l")
    leg.AddEntry("bkg_cont", "Continuum Bkg", "l")
    for rname, rdata in res_fit_params.items():
        rtitle = rdata["info"]["title"]
        m_val = result_dict["resonances"][rname]["mean"]
        s_val = result_dict["resonances"][rname]["sigma"]
        leg.AddEntry(f"res_{rname}", f"{rtitle} (m={m_val:.4f}, #sigma={s_val:.4f})", "l")
    leg.Draw("same")

    # Header text
    latex = R.TLatex()
    latex.SetNDC()
    latex.SetTextFont(62)
    latex.SetTextSize(0.045)
    latex.DrawLatex(0.12, 0.93, "CMS #bf{#it{Preliminary}}")

    latex.SetTextFont(42)
    latex.SetTextSize(0.04)
    latex.SetTextAlign(31)
    lumi_val = LUMI_MAP.get(era, 7.73)
    latex.DrawLatex(0.95, 0.93, f"{lumi_val:.2f} fb^{{-1}} (13.6 TeV)")

    # Region label
    latex.SetTextAlign(11)
    latex.SetTextSize(0.04)
    latex.DrawLatex(0.16, 0.83, f"Control Region: {cfg['label']}")
    latex.DrawLatex(0.16, 0.77, f"Fit Status: {result_dict['fit_status']}, Cov: {result_dict['cov_qual']}")
    if result_dict.get("boundary_warnings"):
        latex.SetTextColor(R.kRed + 1)
        latex.SetTextSize(0.035)
        latex.DrawLatex(0.16, 0.71, f"[!] {len(result_dict['boundary_warnings'])} parameter(s) at boundary limit")
        latex.SetTextColor(R.kBlack)

    # Bottom pad (Pulls)
    c.cd(2)
    R.gPad.SetPad(0, 0.0, 1, 0.30)
    R.gPad.SetTopMargin(0.005)
    R.gPad.SetBottomMargin(0.35)
    R.gPad.SetLeftMargin(0.12)
    R.gPad.SetRightMargin(0.05)
    R.gPad.SetTickx(1)
    R.gPad.SetTicky(1)

    pull_hist = frame.pullHist("data_obs", "model_total")
    frame_pull = m_cr.frame(low, high)
    frame_pull.SetTitle("")
    frame_pull.GetXaxis().SetTitle("m_{ee} [GeV]")
    frame_pull.GetXaxis().SetTitleSize(0.12)
    frame_pull.GetXaxis().SetLabelSize(0.10)
    frame_pull.GetXaxis().SetTitleOffset(1.1)

    frame_pull.GetYaxis().SetTitle("Pull")
    frame_pull.GetYaxis().SetTitleSize(0.11)
    frame_pull.GetYaxis().SetLabelSize(0.09)
    frame_pull.GetYaxis().SetTitleOffset(0.45)
    frame_pull.GetYaxis().SetRangeUser(-4.5, 4.5)
    frame_pull.GetYaxis().SetNdivisions(505)

    frame_pull.addPlotable(pull_hist, "P")
    frame_pull.Draw()

    line0 = R.TLine(low, 0.0, high, 0.0)
    line0.SetLineColor(R.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("same")

    for yb in [-2.0, 2.0]:
        line_b = R.TLine(low, yb, high, yb)
        line_b.SetLineColor(R.kGray + 1)
        line_b.SetLineStyle(3)
        line_b.Draw("same")

    out_base = os.path.join(out_plot_dir, f"cr_fit_{cr_name}_{era}")
    c.SaveAs(f"{out_base}.png")
    c.SaveAs(f"{out_base}.pdf")
    print(f">> Saved CR fit plot to: {out_base}.png (.pdf)")


def get_or_run_cr_fit(
    cr_name,
    era,
    dataset_path,
    cache_dir="cr_fits",
    refit=False,
    plot=True,
    out_plot_dir=None,
    float_tails=None,
    tail_variation=0.10,
    float_mean=None,
    mean_variation=None,
    mean_range=None,
    float_sigma=None,
    sigma_variation=None,
    sigma_range=None,
    config_path=None,
):
    """
    Get cached CR fit results if available, otherwise run the fit.
    Checks that cached floating tail/mean/sigma settings match request.
    Also validates that cached range and continuum type match the active config.
    """
    cfg_defs = build_cr_definitions(config_path)
    cfg = cfg_defs[cr_name]
    cfg_tag = f"_{Path(config_path).stem}" if config_path else ""
    cache_path = os.path.join(cache_dir, f"{cr_name}_{era}{cfg_tag}.json")
    if not refit and os.path.exists(cache_path):
        try:
            with open(cache_path, "r") as f_json:
                data = json.load(f_json)
            # Verify cached structure and floating parameters consistency
            if "resonances" in data and "continuum" in data:
                cached_range = data.get("range", [])
                want_range = [cfg["low"], cfg["high"]]
                cached_ctype = data.get("continuum", {}).get("type", "").lower()
                want_ctype = cfg.get("continuum_type", "constant").lower()
                range_ok = (len(cached_range) == 2 and abs(cached_range[0] - want_range[0]) < 1e-4 and abs(cached_range[1] - want_range[1]) < 1e-4)
                ctype_ok = (
                    cached_ctype == want_ctype
                    or (cached_ctype in ["logpoly2", "logpol2"] and want_ctype in ["logpoly2", "logpol2"])
                    or (cached_ctype in ["logpoly3", "logpol3"] and want_ctype in ["logpoly3", "logpol3"])
                )

                if not (range_ok and ctype_ok):
                    matches = False
                else:
                    matches = True
                    for i_r, rinfo in enumerate(cfg["resonances"]):
                        rname = rinfo["name"]
                        want_float_tails = should_float_tails_for(rname, float_tails)
                        cached_float_tails = data["resonances"].get(rname, {}).get("floating_tails", False)
                        if want_float_tails != cached_float_tails:
                            matches = False
                            break
                        if want_float_tails:
                            want_tail_var = resolve_variation_for_resonance(rname, i_r, tail_variation, float_tails, cfg["resonances"])
                            cached_tail_var = data["resonances"].get(rname, {}).get("tail_variation", None)
                            if cached_tail_var is not None and want_tail_var is not None and abs(cached_tail_var - want_tail_var) > 1e-5:
                                matches = False
                                break

                        want_float_mean = should_float_mean_for(rname, float_mean)
                        cached_float_mean = data["resonances"].get(rname, {}).get("floating_mean", None)
                        if cached_float_mean is not None and want_float_mean != cached_float_mean:
                            matches = False
                            break
                        elif cached_float_mean is None and float_mean is not None:
                            matches = False
                            break
                        if want_float_mean:
                            want_mean_var = resolve_variation_for_resonance(rname, i_r, mean_variation, float_mean, cfg["resonances"])
                            cached_mean_var = data["resonances"].get(rname, {}).get("mean_variation", None)
                            if cached_mean_var is not None and want_mean_var is not None and abs(cached_mean_var - want_mean_var) > 1e-5:
                                matches = False
                                break

                        want_float_sigma = should_float_sigma_for(rname, float_sigma)
                        cached_float_sigma = data["resonances"].get(rname, {}).get("floating_sigma", None)
                        if cached_float_sigma is not None and want_float_sigma != cached_float_sigma:
                            matches = False
                            break
                        elif cached_float_sigma is None and float_sigma is not None:
                            matches = False
                            break
                        if want_float_sigma:
                            want_sigma_var = resolve_variation_for_resonance(rname, i_r, sigma_variation, float_sigma, cfg["resonances"])
                            cached_sigma_var = data["resonances"].get(rname, {}).get("sigma_variation", None)
                            if cached_sigma_var is not None and want_sigma_var is not None and abs(cached_sigma_var - want_sigma_var) > 1e-5:
                                matches = False
                                break

                    if matches:
                        return data
        except Exception:
            pass

    return run_cr_fit(
        cr_name=cr_name,
        era=era,
        dataset_path=dataset_path,
        cache_dir=cache_dir,
        plot=plot,
        out_plot_dir=out_plot_dir,
        float_tails=float_tails,
        tail_variation=tail_variation,
        float_mean=float_mean,
        mean_variation=mean_variation,
        mean_range=mean_range,
        float_sigma=float_sigma,
        sigma_variation=sigma_variation,
        sigma_range=sigma_range,
        config_path=config_path,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run preliminary fit for resonance control regions.")
    parser.add_argument("--cr", type=str, default="all", choices=["all", "omega_phi", "charmonium", "upsilon"], help="CR to fit")
    parser.add_argument("--era", type=str, default="2022", choices=["2022", "2022EE", "2023", "2023BPix", "all"], help="Era to fit")
    parser.add_argument("--folder_tag", type=str, default="261108", help="Output folder tag")
    parser.add_argument("--dataset_folder_tag", type=str, default="261106", help="Input dataset folder tag")
    parser.add_argument("--out_plot_dir", type=str, default="", help="Directory for fit plots")
    parser.add_argument(
        "--float_tails",
        nargs="*",
        default=None,
        help="List of resonances to float tail parameters within tolerance (e.g. --float_tails jpsi psi2s, or --float_tails all). Default: none",
    )
    parser.add_argument(
        "--tail_variation",
        type=float,
        nargs="+",
        default=[0.10],
        help="Allowed fractional variation for floating tail parameters (default: 0.10, i.e. +-10%%). Can specify multiple values matching --float_tails multiplicity.",
    )
    parser.add_argument(
        "--float_mean", "--float_means",
        dest="float_mean",
        nargs="*",
        default=None,
        help="List of resonances to float mean parameter within tolerance (e.g. --float_mean jpsi psi2s, or --float_mean all). Default: none",
    )
    parser.add_argument(
        "--mean_variation",
        type=float,
        nargs="+",
        default=None,
        help="Allowed fractional variation for floating mean parameter (e.g. 0.05 for +-5%%). Can specify multiple values matching --float_mean multiplicity.",
    )
    parser.add_argument(
        "--mean_range",
        type=float,
        nargs=2,
        default=None,
        help="Explicit [min, max] range for floating mean (e.g. --mean_range 3.0 3.2)",
    )
    parser.add_argument(
        "--float_sigma", "--float_sigmas",
        dest="float_sigma",
        nargs="*",
        default=None,
        help="List of resonances to float sigma parameter within tolerance (e.g. --float_sigma jpsi psi2s, or --float_sigma all). Default: none",
    )
    parser.add_argument(
        "--sigma_variation",
        type=float,
        nargs="+",
        default=None,
        help="Allowed fractional variation for floating sigma parameter (e.g. 0.20 for +-20%%). Can specify multiple values matching --float_sigma multiplicity.",
    )
    parser.add_argument(
        "--sigma_range",
        type=float,
        nargs=2,
        default=None,
        help="Explicit [min, max] range for floating sigma (e.g. --sigma_range 0.01 0.10)",
    )
    parser.add_argument("--refit", action="store_true", help="Force refit even if cache exists")
    parser.add_argument("--cr_definitions", "--cr_config", dest="cr_definitions", type=str, default=None, help="Path to custom CR definitions JSON")
    parser.add_argument("--plot", action="store_true", default=True, help="Generate fit plots")
    parser.add_argument("--no_plot", action="store_false", dest="plot", help="Disable plotting")
    args = parser.parse_args()

    if args.cr_definitions:
        set_cr_definitions_file(args.cr_definitions)
        CR_DEFINITIONS = build_cr_definitions(args.cr_definitions)

    eras = ["2022", "2022EE", "2023", "2023BPix"] if args.era == "all" else [args.era]
    crs = ["omega_phi", "charmonium", "upsilon"] if args.cr == "all" else [args.cr]

    cache_dir = f"cr_fits/{args.folder_tag}"
    if args.out_plot_dir:
        out_plot_dir = args.out_plot_dir
    else:
        out_plot_dir = f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.folder_tag}/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/cr_fits"

    float_tails = args.float_tails if args.float_tails is not None else []
    float_mean = args.float_mean if args.float_mean is not None else []
    float_sigma = args.float_sigma if args.float_sigma is not None else []

    for era in eras:
        dataset_path = f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/background_modelling/datasets/{args.dataset_folder_tag}/{era}/dataset_data_region_full_binned_data_allCorrections_{era}_full.root"
        for cr in crs:
            print(f"\n{'='*70}\n>> Running CR fit: {cr} ({era})\n{'='*70}")
            run_cr_fit(
                cr_name=cr,
                era=era,
                dataset_path=dataset_path,
                cache_dir=cache_dir,
                plot=args.plot,
                out_plot_dir=out_plot_dir,
                float_tails=float_tails,
                tail_variation=args.tail_variation,
                float_mean=float_mean,
                mean_variation=args.mean_variation,
                mean_range=args.mean_range,
                float_sigma=float_sigma,
                sigma_variation=args.sigma_variation,
                sigma_range=args.sigma_range,
                config_path=args.cr_definitions,
            )
