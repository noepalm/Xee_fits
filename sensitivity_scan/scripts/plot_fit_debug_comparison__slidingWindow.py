#!/usr/bin/env python3
"""
SR Fit Debug Comparison Plotter for Sliding-Window Analysis.
Compares multiple FitDiagnostics ROOT files (e.g. different folder tags, fit tags,
or CR configurations) in the Signal Region (SR) only, with:
- Per-configuration color coding and per-component line styles (Total S+B, Non-res. bkg, Signal)
- Optional resonant background leakage curves (--plot_resonances)
- Side-by-side offset S+B pulls in the bottom pad for clear comparison
- Input syntax aligned with plot_limits_comparison.py + mass selector syntax
"""

import argparse
import glob
import math
import os
import re
from pathlib import Path
import ROOT as R

R.gROOT.SetBatch(True)
R.gStyle.SetOptStat(0)

BASE_SENSITIVITY_DIR = "/eos/home-n/npalmeri/www/DiElectron/sensitivity"

LUMI_MAP = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.57,
}

RESONANCE_NAMES = ["omega", "phi", "jpsi", "psi2s", "upsilon1s", "upsilon2s"]
RESONANCE_TITLES = {
    "omega": "#omega",
    "phi": "#phi",
    "jpsi": "J/#psi",
    "psi2s": "#psi(2S)",
    "upsilon1s": "#Upsilon(1S)",
    "upsilon2s": "#Upsilon(2S)",
}

CONFIG_COLORS = [
    R.kAzure + 1,
    R.kRed + 1,
    R.kGreen + 2,
    R.kOrange + 7,
    R.kViolet + 1,
    R.kCyan + 2,
]
PULL_MARKERS = [20, 21, 22, 23, 24, 25]

PULL_YMIN = -4.5
PULL_YMAX = 4.5
AUTO_YMAX_FACTOR = 1.35
AUTO_YMIN_FACTOR = 0.5
ABS_YMIN_FLOOR = 0.5


def parse_mass_selector(selector):
    """Parse mass selection syntax ('min:max', 'm1,m2,m3', or 'm')."""
    if not selector:
        return None
    s = selector.strip()
    if not s:
        return None
    if ":" in s:
        parts = [p.strip() for p in s.split(":")]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"Invalid mass range syntax: '{selector}'. Expected 'min:max'.")
        m_min, m_max = float(parts[0]), float(parts[1])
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
        return selector["min"] - 1e-6 <= mass <= selector["max"] + 1e-6
    return any(abs(mass - p) < 1e-6 for p in selector["points"])


def infer_cat_and_era(folder_path, cli_cat=None, cli_era=None):
    """Infer category and era from folder basename like 'inclusive_allYears' or 'inclusive_2022'."""
    base = os.path.basename(os.path.normpath(folder_path))
    cat = cli_cat
    era = cli_era
    if "_" in base:
        parts = base.split("_", 1)
        if cat is None and parts[0] in ["inclusive", "etaCombination", "dRCombination", "eta", "dR"]:
            cat = parts[0]
        if era is None and parts[1] in LUMI_MAP:
            era = parts[1]
    if cat is None:
        cat = "inclusive"
    if era is None:
        for e in LUMI_MAP:
            if e in folder_path:
                era = e
                break
    if era is None:
        era = "allYears"
    return cat, era


def resolve_base_dir(folder):
    return folder if os.path.isabs(folder) else os.path.join(BASE_SENSITIVITY_DIR, folder)


def discover_masses_in_folder(base_dir):
    """Return sorted list of float masses from M* (or ee/*) subdirectories."""
    masses = set()
    if not os.path.isdir(base_dir):
        return []
    for entry in os.listdir(base_dir):
        full = os.path.join(base_dir, entry)
        if not os.path.isdir(full):
            continue
        m = re.match(r"^M([0-9]+(?:\.[0-9]+)?)$", entry)
        if m:
            masses.add(float(m.group(1)))
    if not masses and os.path.isdir(os.path.join(base_dir, "ee")):
        for entry in os.listdir(os.path.join(base_dir, "ee")):
            try:
                masses.add(float(entry))
            except ValueError:
                pass
    return sorted(masses)


