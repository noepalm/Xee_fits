#!/usr/bin/env python3
"""
Dedicated Fit Debug Plotter for Sliding-Window Signal Region (SR ONLY).
Plots data, S+B fit, B-only fit, background components, and signal for the SR channel,
with pull distributions below, CLI-driven x-axis bounds, legend positioning,
and option to show or hide individual resonant background components.
"""

import os
import sys
import math
import argparse
from pathlib import Path
import ROOT as R

R.gROOT.SetBatch(True)
R.gStyle.SetOptStat(0)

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

# Distinguishable colors for individual resonant leakage components
RESONANCE_COLORS = {
    "omega": R.kOrange + 7,
    "phi": R.kCyan + 2,
    "jpsi": R.kViolet + 1,
    "psi2s": R.kTeal + 2,
    "upsilon1s": R.kMagenta + 2,
    "upsilon2s": R.kGreen + 3,
}

PULL_YMIN = -4.5
PULL_YMAX =  4.5
AUTO_YMAX_FACTOR = 1.35
AUTO_YMIN_FACTOR = 0.5
ABS_YMIN_FLOOR   = 0.5


def str2bool(v):
    if isinstance(v, bool):
        return v
    if v.lower() in ("yes", "true", "t", "y", "1"):
        return True
    elif v.lower() in ("no", "false", "f", "n", "0"):
        return False
    else:
        raise argparse.ArgumentTypeError("Boolean value expected.")


def parse_args():
    parser = argparse.ArgumentParser(description="Plot sliding-window SR fit debug distributions.")
    parser.add_argument("-f", "--fit_file", type=str, required=True, help="Path to fitDiagnostics ROOT file")
    parser.add_argument("-m", "--mass", type=float, required=True, help="Hypothesized mass value [GeV]")
    parser.add_argument("-e", "--era", type=str, default="2022", choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help="Era")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output directory")
    parser.add_argument("--tag", type=str, default="", help="Tag suffix for output filename")
    parser.add_argument("--channel", type=str, default=None, help="SR channel name override (default: auto-detect ch_SR_{era})")
    parser.add_argument("--logy", dest="logy", action="store_true", default=True, help="Use logarithmic y-axis (default: True)")
    parser.add_argument("--linear", dest="logy", action="store_false", help="Use linear y-axis")

    # Range controls
    parser.add_argument("--xmin", type=float, default=None, help="Custom minimum mass boundary")
    parser.add_argument("--xmax", type=float, default=None, help="Custom maximum mass boundary")
    parser.add_argument("--ymin", type=float, default=None, help="Custom minimum y value")
    parser.add_argument("--ymax", type=float, default=None, help="Custom maximum y value")

    # Legend controls
    parser.add_argument("--legend_xmin", type=float, default=None, help="Legend xmin (NDC, default: 0.52)")
    parser.add_argument("--legend_ymin", type=float, default=None, help="Legend ymin (NDC, default: 0.12)")
    parser.add_argument("--legend_width", type=float, default=None, help="Legend width (NDC, default: 0.43)")
    parser.add_argument("--legend_height", type=float, default=None, help="Legend height (NDC, auto-calculated if None)")
    parser.add_argument("--legend_textsize", type=float, default=None, help="Legend text size (default: auto)")

    # Component controls
    parser.add_argument("--no_components", action="store_true", default=False, help="Do not plot individual resonant/non-resonant background curves")
    parser.add_argument("--plot_resonances", action="store_true", default=True, help="Plot individual resonant leakage curves (default: True)")
    parser.add_argument("--no_resonances", dest="plot_resonances", action="store_false", help="Disable plotting individual resonant leakage curves")

    return parser.parse_args()


