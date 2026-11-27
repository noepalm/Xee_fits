#!/usr/bin/env python3
"""
Sliding-Window Fit Plotter for Xee Analysis.
Plots S+B and B-only fits for the dynamic sliding window [a, b] AND any Control Regions (CRs)
included in the fit (e.g. charmonium, upsilon, omega_phi).
- When CRs are present, adds pads to the left or right of the SR according to mass order.
- Each pad displays:
  - Observed data points with Poisson error bars
  - S+B fit total curve (red)
  - B-only fit total curve (blue)
  - Non-resonant continuum background (dy, gray dashed)
  - Resonant background components / tail leakages
  - Signal model (Zd, green)
  - Pull pad below each spectrum: (data - fit) / error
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
}

RESONANCE_COLORS = {
    "jpsi": (R.kViolet + 1, "J/#psi"),
    "psi2s": (R.kTeal + 2, "#psi(2S)"),
    "upsilon1s": (R.kViolet + 1, "#Upsilon(1S)"),
    "upsilon2s": (R.kTeal + 2, "#Upsilon(2S)"),
    "omega": (R.kOrange + 7, "#omega"),
    "phi": (R.kCyan + 2, "#phi"),
}

CR_TITLES = {
    "charmonium": "Control Region: J/#psi, #psi(2S)",
    "omega_phi": "Control Region: #omega, #phi",
    "upsilon": "Control Region: #Upsilon(1S), #Upsilon(2S)",
}


def compute_chi2_and_bins(data_graph, h_model, xmin, xmax):
    """Compute Pearson/Poisson chi2 and bin count of model wrt observed data graph."""
    if not data_graph or not h_model:
        return None, 0
    chi2 = 0.0
    nbins = 0
    n_pts = data_graph.GetN()
    for i in range(n_pts):
        x = data_graph.GetPointX(i)
        if x < xmin or x > xmax:
            continue
        y_data = data_graph.GetPointY(i)
        bin_idx = h_model.FindBin(x)
        y_fit = h_model.GetBinContent(bin_idx)
        if y_data < y_fit:
            ey = data_graph.GetErrorYhigh(i)
        else:
            ey = data_graph.GetErrorYlow(i)
        if ey <= 0:
            ey = max(data_graph.GetErrorY(i), 1.0)
        chi2 += ((y_data - y_fit) / ey) ** 2
        nbins += 1
    return chi2, nbins


def plot_sliding_window(
    fit_file,
    era="2022",
    mass=4.2,
    output_folder="plots",
    tag="",
    logy=True,
    channel_name=None,
):
    """
    Plot fit for sliding window SR and any associated Control Regions (CRs).
    """
    f = R.TFile.Open(str(fit_file), "READ")
    if not f or f.IsZombie():
        raise FileNotFoundError(f"Cannot open fit file: {fit_file}")

    d_s = f.Get("shapes_fit_s")
    d_b = f.Get("shapes_fit_b")
    d_pre = f.Get("shapes_prefit")
    d_stage = d_s or d_b or d_pre
    if not d_stage:
        raise RuntimeError(f"No shapes found in {fit_file}")

    all_keys = [k.GetName() for k in d_stage.GetListOfKeys()]

    # Channels to process
    if channel_name:
        channel_names = [channel_name]
    else:
        # Find all channels for this era (or all channels in the fit)
        channel_names = []
        for k in all_keys:
            if era in k or era == "allYears" or not any(e in k for e in ["2022", "2023"]):
                channel_names.append(k)
        if not channel_names:
            channel_names = all_keys

    # Collect data and models for each channel
    channels_info = []
    for ch in channel_names:
        dir_s = d_s.Get(ch) if d_s else None
        dir_b = d_b.Get(ch) if d_b else None
        ref_dir = dir_s if dir_s else dir_b
        if not ref_dir:
            continue

        h_tot_s = dir_s.Get("total") if dir_s else None
        h_tot_b = dir_b.Get("total") if dir_b else None
        h_dy_s = dir_s.Get("dy") if dir_s else None
        h_dy_b = dir_b.Get("dy") if dir_b else None
        h_sig = dir_s.Get("Zd") if dir_s else None
        data_graph = ref_dir.Get("data")

        h_ref = h_tot_s or h_tot_b or h_dy_s or h_dy_b
        if not h_ref:
            continue

        xmin = float(h_ref.GetXaxis().GetXmin())
        xmax = float(h_ref.GetXaxis().GetXmax())
        nbins = int(h_ref.GetNbinsX())
        bw = (xmax - xmin) / float(nbins)
        mid_x = (xmin + xmax) / 2.0

        is_sr = "SR" in ch
        is_cr = "CR" in ch

        # Identify CR type
        cr_type = "unknown"
        if "charmonium" in ch or "jpsi" in ch:
            cr_type = "charmonium"
        elif "omega" in ch or "phi" in ch:
            cr_type = "omega_phi"
        elif "upsilon" in ch:
            cr_type = "upsilon"

        # Resonance breakdown
        res_hists = {}
        for rname, (color, base_label) in RESONANCE_COLORS.items():
            h_res = ref_dir.Get(rname)
            if h_res and h_res.Integral() > 1e-6:
                label = base_label if is_cr else f"{base_label} tail"
                res_hists[rname] = (h_res, color, label)

        # All fit plots should ALWAYS be log scale unless linear is explicitly requested
        ch_logy = logy

        channels_info.append({
            "name": ch,
            "is_sr": is_sr,
            "is_cr": is_cr,
            "cr_type": cr_type,
            "title": CR_TITLES.get(cr_type, "Control Region") if is_cr else "Signal Region",
            "xmin": xmin,
            "xmax": xmax,
            "mid_x": mid_x,
            "nbins": nbins,
            "bw": bw,
            "logy": ch_logy,
            "h_ref": h_ref,
            "data_graph": data_graph,
            "h_tot_s": h_tot_s,
            "h_tot_b": h_tot_b,
            "h_dy_s": h_dy_s,
            "h_dy_b": h_dy_b,
            "h_sig": h_sig,
            "res_hists": res_hists,
        })

    if not channels_info:
        raise RuntimeError(f"No valid channels found in {fit_file} for era {era}")

    # Sort channels by midpoint: CRs with lower mass go to left of SR, higher mass go to right of SR
    channels_info.sort(key=lambda item: item["mid_x"])

    n_channels = len(channels_info)

    # Read best-fit r from tree_fit_sb / fit_s (asymmetric MINOS errors as in plot_fit_debug.py)
    r_text = None
    has_r = False
    signal_r, r_hi, r_lo = 0.0, 0.0, 0.0

    fit_tree = f.Get("tree_fit_sb")
    fit_s = f.Get("fit_s")
    if fit_tree and fit_tree.GetEntries() > 0:
        fit_tree.GetEntry(0)
        signal_r = fit_tree.r
        r_hi = fit_tree.rHiErr
        r_lo = abs(fit_tree.rLoErr)
        has_r = True
    elif fit_s:
        r_param = fit_s.floatParsFinal().find("r")
        if r_param:
            signal_r = r_param.getVal()
            r_lo = abs(r_param.getAsymErrorLo()) if r_param.getAsymErrorLo() != 0 else r_param.getError()
            r_hi = r_param.getAsymErrorHi() if r_param.getAsymErrorHi() != 0 else r_param.getError()
            has_r = True

    if has_r:
        r_text = f"#hat{{r}} = {signal_r:.2f}^{{+{r_hi:.2f}}}_{{-{r_lo:.2f}}}"

    scale_e_text = None
    if fit_s:
        scale_param = fit_s.floatParsFinal().find("CMS_scale_e")
        if scale_param:
            scale_e_text = f"#delta_{{scale}} = {scale_param.getVal():+.2f} #pm {scale_param.getError():.2f}"

    bkg_model_text = None
    if fit_s:
        fp = fit_s.floatParsFinal()
        has_cheb = any(p.GetName().startswith(f"c1_SR_{era}") for p in fp)
        has_log = any(p.GetName().startswith(f"c_log1_SR_{era}") for p in fp)
        if has_cheb and has_log:
            log_moved = any(abs(p.getVal()) > 1e-4 for p in fp if p.GetName().startswith(f"c_log") and f"_{era}" in p.GetName())
            bkg_model_text = "Bkg envelope: Log-poly" if log_moved else "Bkg envelope: Chebyshev"
        elif has_log:
            bkg_model_text = "Bkg model: Log-poly"
        elif has_cheb:
            bkg_model_text = "Bkg model: Chebyshev"

    # Canvas dimensions: wider for multiple panels
    R.gStyle.SetPadTickX(1)
    R.gStyle.SetPadTickY(1)

    canvas_width = 850 * n_channels
    canvas_height = 800
    c = R.TCanvas(f"c_sw_M{mass:.2f}_{era}", f"Sliding Window M{mass:.2f} {era}", canvas_width, canvas_height)
    keep = []
    c.keep = keep

    lumi_val = LUMI_MAP.get(era, 7.73)

    for k, ch_data in enumerate(channels_info):
        x1 = k / float(n_channels)
        x2 = (k + 1) / float(n_channels)

        # ------------------------------------------------------------------
        # Top Pad (Spectrum)
        # ------------------------------------------------------------------
        c.cd()
        pad_top = R.TPad(f"pad_top_{k}", f"pad_top_{k}", x1, 0.28, x2, 1.0)
        pad_top.SetTopMargin(0.09)
        pad_top.SetBottomMargin(0.002)
        pad_top.SetLeftMargin(0.14)
        pad_top.SetRightMargin(0.04)
        pad_top.SetTickx(1)
        pad_top.SetTicky(1)
        if ch_data["logy"]:
            pad_top.SetLogy(1)
        pad_top.Draw()
        pad_top.cd()
        keep.append(pad_top)

        # Frame
        frame = R.TH1F(f"frame_top_{k}", "", ch_data["nbins"], ch_data["xmin"], ch_data["xmax"])
        frame.SetTitle("")
        frame.GetXaxis().SetTitle("")
        frame.GetXaxis().SetLabelSize(0)
        frame.GetYaxis().SetTitle(f"Events / {ch_data['bw']*1000:.1f} MeV")
        frame.GetYaxis().SetTitleSize(0.052)
        frame.GetYaxis().SetTitleOffset(1.15)
        frame.GetYaxis().SetLabelSize(0.045)

        h_ref = ch_data["h_ref"]
        max_val = h_ref.GetMaximum()
        if ch_data["data_graph"]:
            for i in range(ch_data["data_graph"].GetN()):
                y_pt = ch_data["data_graph"].GetPointY(i) + ch_data["data_graph"].GetErrorYhigh(i)
                if y_pt > max_val:
                    max_val = y_pt

        if ch_data["logy"]:
            ymin = 0.5
            headroom_factor = 400.0 if ch_data["is_sr"] else 50.0
            ymax = max(max_val * headroom_factor, 50.0)
        else:
            ymin = 0.0
            ymax = max_val * 1.4

        frame.SetMinimum(ymin)
        frame.SetMaximum(ymax)
        frame.GetYaxis().SetRangeUser(ymin, ymax)
        frame.Draw()
        keep.append(frame)

        # 1. B-only fit (Blue line)
        h_tot_b = ch_data["h_tot_b"]
        if h_tot_b:
            h_tot_b.SetLineColor(R.kAzure + 1)
            h_tot_b.SetLineWidth(2)
            h_tot_b.SetLineStyle(1)
            h_tot_b.Draw("hist same")

        # 2. S+B fit (Red line)
        h_tot_s = ch_data["h_tot_s"]
        if h_tot_s:
            h_tot_s.SetLineColor(R.kRed + 1)
            h_tot_s.SetLineWidth(2)
            h_tot_s.SetLineStyle(1)
            h_tot_s.Draw("hist same")

        # # 3. Non-resonant continuum (dy)
        # h_dy = ch_data["h_dy_s"] or ch_data["h_dy_b"]
        # if h_dy:
        #     h_dy.SetLineColor(R.kGray + 2)
        #     h_dy.SetLineWidth(2)
        #     h_dy.SetLineStyle(2)
        #     h_dy.Draw("hist same")

        # 3. Non-resonant continuum (dy)
        for idx, h_dy in enumerate([ch_data["h_dy_s"], ch_data["h_dy_b"]]):
            h_dy.SetLineColor(R.kGray + 2*idx)
            h_dy.SetLineWidth(2 + idx)
            h_dy.SetLineStyle(2)
            h_dy.Draw("hist same")

        # 4. Resonances
        for rname, (h_r, color, label) in ch_data["res_hists"].items():
            h_r.SetLineColor(color)
            h_r.SetLineWidth(2)
            h_r.SetLineStyle(7)
            h_r.Draw("hist same")

        # 5. Signal Zd
        h_sig = ch_data["h_sig"]
        if h_sig and h_sig.Integral() > 1e-6:
            h_sig.SetLineColor(R.kGreen + 2)
            h_sig.SetLineWidth(2)
            h_sig.SetLineStyle(4)
            h_sig.Draw("hist same")

        # 6. Data points
        data_graph = ch_data["data_graph"]
        if data_graph:
            data_graph.SetMarkerStyle(20)
            data_graph.SetMarkerSize(0.7)
            data_graph.SetLineColor(R.kBlack)
            data_graph.SetMarkerColor(R.kBlack)
            data_graph.Draw("PZ same")

        # Chi2 calculations for S+B and B-only models
        chi2_s, nbins_s = compute_chi2_and_bins(data_graph, h_tot_s, ch_data["xmin"], ch_data["xmax"])
        chi2_b, nbins_b = compute_chi2_and_bins(data_graph, h_tot_b, ch_data["xmin"], ch_data["xmax"])

        # Legend
        leg = R.TLegend(0.48, 0.46, 0.95, 0.88)
        leg.SetBorderSize(0)
        leg.SetFillStyle(0)
        leg.SetTextSize(0.030)
        if data_graph:
            leg.AddEntry(data_graph, "Observed Data", "lep")
        if h_tot_s:
            s_label = f"S+B Fit (#chi^{{2}}/N={chi2_s:.1f}/{nbins_s})" if chi2_s is not None else "S+B Fit"
            leg.AddEntry(h_tot_s, s_label, "l")
        if h_tot_b:
            b_label = f"B-only Fit (#chi^{{2}}/N={chi2_b:.1f}/{nbins_b})" if chi2_b is not None else "B-only Fit"
            leg.AddEntry(h_tot_b, b_label, "l")

        # if h_dy:
        #     leg.AddEntry(h_dy, "Continuum", "l")
        for idx, h_dy in enumerate([ch_data["h_dy_s"], ch_data["h_dy_b"]]):
            if idx == 0:
                leg.AddEntry(h_dy, "Continuum (S+B)", "l")
            else:
                leg.AddEntry(h_dy, "Continuum (B-only)", "l")

        for rname, (h_r, color, label) in ch_data["res_hists"].items():
            leg.AddEntry(h_r, label, "l")
        if h_sig and h_sig.Integral() > 1e-6:
            if ch_data["is_sr"]:
                sig_leg_label = f"Signal M={mass:.2f} GeV"
                # if has_r:
                #     sig_leg_label += f" (r = {signal_r:.2f}^{{+{r_hi:.2f}}}_{{-{r_lo:.2f}}})"
                leg.AddEntry(h_sig, sig_leg_label, "l")
            else:
                leg.AddEntry(h_sig, f"Signal tail (M={mass:.2f} GeV)", "l")
        leg.Draw("same")
        keep.append(leg)

        # Header and pad text
        latex = R.TLatex()
        latex.SetNDC()
        latex.SetTextFont(62)
        latex.SetTextSize(0.046)
        latex.DrawLatex(0.14, 0.93, "CMS #bf{#it{Preliminary}}")

        latex.SetTextFont(42)
        latex.SetTextSize(0.040)
        latex.SetTextAlign(31)
        latex.DrawLatex(0.96, 0.93, f"{lumi_val:.2f} fb^{{-1}} (13.6 TeV)")

        latex.SetTextAlign(11)
        latex.SetTextSize(0.033)
        y_text = 0.85
        if ch_data["is_sr"]:
            latex.DrawLatex(0.18, y_text, "Signal Region")
            y_text -= 0.046
            latex.DrawLatex(0.18, y_text, f"Hypothesis: M = {mass:.2f} GeV")
            y_text -= 0.046
            latex.DrawLatex(0.18, y_text, f"Window: [{ch_data['xmin']:.3f} - {ch_data['xmax']:.3f}] GeV")
            y_text -= 0.046
            if r_text:
                latex.DrawLatex(0.18, y_text, r_text)
                y_text -= 0.046
            if scale_e_text:
                latex.DrawLatex(0.18, y_text, scale_e_text)
                y_text -= 0.046
            if bkg_model_text:
                latex.DrawLatex(0.18, y_text, bkg_model_text)
                y_text -= 0.046
        else:
            latex.DrawLatex(0.18, y_text, ch_data["title"])
            y_text -= 0.046
            latex.DrawLatex(0.18, y_text, f"Range: [{ch_data['xmin']:.3f} - {ch_data['xmax']:.3f}] GeV")
            y_text -= 0.046

        # Print reduced chi2 in text block if there is room above data
        if chi2_s is not None and nbins_s > 0:
            red_s = chi2_s / nbins_s
            red_b = (chi2_b / nbins_b) if (chi2_b is not None and nbins_b > 0) else None
            txt_chi2 = f"#chi^{{2}}/N_{{bins}}: S+B={red_s:.2f}"
            if red_b is not None:
                txt_chi2 += f", B={red_b:.2f}"
            latex.DrawLatex(0.18, y_text, txt_chi2)

        keep.append(latex)

        # ------------------------------------------------------------------
        # Bottom Pad (Pulls / Residuals)
        # ------------------------------------------------------------------
        c.cd()
        pad_bot = R.TPad(f"pad_bot_{k}", f"pad_bot_{k}", x1, 0.0, x2, 0.28)
        pad_bot.SetTopMargin(0.005)
        pad_bot.SetBottomMargin(0.35)
        pad_bot.SetLeftMargin(0.14)
        pad_bot.SetRightMargin(0.04)
        pad_bot.SetTickx(1)
        pad_bot.SetTicky(1)
        pad_bot.Draw()
        pad_bot.cd()
        keep.append(pad_bot)

        frame_pull = R.TH1F(f"frame_pull_{k}", "", ch_data["nbins"], ch_data["xmin"], ch_data["xmax"])
        frame_pull.SetTitle("")
        frame_pull.GetXaxis().SetTitle("m_{ee} [GeV]")
        frame_pull.GetXaxis().SetTitleSize(0.12)
        frame_pull.GetXaxis().SetLabelSize(0.10)
        frame_pull.GetXaxis().SetTitleOffset(1.1)

        frame_pull.GetYaxis().SetTitle("Pull")
        frame_pull.GetYaxis().SetTitleSize(0.11)
        frame_pull.GetYaxis().SetLabelSize(0.09)
        frame_pull.GetYaxis().SetTitleOffset(0.50)
        frame_pull.GetYaxis().SetRangeUser(-4.5, 4.5)
        frame_pull.GetYaxis().SetNdivisions(505)
        frame_pull.Draw()
        keep.append(frame_pull)

        # Pull points: (data - best_fit) / error
        h_best = h_tot_s or h_tot_b
        if data_graph and h_best:
            n_pts = data_graph.GetN()
            g_pull = R.TGraphAsymmErrors(n_pts)
            valid_pts = 0
            for i in range(n_pts):
                x_val = data_graph.GetPointX(i)
                y_val = data_graph.GetPointY(i)
                ey_val = data_graph.GetErrorY(i)
                if x_val < ch_data["xmin"] or x_val > ch_data["xmax"]:
                    continue
                bin_idx = h_best.FindBin(x_val)
                fit_val = h_best.GetBinContent(bin_idx)
                if y_val < fit_val:
                    err = data_graph.GetErrorYhigh(i)
                else:
                    err = data_graph.GetErrorYlow(i)
                if err <= 0:
                    err = max(ey_val, 1.0)
                pull = (y_val - fit_val) / err
                g_pull.SetPoint(valid_pts, x_val, pull)
                g_pull.SetPointError(valid_pts, 0, 0, 1.0, 1.0)
                valid_pts += 1
            g_pull.Set(valid_pts)
            g_pull.SetMarkerStyle(20)
            g_pull.SetMarkerSize(0.6)
            g_pull.SetLineColor(R.kBlack)
            g_pull.Draw("P same")
            keep.append(g_pull)

        line0 = R.TLine(ch_data["xmin"], 0.0, ch_data["xmax"], 0.0)
        line0.SetLineColor(R.kGray + 2)
        line0.SetLineStyle(2)
        line0.Draw("same")

        line_p2 = R.TLine(ch_data["xmin"], 2.0, ch_data["xmax"], 2.0)
        line_p2.SetLineColor(R.kGray + 1)
        line_p2.SetLineStyle(3)
        line_p2.Draw("same")

        line_m2 = R.TLine(ch_data["xmin"], -2.0, ch_data["xmax"], -2.0)
        line_m2.SetLineColor(R.kGray + 1)
        line_m2.SetLineStyle(3)
        line_m2.Draw("same")
        keep.extend([line0, line_p2, line_m2])

    os.makedirs(output_folder, exist_ok=True)
    mass_tag = f"M{mass:.1f}" if round(mass, 1) == round(mass, 2) else f"M{mass:.2f}"
    tag_suffix = f"_{tag}" if tag else ""
    out_base = os.path.join(output_folder, f"sliding_window_fit_{mass_tag}_{era}{tag_suffix}")
    c.SaveAs(f"{out_base}.png")
    c.SaveAs(f"{out_base}.pdf")
    print(f">> Saved sliding window fit plot ({n_channels} panels: {[ch['name'] for ch in channels_info]}) to: {out_base}.png (.pdf)")
    f.Close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Plot sliding-window S+B and B-only fits with CRs.")
    parser.add_argument("-f", "--fit_file", type=str, required=True, help="FitDiagnostics ROOT file")
    parser.add_argument("-m", "--mass", type=float, required=True, help="Mass value")
    parser.add_argument("-e", "--era", type=str, default="2022", help="Era")
    parser.add_argument("-o", "--output_folder", type=str, default="plots", help="Output directory")
    parser.add_argument("--tag", type=str, default="", help="Tag suffix")
    parser.add_argument("--logy", dest="logy", action="store_true", default=True, help="Logarithmic y-axis (default: True)")
    parser.add_argument("--linear", dest="logy", action="store_false", help="Linear y-axis")
    parser.add_argument("--channel", type=str, default=None, help="Channel name override")
    args = parser.parse_args()

    plot_sliding_window(
        fit_file=args.fit_file,
        era=args.era,
        mass=args.mass,
        output_folder=args.output_folder,
        tag=args.tag,
        logy=args.logy,
        channel_name=args.channel,
    )