def resolve_fit_file(folder, mass, fit_tag="", era=None, cat=None):
    """Locate fitDiagnostics_*.root for a given folder, mass, fit_tag, era, cat."""
    base_dir = resolve_base_dir(folder)
    cat_name, era_name = infer_cat_and_era(base_dir, cat, era)
    tag_clean = "" if (fit_tag is None or str(fit_tag).strip().lower() in ["none", "nominal", "null", ""]) else str(fit_tag).strip()
    tag_label = "" if tag_clean == "" else f"_{tag_clean}"

    mass_names = []
    for fmt in [f"{mass:g}", f"{mass:.2f}", f"{mass:.1f}"]:
        if fmt not in mass_names:
            mass_names.append(fmt)

    candidate_dirs = []
    for mn in mass_names:
        candidate_dirs.append(os.path.join(base_dir, f"M{mn}"))
        candidate_dirs.append(os.path.join(base_dir, "ee", mn))
    candidate_dirs.append(base_dir)

    for mdir in candidate_dirs:
        if not os.path.isdir(mdir):
            continue
        exact = os.path.join(mdir, f"fitDiagnostics_{cat_name}{tag_label}_{era_name}.root")
        if os.path.isfile(exact):
            return exact, cat_name, era_name
        # Fallback glob inside mass directory
        if tag_label:
            pats = glob.glob(os.path.join(mdir, f"fitDiagnostics*{tag_label}*{era_name}*.root"))
        else:
            pats = [
                p for p in glob.glob(os.path.join(mdir, f"fitDiagnostics_{cat_name}_{era_name}.root"))
            ]
        if pats:
            return sorted(pats)[0], cat_name, era_name

    return None, cat_name, era_name


SUBERAS = ["2022", "2022EE", "2023", "2023BPix"]
SUBERA_TO_CH = {"2022": "ch1", "2022EE": "ch2", "2023": "ch3", "2023BPix": "ch4"}


def list_sr_suberas(fit_file):
    """Return ordered list of suberas present as SR channels in a fitDiagnostics ROOT file."""
    f_fit = R.TFile.Open(str(fit_file), "READ")
    if not f_fit or f_fit.IsZombie():
        return []
    d_stage = f_fit.Get("shapes_fit_s") or f_fit.Get("shapes_fit_b") or f_fit.Get("shapes_prefit")
    if not d_stage:
        f_fit.Close()
        return []
    avail = [k.GetName() for k in d_stage.GetListOfKeys()]
    f_fit.Close()
    found = []
    for se in SUBERAS:
        ch_fallback = SUBERA_TO_CH[se]
        if any(("SR" in c or "sr" in c) and c.endswith(f"_{se}") for c in avail) or (ch_fallback in avail):
            found.append(se)
    return found