def main():
    args = parse_args()
    mass_string = f"{args.mass:.2f}" if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}"

    f_fit = R.TFile.Open(str(args.fit_file), "READ")
    if not f_fit or f_fit.IsZombie():
        raise FileNotFoundError(f"Failed to open fit diagnostics file: {args.fit_file}")

    d_s = f_fit.Get("shapes_fit_s")
    d_b = f_fit.Get("shapes_fit_b")
    d_pre = f_fit.Get("shapes_prefit")
    d_stage = d_s or d_b or d_pre
    if not d_stage:
        raise RuntimeError(f"No shapes directory found in {args.fit_file}")

    # Determine SR channel name
    sr_channel = args.channel
    if not sr_channel:
        available_channels = [k.GetName() for k in d_stage.GetListOfKeys()]
        # Prefer ch_SR_{era}
        candidates = [c for c in available_channels if ("SR" in c or "ch_SR" in c) and (args.era in c or args.era == "allYears")]
        if not candidates:
            # Fall back to any channel containing SR
            candidates = [c for c in available_channels if "SR" in c or "sr" in c]
        if not candidates:
            raise RuntimeError(f"Could not automatically identify SR channel among: {available_channels}")
        sr_channel = candidates[0]

    print(f">> Targeting SR Channel: {sr_channel}")

    dir_s = d_s.Get(sr_channel) if d_s else None
    dir_b = d_b.Get(sr_channel) if d_b else None
    ref_dir = dir_s if dir_s else dir_b

    if not ref_dir:
        raise RuntimeError(f"Channel directory {sr_channel} not found in fit results!")

    # Shapes retrieval
    data_graph = ref_dir.Get("data")
    sb_total   = dir_s.Get("total") if dir_s else None
    bkg_s      = dir_s.Get("total_background") if dir_s else None
    bkg_total  = dir_b.Get("total_background") if dir_b else (dir_b.Get("total") if dir_b else None)
    sig_shape  = dir_s.Get("Zd") if dir_s else None

    # Non-resonant continuum
    nonres_candidates = ["dy", "nonresonant", "nonresonant_bkg", "bkg_nonres"]
    nonres_b = None
    nonres_s = None
    if dir_b:
        for name in nonres_candidates:
            h = dir_b.Get(name)
            if h:
                nonres_b = h
                break
    if dir_s:
        for name in nonres_candidates:
            h = dir_s.Get(name)
            if h:
                nonres_s = h
                break

    # Resonant components (leakage into SR)
    bkg_res_shapes = {}
    sb_res_shapes = {}
    for rname in RESONANCE_NAMES:
        if dir_b:
            hr_b = dir_b.Get(rname)
            if hr_b and hr_b.Integral() > 1e-6:
                bkg_res_shapes[rname] = hr_b
        if dir_s:
            hr_s = dir_s.Get(rname)
            if hr_s and hr_s.Integral() > 1e-6:
                sb_res_shapes[rname] = hr_s

    h_ref = sb_total or bkg_total or nonres_b
    if not h_ref:
        raise RuntimeError(f"No reference histograms found in {sr_channel}")

    axis = h_ref.GetXaxis()
    orig_xmin = axis.GetXmin()
    orig_xmax = axis.GetXmax()
    nbins = h_ref.GetNbinsX()
    bin_width = h_ref.GetBinWidth(1)

    m_min = args.xmin if args.xmin is not None else orig_xmin
    m_max = args.xmax if args.xmax is not None else orig_xmax

    print(f">> Plotting mass range: [{m_min:.4f}, {m_max:.4f}] GeV (bin width = {bin_width:.4f} GeV)")

    # Read fit parameter values (r, CMS_scale_e, etc.)
    signal_r, r_hi, r_lo = 0.0, 0.0, 0.0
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

    scale_e_val, scale_e_err = None, None
    fit_s = f_fit.Get("fit_s")
    if fit_s:
        fp = fit_s.floatParsFinal()
        for sname in ["CMS_scale_e", f"CMS_scale_e_{args.era}", "CMS_scale_e_13TeV"]:
            p = fp.find(sname)
            if p:
                scale_e_val = p.getVal()
                scale_e_err = p.getError()
                break

    # Styling of curves
    if bkg_total:
        bkg_total.SetLineColor(R.kAzure + 1)
        bkg_total.SetLineWidth(2)
        bkg_total.SetLineStyle(2)

    if bkg_s:
        bkg_s.SetLineColor(R.kTeal + 2)
        bkg_s.SetLineWidth(2)
        bkg_s.SetLineStyle(3)

    if sb_total:
        sb_total.SetLineColor(R.kRed + 1)
        sb_total.SetLineWidth(2)

    if sig_shape:
        sig_shape.SetLineColor(R.kBlack)
        sig_shape.SetLineWidth(2)

    if nonres_b:
        nonres_b.SetLineColor(R.kAzure + 1)
        nonres_b.SetLineWidth(1)
        nonres_b.SetLineStyle(4)

    if nonres_s:
        nonres_s.SetLineColor(R.kTeal + 2)
        nonres_s.SetLineWidth(1)
        nonres_s.SetLineStyle(4)

    for rname, h in bkg_res_shapes.items():
        col = RESONANCE_COLORS.get(rname, R.kAzure + 1)
        h.SetLineColor(col)
        h.SetLineWidth(1)
        h.SetLineStyle(1)

    for rname, h in sb_res_shapes.items():
        col = RESONANCE_COLORS.get(rname, R.kTeal + 2)
        h.SetLineColor(col)
        h.SetLineWidth(1)
        h.SetLineStyle(1)

    # Compute Chi2 of S+B model wrt observed data
    chi2 = 0.0
    ndof_pts = 0
    if data_graph and sb_total:
        n_pts = data_graph.GetN()
        for i in range(n_pts):
            x = data_graph.GetPointX(i)
            if m_min <= x <= m_max:
                y_data = data_graph.GetPointY(i)
                bin_idx = sb_total.FindBin(x)
                y_fit = sb_total.GetBinContent(bin_idx)
                ey = data_graph.GetErrorYhigh(i) if y_data < y_fit else data_graph.GetErrorYlow(i)
                if ey <= 0:
                    ey = max(data_graph.GetErrorY(i), 1.0)
                chi2 += ((y_data - y_fit) / ey) ** 2
                ndof_pts += 1

    # Approximate ndof
    ndof = max(ndof_pts - 4, 1)
    reduced_chi2 = chi2 / ndof

    # Determine Y-bounds
    if args.ymin is not None and args.ymax is not None:
        y_min, y_max = args.ymin, args.ymax
    else:
        window_max = 0.0
        window_min = float("inf")
        if data_graph:
            for i in range(data_graph.GetN()):
                x = data_graph.GetPointX(i)
                if m_min <= x <= m_max:
                    y = data_graph.GetPointY(i)
                    ey = data_graph.GetErrorYhigh(i)
                    if (y + ey) > window_max:
                        window_max = y + ey
                    if y > 0 and (y - ey) < window_min:
                        window_min = max(y - ey, 0.1)

        for h in [sb_total, bkg_total]:
            if h:
                for b in range(1, h.GetNbinsX() + 1):
                    x = h.GetBinCenter(b)
                    if m_min <= x <= m_max:
                        val = h.GetBinContent(b)
                        if val > window_max:
                            window_max = val
                        if val > 0 and val < window_min:
                            window_min = val

        if window_min == float("inf"):
            window_min = ABS_YMIN_FLOOR

        y_max = args.ymax if args.ymax is not None else window_max * (AUTO_YMAX_FACTOR if not args.logy else 3.5)
        y_min = args.ymin if args.ymin is not None else max(window_min * AUTO_YMIN_FACTOR, ABS_YMIN_FLOOR)

    # ----------------- Canvas Setup -----------------
    c = R.TCanvas("c_debug", "c_debug", 800, 800)
    c.Divide(1, 2)

    # Top Pad (Main distribution)
    c.cd(1)
    p_top = R.gPad
    p_top.SetPad(0, 0.3, 1, 1)
    p_top.SetBottomMargin(0.001)
    p_top.SetLeftMargin(0.12)
    p_top.SetRightMargin(0.05)
    if args.logy:
        p_top.SetLogy()

    h_dummy = R.TH1F("h_dummy", "", nbins, orig_xmin, orig_xmax)
    h_dummy.SetTitle("")
    h_dummy.GetXaxis().SetRangeUser(m_min, m_max)
    h_dummy.GetXaxis().SetLabelSize(0)
    h_dummy.GetXaxis().SetTitleSize(0)
    h_dummy.GetYaxis().SetRangeUser(y_min, y_max)
    h_dummy.GetYaxis().SetTitle(f"Events / {round(bin_width, 4)} GeV")
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.Draw("AXIS")

    # Draw curves
    if bkg_total:
        bkg_total.Draw("SAME HIST")
    if bkg_s:
        bkg_s.Draw("SAME HIST")

    # Non-resonant and resonant components
    show_comp = not args.no_components
    if show_comp:
        if nonres_b:
            nonres_b.Draw("SAME HIST")
        if nonres_s:
            nonres_s.Draw("SAME HIST")

        if args.plot_resonances:
            for h in bkg_res_shapes.values():
                h.Draw("SAME HIST")
            for h in sb_res_shapes.values():
                h.Draw("SAME HIST")

    if sb_total:
        sb_total.Draw("SAME HIST")
    if sig_shape:
        sig_shape.Draw("SAME HIST")

    if data_graph:
        data_graph.SetMarkerStyle(20)
        data_graph.SetMarkerSize(0.7)
        data_graph.SetLineColor(R.kBlack)
        data_graph.SetLineWidth(1)
        data_graph.Draw("P SAME")

    # ----------------- Legend Setup -----------------
    leg_xmin = args.legend_xmin if args.legend_xmin is not None else 0.50
    leg_ymin = args.legend_ymin if args.legend_ymin is not None else 0.12
    leg_width = args.legend_width if args.legend_width is not None else 0.45

    extra_entries = 0
    if show_comp:
        if nonres_b or nonres_s:
            extra_entries += 1
        if args.plot_resonances:
            extra_entries += len(set(list(bkg_res_shapes.keys()) + list(sb_res_shapes.keys())))

    default_height = 0.38 + 0.025 * extra_entries
    leg_height = args.legend_height if args.legend_height is not None else default_height
    default_textsize = 0.024 if extra_entries > 2 else 0.028
    leg_textsize = args.legend_textsize if args.legend_textsize is not None else default_textsize

    legend = R.TLegend(leg_xmin, leg_ymin, min(leg_xmin + leg_width, 0.95), min(leg_ymin + leg_height, 0.88))
    legend.SetFillStyle(0)
    legend.SetBorderSize(0)
    legend.SetTextFont(42)
    legend.SetTextSize(leg_textsize)

    if data_graph:
        legend.AddEntry(data_graph, "Data", "pe")

    if sb_total:
        sb_norm = sb_total.Integral()
        legend.AddEntry(sb_total, f"#splitline{{Total S+B Fit = {sb_norm:.0f}}}{{#chi^{{2}}/ndof = {chi2:.2f}/{ndof} = {reduced_chi2:.2f}}}", "l")

    if bkg_s:
        legend.AddEntry(bkg_s, f"B component (S+B fit) = {bkg_s.Integral():.0f}", "l")

    if bkg_total:
        legend.AddEntry(bkg_total, f"Total B Fit (B-only) = {bkg_total.Integral():.0f}", "l")

    if show_comp:
        if nonres_b:
            legend.AddEntry(nonres_b, "Non-res. continuum", "l")

        if args.plot_resonances:
            all_res_names = sorted(list(set(list(bkg_res_shapes.keys()) + list(sb_res_shapes.keys()))))
            for rname in all_res_names:
                h = sb_res_shapes.get(rname, bkg_res_shapes.get(rname))
                title = RESONANCE_TITLES.get(rname, rname)
                legend.AddEntry(h, f"{title} leakage", "l")

    if sig_shape:
        sig_norm = sig_shape.Integral()
        if has_r:
            sig_line1 = f"Signal = {sig_norm:.0f} (r = {signal_r:.2g}^{{+{r_hi:.2g}}}_{{-{r_lo:.2g}}})"
        else:
            sig_line1 = f"Signal = {sig_norm:.0f}"

        sub_lines = []
        if scale_e_val is not None:
            sub_lines.append(f"#delta_{{scale}} = {scale_e_val:+.2f} #pm {scale_e_err:.2f}")

        if sub_lines:
            sig_line2 = ", ".join(sub_lines)
            sig_label = f"#splitline{{{sig_line1}}}{{{sig_line2}}}"
        else:
            sig_label = sig_line1

        legend.AddEntry(sig_shape, sig_label, "l")

    legend.Draw()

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

    lumi_val = LUMI_MAP.get(args.era, 58.57)
    latex_lumi = R.TLatex()
    latex_lumi.SetNDC()
    latex_lumi.SetTextFont(42)
    latex_lumi.SetTextSize(0.045)
    latex_lumi.SetTextAlign(31)
    latex_lumi.DrawLatex(0.95, 0.92, f"{lumi_val:.2f}" + " fb^{#font[122]{\55}1} (13.6 TeV)")

    # ----------------- Bottom Pad (Pulls) -----------------
    c.cd(2)
    p_bot = R.gPad
    p_bot.SetPad(0, 0, 1, 0.3)
    p_bot.SetBottomMargin(0.25)
    p_bot.SetTopMargin(0.02)
    p_bot.SetLeftMargin(0.12)
    p_bot.SetRightMargin(0.05)

    pulls_sb = R.TGraphAsymmErrors()
    pulls_b  = R.TGraphAsymmErrors()

    dx = bin_width * 0.12

    if data_graph:
        for i in range(data_graph.GetN()):
            x = data_graph.GetPointX(i)
            if not (m_min <= x <= m_max):
                continue
            y_data = data_graph.GetPointY(i)

            val_sb = 0.0
            val_b  = 0.0

            if sb_total:
                b_idx = sb_total.FindBin(x)
                y_fit = sb_total.GetBinContent(b_idx)
                ey = data_graph.GetErrorYhigh(i) if y_data < y_fit else data_graph.GetErrorYlow(i)
                if ey <= 0:
                    ey = max(data_graph.GetErrorY(i), 1.0)
                val_sb = (y_data - y_fit) / ey

            if bkg_total:
                b_idx = bkg_total.FindBin(x)
                y_fit = bkg_total.GetBinContent(b_idx)
                ey = data_graph.GetErrorYhigh(i) if y_data < y_fit else data_graph.GetErrorYlow(i)
                if ey <= 0:
                    ey = max(data_graph.GetErrorY(i), 1.0)
                val_b = (y_data - y_fit) / ey

            idx = pulls_sb.GetN()
            pulls_sb.SetPoint(idx, x + dx, val_sb)
            pulls_sb.SetPointError(idx, 0, 0, 1, 1)

            pulls_b.SetPoint(idx, x - dx, val_b)
            pulls_b.SetPointError(idx, 0, 0, 1, 1)

    pulls_sb.SetMarkerStyle(20)
    pulls_sb.SetMarkerSize(0.5)
    pulls_sb.SetMarkerColor(R.kRed + 1)
    pulls_sb.SetLineColor(R.kRed + 1)

    pulls_b.SetMarkerStyle(24)
    pulls_b.SetMarkerSize(0.5)
    pulls_b.SetMarkerColor(R.kAzure + 1)
    pulls_b.SetLineColor(R.kAzure + 1)

    pulls_sb.GetXaxis().SetLimits(m_min, m_max)
    pulls_sb.GetXaxis().SetTitle("m(ee) [GeV]")
    pulls_sb.GetXaxis().SetLabelSize(0.07)
    pulls_sb.GetXaxis().SetTitleSize(0.1)
    pulls_sb.GetYaxis().SetTitle("Pulls")
    pulls_sb.GetYaxis().SetLabelSize(0.07)
    pulls_sb.GetYaxis().SetTitleSize(0.1)
    pulls_sb.GetYaxis().SetTitleOffset(0.4)
    pulls_sb.GetYaxis().SetRangeUser(PULL_YMIN, PULL_YMAX)
    pulls_sb.GetYaxis().SetNdivisions(505)

    pulls_sb.Draw("AP E1")
    pulls_b.Draw("P E1 SAME")

    # Reference guide lines
    line0 = R.TLine(m_min, 0, m_max, 0)
    line0.SetLineColor(R.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("SAME")

    for y_band in [-2.0, 2.0]:
        line_band = R.TLine(m_min, y_band, m_max, y_band)
        line_band.SetLineColor(R.kGray + 1)
        line_band.SetLineStyle(3)
        line_band.Draw("SAME")

    # Sub-legend for pulls
    leg_pull = R.TLegend(0.15, 0.76, 0.35, 0.94)
    leg_pull.SetNColumns(2)
    leg_pull.SetBorderSize(0)
    leg_pull.SetFillStyle(0)
    leg_pull.SetTextFont(42)
    leg_pull.SetTextSize(0.065)
    leg_pull.AddEntry(pulls_sb, "S+B", "pe")
    leg_pull.AddEntry(pulls_b, "B-only", "pe")
    leg_pull.Draw()

    # ----------------- Save Outputs -----------------
    tag_label = f"_{args.tag}" if args.tag else ""
    out_dir = Path(args.output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)

    for ext in ["png", "pdf"]:
        out_file = out_dir / f"fit_debug_SR_M{mass_string}{tag_label}_{args.era}.{ext}"
        c.SaveAs(str(out_file))

    print(f">> [OK] Saved SR fit debug plots to: {out_dir}/fit_debug_SR_M{mass_string}{tag_label}_{args.era}.png (.pdf)")
    f_fit.Close()


if __name__ == "__main__":
    main()