def extract_sr_fit_data(fit_file, era, channel_override=None, load_resonances=False, target_subera=None):
    """Open fitDiagnostics ROOT file and extract SR shapes, data, and fit metadata."""
    f_fit = R.TFile.Open(str(fit_file), "READ")
    if not f_fit or f_fit.IsZombie():
        raise FileNotFoundError(f"Failed to open fit diagnostics file: {fit_file}")

    d_s = f_fit.Get("shapes_fit_s")
    d_b = f_fit.Get("shapes_fit_b")
    d_pre = f_fit.Get("shapes_prefit")
    d_stage = d_s or d_b or d_pre
    if not d_stage:
        f_fit.Close()
        raise RuntimeError(f"No shapes directory found in {fit_file}")

    sr_channel = channel_override
    if not sr_channel:
        available_channels = [k.GetName() for k in d_stage.GetListOfKeys()]
        match_era = target_subera if target_subera else era
        candidates = [c for c in available_channels if ("SR" in c or "sr" in c) and c.endswith(f"_{match_era}")]
        if not candidates and match_era in SUBERA_TO_CH and SUBERA_TO_CH[match_era] in available_channels:
            candidates = [SUBERA_TO_CH[match_era]]
        if not candidates and match_era == "allYears":
            candidates = [c for c in available_channels if "SR" in c or "sr" in c]
        if not candidates:
            f_fit.Close()
            raise RuntimeError(f"Could not identify SR channel for '{match_era}' among: {available_channels} in {fit_file}")
        sr_channel = candidates[0]

    dir_s = d_s.Get(sr_channel) if d_s else None
    dir_b = d_b.Get(sr_channel) if d_b else None
    ref_dir = dir_s if dir_s else dir_b
    if not ref_dir:
        f_fit.Close()
        raise RuntimeError(f"Channel {sr_channel} not found in {fit_file}")

    def _clone_obj(obj, suffix):
        if not obj:
            return None
        c = obj.Clone(f"{obj.GetName()}_{suffix}")
        if hasattr(c, "SetDirectory"):
            c.SetDirectory(0)
        return c

    uid = re.sub(r"[^a-zA-Z0-9_]", "_", os.path.basename(os.path.dirname(fit_file)) + "_" + str(id(f_fit)))

    data_graph = _clone_obj(ref_dir.Get("data"), f"data_{uid}")
    sb_total = _clone_obj(dir_s.Get("total") if dir_s else None, f"sb_{uid}")
    bkg_total = _clone_obj(dir_b.Get("total_background") if dir_b else None, f"bonly_{uid}")
    sig_shape = _clone_obj(dir_s.Get("Zd") if dir_s else None, f"sig_{uid}")

    nonres_candidates = ["dy", "nonresonant", "nonresonant_bkg", "bkg_nonres"]
    nonres_s = None
    nonres_b = None
    if dir_s:
        for name in nonres_candidates:
            h = dir_s.Get(name)
            if h:
                nonres_s = _clone_obj(h, f"nonres_s_{uid}")
                break
    if dir_b:
        for name in nonres_candidates:
            h = dir_b.Get(name)
            if h:
                nonres_b = _clone_obj(h, f"nonres_b_{uid}")
                break

    res_shapes = {}
    if load_resonances and dir_s:
        for rname in RESONANCE_NAMES:
            hr = dir_s.Get(rname)
            if hr and hr.Integral() > 1e-6:
                res_shapes[rname] = _clone_obj(hr, f"res_{rname}_{uid}")

    # Fit parameter values (r, rLoErr, rHiErr)
    signal_r, r_lo, r_hi = 0.0, 0.0, 0.0
    has_r = False
    tree_sb = f_fit.Get("tree_fit_sb")
    if tree_sb and tree_sb.GetEntries() > 0:
        tree_sb.GetEntry(0)
        signal_r = getattr(tree_sb, "r", 0.0)
        r_lo = getattr(tree_sb, "rLoErr", 0.0)
        r_hi = getattr(tree_sb, "rHiErr", 0.0)
        if r_lo == 0.0 and r_hi == 0.0:
            r_err = getattr(tree_sb, "rErr", 0.0)
            r_lo, r_hi = r_err, r_err
        has_r = True

    f_fit.Close()

    h_ref = sb_total or bkg_total or nonres_s or nonres_b
    if not h_ref:
        raise RuntimeError(f"No reference histograms found in {sr_channel} ({fit_file})")

    axis = h_ref.GetXaxis()
    return {
        "sr_channel": sr_channel,
        "data_graph": data_graph,
        "sb_total": sb_total,
        "bkg_total": bkg_total,
        "nonres": nonres_s or nonres_b,
        "sig_shape": sig_shape,
        "res_shapes": res_shapes,
        "signal_r": signal_r,
        "r_lo": r_lo,
        "r_hi": r_hi,
        "has_r": has_r,
        "xmin": axis.GetXmin(),
        "xmax": axis.GetXmax(),
        "nbins": h_ref.GetNbinsX(),
        "bin_width": h_ref.GetBinWidth(1),
    }


def compute_chi2_and_pulls(data_graph, sb_total, m_min, m_max):
    """Compute chi2/ndof and (x, pull) points for S+B fit wrt observed data."""
    chi2 = 0.0
    ndof_pts = 0
    pulls = []
    if data_graph and sb_total:
        for i in range(data_graph.GetN()):
            x = data_graph.GetPointX(i)
            if not (m_min <= x <= m_max):
                continue
            y_data = data_graph.GetPointY(i)
            b_idx = sb_total.FindBin(x)
            y_fit = sb_total.GetBinContent(b_idx)
            ey = data_graph.GetErrorYhigh(i) if y_data < y_fit else data_graph.GetErrorYlow(i)
            if ey <= 0:
                ey = max(data_graph.GetErrorY(i), 1.0)
            pull = (y_data - y_fit) / ey
            chi2 += pull * pull
            ndof_pts += 1
            pulls.append((x, pull))
    ndof = max(ndof_pts - 4, 1)
    return chi2, ndof, pulls


def plot_mass_comparison(mass, entries, args, out_dir, subera_label=None):
    """Render SR fit comparison canvas (top: distributions, bottom: S+B pulls) for one mass."""
    mass_str = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"

    m_min = args.xmin if args.xmin is not None else min(e["data"]["xmin"] for e in entries)
    m_max = args.xmax if args.xmax is not None else max(e["data"]["xmax"] for e in entries)
    bin_width = entries[0]["data"]["bin_width"]
    nbins_dummy = max(int(round((m_max - m_min) / bin_width)), 1)

    # Determine Y-bounds across all entries
    window_max = 0.0
    window_min = float("inf")
    for e in entries:
        d = e["data"]
        dg = d["data_graph"]
        if dg:
            for i in range(dg.GetN()):
                x = dg.GetPointX(i)
                if m_min <= x <= m_max:
                    y = dg.GetPointY(i)
                    ey = dg.GetErrorYhigh(i)
                    window_max = max(window_max, y + ey)
                    if y > 0:
                        window_min = min(window_min, max(y - ey, 0.1))
        bkg_hist_for_bounds = d["bkg_total"] if args.total_bkg else d["nonres"]
        for h in [d["sb_total"], bkg_hist_for_bounds, d["sig_shape"]]:
            if h:
                for b in range(1, h.GetNbinsX() + 1):
                    x = h.GetBinCenter(b)
                    if m_min <= x <= m_max:
                        val = h.GetBinContent(b)
                        window_max = max(window_max, val)
                        if val > 0:
                            window_min = min(window_min, val)

    if window_min == float("inf"):
        window_min = ABS_YMIN_FLOOR
    if window_max <= 0:
        window_max = 10.0

    y_max = args.ymax if args.ymax is not None else window_max * (AUTO_YMAX_FACTOR if not args.logy else 4.0)
    y_min = args.ymin if args.ymin is not None else max(window_min * AUTO_YMIN_FACTOR, ABS_YMIN_FLOOR)

    # Canvas setup
    c = R.TCanvas(f"c_cmp_M{mass_str}", f"c_cmp_M{mass_str}", 900, 850)
    c.Divide(1, 2)

    # Top pad
    c.cd(1)
    p_top = R.gPad
    p_top.SetPad(0, 0.32, 1, 1)
    p_top.SetBottomMargin(0.002)
    p_top.SetLeftMargin(0.12)
    p_top.SetRightMargin(0.05)
    if args.logy:
        p_top.SetLogy()

    h_dummy = R.TH1F(f"h_dummy_M{mass_str}", "", nbins_dummy, m_min, m_max)
    h_dummy.SetTitle("")
    h_dummy.GetXaxis().SetRangeUser(m_min, m_max)
    h_dummy.GetXaxis().SetLabelSize(0)
    h_dummy.GetXaxis().SetTitleSize(0)
    h_dummy.GetYaxis().SetRangeUser(y_min, y_max)
    h_dummy.GetYaxis().SetTitle(f"Events / {round(bin_width, 4)} GeV")
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.Draw("AXIS")

    # Draw data points once (using widest/first data graph)
    ref_data = entries[0]["data"]["data_graph"]
    if ref_data:
        ref_data.SetMarkerStyle(20)
        ref_data.SetMarkerSize(0.75)
        ref_data.SetLineColor(R.kBlack)
        ref_data.SetLineWidth(1)
        ref_data.Draw("P SAME")

    # Style and draw curves for each configuration
    keep_objs = [h_dummy]
    pull_graphs = []
    chi2_results = []

    for idx, e in enumerate(entries):
        col = CONFIG_COLORS[idx % len(CONFIG_COLORS)]
        d = e["data"]

        bkg_curve = d["bkg_total"] if args.total_bkg else d["nonres"]
        if bkg_curve:
            bkg_curve.SetLineColor(col)
            bkg_curve.SetLineWidth(2)
            bkg_curve.SetLineStyle(2)  # Dashed: B-only total or non-resonant bkg
            bkg_curve.Draw("SAME HIST")

        if d["sig_shape"]:
            d["sig_shape"].SetLineColor(col)
            d["sig_shape"].SetLineWidth(2)
            d["sig_shape"].SetLineStyle(3)  # Dotted: signal
            d["sig_shape"].Draw("SAME HIST")

        if args.plot_resonances:
            for rname, hr in d["res_shapes"].items():
                hr.SetLineColor(col)
                hr.SetLineWidth(1)
                hr.SetLineStyle(7)
                hr.Draw("SAME HIST")

        if d["sb_total"]:
            d["sb_total"].SetLineColor(col)
            d["sb_total"].SetLineWidth(2)
            d["sb_total"].SetLineStyle(1)  # Solid: Total S+B fit
            d["sb_total"].Draw("SAME HIST")

        chi2, ndof, pull_pts = compute_chi2_and_pulls(d["data_graph"] or ref_data, d["sb_total"], m_min, m_max)
        chi2_results.append((chi2, ndof))

        pg = R.TGraphAsymmErrors()
        for px, py in pull_pts:
            pidx = pg.GetN()
            pg.SetPoint(pidx, px, py)
            pg.SetPointError(pidx, 0, 0, 1, 1)
        pg.SetMarkerStyle(PULL_MARKERS[idx % len(PULL_MARKERS)])
        pg.SetMarkerSize(0.6)
        pg.SetMarkerColor(col)
        pg.SetLineColor(col)
        pull_graphs.append(pg)
        keep_objs.append(pg)

    # Legend
    n_cfg = len(entries)
    leg_xmin = args.legend_xmin if args.legend_xmin is not None else 0.36
    leg_ymin = args.legend_ymin if args.legend_ymin is not None else 0.06
    leg_width = args.legend_width if args.legend_width is not None else 0.56
    leg_height = args.legend_height if args.legend_height is not None else min(0.50, 0.08 + 0.14 * n_cfg)

    legend = R.TLegend(leg_xmin, leg_ymin, min(leg_xmin + leg_width, 0.94), min(leg_ymin + leg_height, 0.88))
    legend.SetFillStyle(0)
    legend.SetBorderSize(0)
    legend.SetTextFont(42)
    legend.SetTextSize(args.legend_textsize if args.legend_textsize is not None else (0.023 if n_cfg <= 2 else 0.019))

    if ref_data:
        legend.AddEntry(ref_data, f"Data (m_{{X}} = {mass_str} GeV)", "pe")

    for idx, e in enumerate(entries):
        d = e["data"]
        lbl = e["label"]
        chi2, ndof = chi2_results[idx]
        r_chi2 = chi2 / ndof if ndof > 0 else 0.0
        if d["sb_total"]:
            r_str = f", r={d['signal_r']:.2g}^{{+{d['r_hi']:.2g}}}_{{-{d['r_lo']:.2g}}}" if d["has_r"] else ""
            legend.AddEntry(d["sb_total"], f"{lbl}: Total S+B (#chi^{{2}}/ndof={chi2:.1f}/{ndof}={r_chi2:.2f}{r_str})", "l")
        bkg_curve = d["bkg_total"] if args.total_bkg else d["nonres"]
        bkg_lbl = "Total B-only" if args.total_bkg else "Non-res. bkg"
        if bkg_curve:
            legend.AddEntry(bkg_curve, f"{lbl}: {bkg_lbl} ({bkg_curve.Integral():.0f})", "l")
        if d["sig_shape"]:
            legend.AddEntry(d["sig_shape"], f"{lbl}: Signal ({d['sig_shape'].Integral():.1f})", "l")
        if args.plot_resonances and d["res_shapes"]:
            first_res = next(iter(d["res_shapes"].values()))
            legend.AddEntry(first_res, f"{lbl}: Resonant bkg", "l")

    legend.Draw()
    keep_objs.append(legend)

    # CMS Headings
    latex_cms = R.TLatex()
    latex_cms.SetNDC()
    latex_cms.SetTextFont(61)
    latex_cms.SetTextSize(0.05)
    latex_cms.DrawLatex(0.12, 0.92, "CMS")

    latex_prelim = R.TLatex()
    latex_prelim.SetNDC()
    latex_prelim.SetTextFont(52)
    latex_prelim.SetTextSize(0.04)
    latex_prelim.DrawLatex(0.20, 0.92, "Preliminary")

    era_ref = entries[0]["era"]
    lumi_key = subera_label if subera_label else era_ref
    lumi_val = float(args.lumi) if args.lumi is not None else LUMI_MAP.get(lumi_key, 58.57)
    latex_lumi = R.TLatex()
    latex_lumi.SetNDC()
    latex_lumi.SetTextFont(42)
    latex_lumi.SetTextSize(0.045)
    latex_lumi.SetTextAlign(31)
    era_note = f"{subera_label} (allYears fit), " if subera_label else ""
    latex_lumi.DrawLatex(0.95, 0.92, f"{era_note}{lumi_val:.2f}" + " fb^{#font[122]{\55}1} (13.6 TeV)")

    # Bottom pad (Pulls)
    c.cd(2)
    p_bot = R.gPad
    p_bot.SetPad(0, 0, 1, 0.32)
    p_bot.SetBottomMargin(0.25)
    p_bot.SetTopMargin(0.02)
    p_bot.SetLeftMargin(0.12)
    p_bot.SetRightMargin(0.05)

    h_pull_dummy = R.TH1F(f"h_pull_dummy_M{mass_str}", "", nbins_dummy, m_min, m_max)
    h_pull_dummy.SetTitle("")
    h_pull_dummy.GetXaxis().SetRangeUser(m_min, m_max)
    h_pull_dummy.GetXaxis().SetTitle("m_{ee} [GeV]")
    h_pull_dummy.GetXaxis().SetLabelSize(0.08)
    h_pull_dummy.GetXaxis().SetTitleSize(0.10)
    h_pull_dummy.GetYaxis().SetTitle("Pulls (S+B)")
    h_pull_dummy.GetYaxis().SetLabelSize(0.075)
    h_pull_dummy.GetYaxis().SetTitleSize(0.095)
    h_pull_dummy.GetYaxis().SetTitleOffset(0.42)
    h_pull_dummy.GetYaxis().SetRangeUser(PULL_YMIN, PULL_YMAX)
    h_pull_dummy.GetYaxis().SetNdivisions(505)
    h_pull_dummy.Draw("AXIS")
    keep_objs.append(h_pull_dummy)

    line0 = R.TLine(m_min, 0, m_max, 0)
    line0.SetLineColor(R.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("SAME")
    keep_objs.append(line0)

    for y_band in [-2.0, 2.0]:
        lb = R.TLine(m_min, y_band, m_max, y_band)
        lb.SetLineColor(R.kGray + 1)
        lb.SetLineStyle(3)
        lb.Draw("SAME")
        keep_objs.append(lb)

    for pg in pull_graphs:
        pg.Draw("P E1 SAME")

    leg_pull = R.TLegend(0.14, 0.78, min(0.14 + 0.25 * n_cfg, 0.92), 0.95)
    leg_pull.SetNColumns(n_cfg)
    leg_pull.SetBorderSize(0)
    leg_pull.SetFillStyle(0)
    leg_pull.SetTextFont(42)
    leg_pull.SetTextSize(0.065)
    for idx, e in enumerate(entries):
        leg_pull.AddEntry(pull_graphs[idx], e["label"], "pe")
    leg_pull.Draw()
    keep_objs.append(leg_pull)

    tag_label = f"_{args.tag}" if args.tag else ""
    era_suffix = f"{era_ref}_{subera_label}" if subera_label else era_ref
    out_dir.mkdir(parents=True, exist_ok=True)
    for ext in ["png", "pdf"]:
        out_file = out_dir / f"fit_comparison_SR_M{mass_str}{tag_label}_{era_suffix}.{ext}"
        c.SaveAs(str(out_file))

    print(f">> [OK] Saved comparison plot: {out_dir}/fit_comparison_SR_M{mass_str}{tag_label}_{era_suffix}.png (.pdf)")
    c.Close()


def main():
    parser = argparse.ArgumentParser(description="Compare sliding-window SR FitDiagnostics across multiple folders/configurations.")
    parser.add_argument("-i", "--input_folders", type=str, nargs="+", required=True, help="Input folders containing M*/fitDiagnostics_*.root")
    parser.add_argument("-f", "--fit_tags", type=str, nargs="*", default=[], help="Fit tags matching input_folders (use '' for nominal)")
    parser.add_argument("-l", "--labels", type=str, nargs="*", default=[], help="Legend labels matching input_folders")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output directory")
    parser.add_argument("-m", "--masses", "--mass", "--mass_select", "--mass_selector", "--points", dest="masses", type=str, required=True, help="Mass selector: 'm', 'm1,m2,m3', or 'min:max'")
    parser.add_argument("-e", "--era", type=str, default=None, choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help="Era override (auto-inferred from folder name if omitted)")
    parser.add_argument("--cat", type=str, default=None, help="Category override (auto-inferred from folder name if omitted)")
    parser.add_argument("--channel", type=str, default=None, help="SR channel name override (default: auto-detect ch_SR_{era})")
    parser.add_argument("--lumi", type=str, default=None, help="Luminosity in fb^-1 for CMS label")
    parser.add_argument("--tag", type=str, default="", help="Tag suffix for output filenames")
    parser.add_argument("--logy", dest="logy", action="store_true", default=True, help="Use logarithmic y-axis (default: True)")
    parser.add_argument("--linear", dest="logy", action="store_false", help="Use linear y-axis")
    parser.add_argument("--xmin", type=float, default=None, help="Custom minimum mass boundary")
    parser.add_argument("--xmax", type=float, default=None, help="Custom maximum mass boundary")
    parser.add_argument("--ymin", type=float, default=None, help="Custom minimum y value")
    parser.add_argument("--ymax", type=float, default=None, help="Custom maximum y value")
    parser.add_argument("--plot_resonances", action="store_true", default=False, help="Overlay resonant background leakage curves (default: False)")
    parser.add_argument("--total_bkg", "--total_bonly", "--show_bonly", "--bonly", dest="total_bkg", action="store_true", default=False, help="Plot total B-only background (shapes_fit_b/total_background) instead of only the non-resonant component")
    parser.add_argument("--legend_xmin", type=float, default=None, help="Legend xmin (NDC)")
    parser.add_argument("--legend_ymin", type=float, default=None, help="Legend ymin (NDC)")
    parser.add_argument("--legend_width", type=float, default=None, help="Legend width (NDC)")
    parser.add_argument("--legend_height", type=float, default=None, help="Legend height (NDC)")
    parser.add_argument("--legend_textsize", type=float, default=None, help="Legend text size")

    args = parser.parse_args()

    n_in = len(args.input_folders)
    fit_tags = args.fit_tags if args.fit_tags else [""] * n_in
    if len(fit_tags) != n_in:
        raise ValueError("If --fit_tags is provided, its length must match --input_folders (use '' for nominal).")

    if args.labels:
        if len(args.labels) != n_in:
            raise ValueError("If --labels is provided, its length must match --input_folders.")
        labels = args.labels
    else:
        basenames = [os.path.basename(os.path.normpath(f)) for f in args.input_folders]
        if len(set(basenames)) == len(basenames):
            labels = basenames
        else:
            labels = [f.strip("/").split("/")[0] for f in args.input_folders]

    selector = parse_mass_selector(args.masses)
    if selector and selector["mode"] == "list":
        target_masses = selector["points"]
    else:
        avail = discover_masses_in_folder(resolve_base_dir(args.input_folders[0]))
        target_masses = [m for m in avail if mass_is_selected(m, selector)]

    if not target_masses:
        raise RuntimeError(f"No mass points matched selector '{args.masses}' in {args.input_folders[0]}")

    out_dir = Path(args.output_folder)
    print(f">> Comparing {n_in} configurations across {len(target_masses)} mass point(s): {target_masses}")

    for mass in target_masses:
        resolved = []
        missing = False
        for folder, ftag, lbl in zip(args.input_folders, fit_tags, labels):
            fit_file, cat_name, era_name = resolve_fit_file(folder, mass, ftag, era=args.era, cat=args.cat)
            if not fit_file:
                print(f"!! [M{mass:g}] Missing fitDiagnostics root file for '{lbl}' in {resolve_base_dir(folder)} (fit_tag='{ftag}')")
                missing = True
                break
            resolved.append((fit_file, cat_name, era_name, lbl))

        if missing or not resolved:
            continue

        # If era is allYears and no manual channel override is given, project the allYears fit onto all available suberas
        suberas_to_plot = [None]
        if not args.channel and any(e_name == "allYears" for _, _, e_name, _ in resolved):
            suberas_found = list_sr_suberas(resolved[0][0])
            if len(suberas_found) > 1:
                suberas_to_plot = suberas_found

        for subera in suberas_to_plot:
            entries = []
            for fit_file, cat_name, era_name, lbl in resolved:
                t_sub = subera if era_name == "allYears" else None
                data = extract_sr_fit_data(
                    fit_file,
                    era_name,
                    channel_override=args.channel,
                    load_resonances=args.plot_resonances,
                    target_subera=t_sub,
                )
                entries.append({"label": lbl, "fit_file": fit_file, "era": era_name, "cat": cat_name, "data": data})

            plot_mass_comparison(mass, entries, args, out_dir, subera_label=subera)


if __name__ == "__main__":
    main()
