#!/usr/bin/env python3
import argparse
import os
import ROOT
import numpy as np

ROOT.gROOT.SetBatch(True)
ROOT.gStyle.SetOptStat(0)

def draw_cms_header():
    """Draw 'CMS Internal' above the plot frame: CMS bold and 1.3x larger than Internal (italic, normal weight)."""
    t = ROOT.TLatex(0.14, 0.932, "#font[62]{CMS} #font[52]{#scale[0.769]{Internal}}")
    t.SetNDC()
    t.SetTextSize(0.046)
    t.Draw()
    return [t]

def draw_sigma_lines(y_max, x_min=-3.5, x_max=15.0):
    """Draw horizontal reference dashed lines for 1sigma to 6sigma."""
    lines = []
    labels = []
    sig_levels = [(1, "1#sigma"), (4, "2#sigma"), (9, "3#sigma"), (16, "4#sigma"), (25, "5#sigma"), (36, "6#sigma")]
    for val, text in sig_levels:
        if val <= y_max:
            l = ROOT.TLine(x_min, val, x_max, val)
            l.SetLineColor(ROOT.kGray + 1)
            l.SetLineStyle(2)
            l.Draw()
            lines.append(l)
            t = ROOT.TLatex(13.9, val + 0.6, text)
            t.SetTextSize(0.025)
            t.SetTextColor(ROOT.kGray + 2)
            t.Draw()
            labels.append(t)
    return lines, labels


def load_scan(fpath, r_min=-3.5, r_max=15.0):
    """Load limit tree and return (pts, r_best, TGraph, TSpline3)."""
    tf = ROOT.TFile.Open(fpath)
    if not tf or tf.IsZombie():
        raise FileNotFoundError(f"Cannot open {fpath}")
    t = tf.Get("limit")
    pts = sorted([(e.r, 2 * e.deltaNLL) for e in t if r_min <= e.r <= r_max], key=lambda x: x[0])
    r_bf = next((e.r for e in t if e.deltaNLL == 0), min(pts, key=lambda p: p[1])[0])
    g = ROOT.TGraph(len(pts), np.array([p[0] for p in pts], dtype=float), np.array([p[1] for p in pts], dtype=float))
    sp = ROOT.TSpline3(f"sp_{os.path.basename(fpath)}", g)
    return tf, t, pts, r_bf, g, sp

def plot_compare_2023(base_dir, out_dir):
    """Plot 1: 2023 Nominal comparison between Region 0 and Region 1."""
    f0_path = f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root"
    f1_path = f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root"

    tf0, t0, pts0, r_bf0, g0, sp0 = load_scan(f0_path)
    tf1, t1, pts1, r_bf1, g1, sp1 = load_scan(f1_path)

    val0 = sp0.Eval(0.0)
    val1 = sp1.Eval(0.0)
    sig0 = np.sqrt(max(0.0, val0))
    sig1 = np.sqrt(max(0.0, val1))

    y_max = max(45.0, val0 + 5.0, val1 + 5.0)

    c = ROOT.TCanvas("c_2023", "c_2023", 800, 700)
    c.SetLeftMargin(0.14)
    c.SetRightMargin(0.06)
    c.SetTopMargin(0.08)
    c.SetBottomMargin(0.12)
    c.SetGridx()
    c.SetGridy()

    h_dummy = ROOT.TH1F("h_dummy_2023", ";r;-2 #Delta ln L", 100, -3.5, 15.0)
    h_dummy.SetMinimum(0.0)
    h_dummy.SetMaximum(y_max)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.GetXaxis().SetTitleOffset(1.1)
    h_dummy.GetXaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.Draw("AXIS")

    lines, labels = draw_sigma_lines(y_max)

    g0.SetLineColor(ROOT.kBlack)
    g0.SetLineWidth(3)
    g0.SetMarkerStyle(20)
    g0.SetMarkerSize(0.8)
    g0.SetMarkerColor(ROOT.kBlack)
    g0.Draw("PL SAME")

    g1.SetLineColor(ROOT.kRed)
    g1.SetLineWidth(3)
    g1.SetMarkerStyle(20)
    g1.SetMarkerSize(0.8)
    g1.SetMarkerColor(ROOT.kRed)
    g1.Draw("PL SAME")

    l_zero = ROOT.TLine(0, 0, 0, y_max)
    l_zero.SetLineColor(ROOT.kBlue)
    l_zero.SetLineStyle(7)
    l_zero.SetLineWidth(2)
    l_zero.Draw()

    leg = ROOT.TLegend(0.48, 0.68, 0.90, 0.88)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextSize(0.033)
    leg.AddEntry(g0, f"Region 0: #hat{{r}} = {r_bf0:.2f}", "lp")
    leg.AddEntry(g1, f"Region 1: #hat{{r}} = {r_bf1:.2f}", "lp")
    leg.AddEntry(l_zero, "Null hypothesis (r = 0)", "l")
    leg.Draw()

    t_ann0 = ROOT.TLatex(0.3, val0, f"  Region 0 at r=0: 2#DeltaNLL = {val0:.1f} ({sig0:.2f}#sigma)")
    t_ann0.SetTextSize(0.028)
    t_ann0.SetTextColor(ROOT.kBlack)
    t_ann0.Draw()

    t_ann1 = ROOT.TLatex(0.3, val1, f"  Region 1 at r=0: 2#DeltaNLL = {val1:.1f} ({sig1:.2f}#sigma)")
    t_ann1.SetTextSize(0.028)
    t_ann1.SetTextColor(ROOT.kRed)
    t_ann1.Draw()

    cms_objs = draw_cms_header()

    out_path = f"{out_dir}/nll_scan_compare_R0_vs_R1_M2.0_detailed.png"
    c.SaveAs(out_path)
    c.SaveAs(out_path.replace(".png", ".pdf"))
    print("Saved:", out_path)

def plot_stat_vs_total(base_dir, out_dir):
    """Plot 2: Total vs. Stat-only NLL Scans for 2023."""
    files = {
        "R0_nom":  f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root",
        "R0_stat": f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_freezeSysts.MultiDimFit.mH120.root",
        "R1_nom":  f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root",
        "R1_stat": f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_freezeSysts.MultiDimFit.mH120.root",
    }

    scans = {}
    for key, fpath in files.items():
        tf, t, pts, r_bf, g, sp = load_scan(fpath)
        val0 = sp.Eval(0.0)
        sig0 = np.sqrt(max(0.0, val0))
        scans[key] = {"g": g, "r_bf": r_bf, "val0": val0, "sig0": sig0, "tf": tf}

    c = ROOT.TCanvas("c_stat", "c_stat", 850, 750)
    c.SetLeftMargin(0.14)
    c.SetRightMargin(0.06)
    c.SetTopMargin(0.08)
    c.SetBottomMargin(0.12)
    c.SetGridx()
    c.SetGridy()

    h_dummy = ROOT.TH1F("h_dummy_stat", ";r;-2 #Delta ln L", 100, -3.5, 15.0)
    h_dummy.SetMinimum(0.0)
    h_dummy.SetMaximum(45.0)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.GetXaxis().SetTitleOffset(1.1)
    h_dummy.GetXaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.Draw("AXIS")

    lines, labels = draw_sigma_lines(45.0)

    l_zero = ROOT.TLine(0, 0, 0, 45)
    l_zero.SetLineColor(ROOT.kBlue)
    l_zero.SetLineStyle(7)
    l_zero.SetLineWidth(2)
    l_zero.Draw()

    scans["R0_nom"]["g"].SetLineColor(ROOT.kBlack)
    scans["R0_nom"]["g"].SetLineWidth(3)
    scans["R0_nom"]["g"].SetMarkerStyle(20)
    scans["R0_nom"]["g"].SetMarkerSize(0.8)
    scans["R0_nom"]["g"].SetMarkerColor(ROOT.kBlack)
    scans["R0_nom"]["g"].Draw("PL SAME")

    scans["R0_stat"]["g"].SetLineColor(ROOT.kBlack)
    scans["R0_stat"]["g"].SetLineWidth(2)
    scans["R0_stat"]["g"].SetLineStyle(7)
    scans["R0_stat"]["g"].SetMarkerStyle(24)
    scans["R0_stat"]["g"].SetMarkerSize(0.8)
    scans["R0_stat"]["g"].SetMarkerColor(ROOT.kBlack)
    scans["R0_stat"]["g"].Draw("PL SAME")

    scans["R1_nom"]["g"].SetLineColor(ROOT.kRed)
    scans["R1_nom"]["g"].SetLineWidth(3)
    scans["R1_nom"]["g"].SetMarkerStyle(20)
    scans["R1_nom"]["g"].SetMarkerSize(0.8)
    scans["R1_nom"]["g"].SetMarkerColor(ROOT.kRed)
    scans["R1_nom"]["g"].Draw("PL SAME")

    scans["R1_stat"]["g"].SetLineColor(ROOT.kRed)
    scans["R1_stat"]["g"].SetLineWidth(2)
    scans["R1_stat"]["g"].SetLineStyle(7)
    scans["R1_stat"]["g"].SetMarkerStyle(24)
    scans["R1_stat"]["g"].SetMarkerSize(0.8)
    scans["R1_stat"]["g"].SetMarkerColor(ROOT.kRed)
    scans["R1_stat"]["g"].Draw("PL SAME")

    leg = ROOT.TLegend(0.40, 0.62, 0.86, 0.88)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextSize(0.027)
    leg.AddEntry(scans["R0_nom"]["g"],  f"Region 0 Total: #hat{{r}}={scans['R0_nom']['r_bf']:.2f}, Z(0)={scans['R0_nom']['sig0']:.2f}#sigma", "lp")
    leg.AddEntry(scans["R0_stat"]["g"], f"Region 0 Stat-only: #hat{{r}}={scans['R0_stat']['r_bf']:.2f}, Z(0)={scans['R0_stat']['sig0']:.2f}#sigma", "lp")
    leg.AddEntry(scans["R1_nom"]["g"],  f"Region 1 Total: #hat{{r}}={scans['R1_nom']['r_bf']:.2f}, Z(0)={scans['R1_nom']['sig0']:.2f}#sigma", "lp")
    leg.AddEntry(scans["R1_stat"]["g"], f"Region 1 Stat-only: #hat{{r}}={scans['R1_stat']['r_bf']:.2f}, Z(0)={scans['R1_stat']['sig0']:.2f}#sigma", "lp")
    leg.AddEntry(l_zero, "Null hypothesis (r = 0)", "l")
    leg.Draw()

    cms_objs = draw_cms_header()

    out_path = f"{out_dir}/nll_scan_compare_R0_vs_R1_M2.0_2023_stat_vs_total.png"
    c.SaveAs(out_path)
    c.SaveAs(out_path.replace(".png", ".pdf"))
    print("Saved:", out_path)

def plot_envelope_functions(base_dir, out_dir):
    """Plot 3: Background Envelope Impact on NLL for 2023."""
    files_env = {
        "R0_nom":   (f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root", ROOT.kBlack, 1, "Region 0 (Nominal)"),
        "R0_bern":  (f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_bernstein.MultiDimFit.mH120.root", ROOT.kBlue + 1, 2, "Region 0 (Bernstein)"),
        "R0_cheb":  (f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_chebyshev.MultiDimFit.mH120.root", ROOT.kGreen + 2, 7, "Region 0 (Chebyshev)"),
        "R1_nom":   (f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023.MultiDimFit.mH120.root", ROOT.kRed, 1, "Region 1 (Nominal)"),
        "R1_bern":  (f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_bernstein.MultiDimFit.mH120.root", ROOT.kMagenta + 1, 2, "Region 1 (Bernstein)"),
        "R1_cheb":  (f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb_2023_chebyshev.MultiDimFit.mH120.root", ROOT.kOrange + 7, 7, "Region 1 (Chebyshev)"),
    }

    scans = {}
    for key, (fpath, col, style, label) in files_env.items():
        tf, t, pts, r_bf, g, sp = load_scan(fpath)
        val0 = sp.Eval(0.0)
        sig0 = np.sqrt(max(0.0, val0))
        scans[key] = {"g": g, "r_bf": r_bf, "val0": val0, "sig0": sig0, "col": col, "style": style, "label": label, "tf": tf}

    c = ROOT.TCanvas("c_env", "c_env", 850, 750)
    c.SetLeftMargin(0.14)
    c.SetRightMargin(0.06)
    c.SetTopMargin(0.08)
    c.SetBottomMargin(0.12)
    c.SetGridx()
    c.SetGridy()

    h_dummy = ROOT.TH1F("h_dummy_env", ";r;-2 #Delta ln L", 100, -3.5, 15.0)
    h_dummy.SetMinimum(0.0)
    h_dummy.SetMaximum(45.0)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.GetXaxis().SetTitleOffset(1.1)
    h_dummy.GetXaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.Draw("AXIS")

    lines, labels = draw_sigma_lines(45.0)

    l_zero = ROOT.TLine(0, 0, 0, 45)
    l_zero.SetLineColor(ROOT.kBlue)
    l_zero.SetLineStyle(7)
    l_zero.SetLineWidth(2)
    l_zero.Draw()

    for key, d in scans.items():
        g = d["g"]
        g.SetLineColor(d["col"])
        g.SetLineWidth(2 if d["style"] != 1 else 3)
        g.SetLineStyle(d["style"])
        g.SetMarkerStyle(20 if d["style"] == 1 else 24)
        g.SetMarkerSize(0.7)
        g.SetMarkerColor(d["col"])
        g.Draw("PL SAME")

    leg = ROOT.TLegend(0.36, 0.58, 0.86, 0.88)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextSize(0.024)
    for key, d in scans.items():
        leg.AddEntry(d["g"], f"{d['label']}: #hat{{r}}={d['r_bf']:.2f}, Z(0)={d['sig0']:.2f}#sigma", "lp")
    leg.AddEntry(l_zero, "Null hypothesis (r = 0)", "l")
    leg.Draw()


    cms_objs = draw_cms_header()

    out_path = f"{out_dir}/nll_scan_compare_R0_vs_R1_M2.0_2023_envelope_functions.png"
    c.SaveAs(out_path)
    c.SaveAs(out_path.replace(".png", ".pdf"))
    print("Saved:", out_path)

def plot_compare_allYears(base_dir, out_dir_base):
    """Plot 4: allYears Nominal comparison between Region 0 and Region 1."""
    f0_path = f"{base_dir}/cards_region0_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb.MultiDimFit.mH120.root"
    f1_path = f"{base_dir}/cards_region1_data_envelope_allCorrections_binned/ee/2.0/higgsCombine.nll_scan_sb.MultiDimFit.mH120.root"

    tf0, t0, pts0, r_bf0, g0, sp0 = load_scan(f0_path)
    tf1, t1, pts1, r_bf1, g1, sp1 = load_scan(f1_path)

    val0 = sp0.Eval(0.0)
    val1 = sp1.Eval(0.0)
    sig0 = np.sqrt(max(0.0, val0))
    sig1 = np.sqrt(max(0.0, val1))

    y_max = max(45.0, val0 + 5.0, val1 + 5.0)

    c = ROOT.TCanvas("c_allYears", "c_allYears", 800, 700)
    c.SetLeftMargin(0.14)
    c.SetRightMargin(0.06)
    c.SetTopMargin(0.08)
    c.SetBottomMargin(0.12)
    c.SetGridx()
    c.SetGridy()

    h_dummy = ROOT.TH1F("h_dummy_allYears", ";r;-2 #Delta ln L", 100, -3.5, 15.0)
    h_dummy.SetMinimum(0.0)
    h_dummy.SetMaximum(y_max)
    h_dummy.GetYaxis().SetTitleOffset(1.2)
    h_dummy.GetXaxis().SetTitleOffset(1.1)
    h_dummy.GetXaxis().SetTitleSize(0.045)
    h_dummy.GetYaxis().SetTitleSize(0.045)
    h_dummy.Draw("AXIS")

    lines, labels = draw_sigma_lines(y_max)

    g0.SetLineColor(ROOT.kBlack)
    g0.SetLineWidth(3)
    g0.SetMarkerStyle(20)
    g0.SetMarkerSize(0.8)
    g0.SetMarkerColor(ROOT.kBlack)
    g0.Draw("PL SAME")

    g1.SetLineColor(ROOT.kRed)
    g1.SetLineWidth(3)
    g1.SetMarkerStyle(20)
    g1.SetMarkerSize(0.8)
    g1.SetMarkerColor(ROOT.kRed)
    g1.Draw("PL SAME")

    l_zero = ROOT.TLine(0, 0, 0, y_max)
    l_zero.SetLineColor(ROOT.kBlue)
    l_zero.SetLineStyle(7)
    l_zero.SetLineWidth(2)
    l_zero.Draw()

    leg = ROOT.TLegend(0.48, 0.68, 0.90, 0.88)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextSize(0.033)
    leg.AddEntry(g0, f"Region 0: #hat{{r}} = {r_bf0:.2f}", "lp")
    leg.AddEntry(g1, f"Region 1: #hat{{r}} = {r_bf1:.2f}", "lp")
    leg.AddEntry(l_zero, "Null hypothesis (r = 0)", "l")
    leg.Draw()

    t_ann0 = ROOT.TLatex(0.3, val0, f"  Region 0 at r=0: 2#DeltaNLL = {val0:.1f} ({sig0:.2f}#sigma)")
    t_ann0.SetTextSize(0.028)
    t_ann0.SetTextColor(ROOT.kBlack)
    t_ann0.Draw()

    t_ann1 = ROOT.TLatex(0.3, val1, f"  Region 1 at r=0: 2#DeltaNLL = {val1:.1f} ({sig1:.2f}#sigma)")
    t_ann1.SetTextSize(0.028)
    t_ann1.SetTextColor(ROOT.kRed)
    t_ann1.Draw()

    cms_objs = draw_cms_header()

    out_path = f"{out_dir_base}/nll_scan_compare_R0_vs_R1_M2.0_detailed.png"
    c.SaveAs(out_path)
    c.SaveAs(out_path.replace(".png", ".pdf"))
    print("Saved:", out_path)

def main():
    parser = argparse.ArgumentParser(description="Generate detailed NLL scan comparison plots.")
    parser.add_argument("--folder-tag", default="261012", help="Folder tag (default: 261012)")
    parser.add_argument("--mode", choices=["compare", "stat_vs_total", "envelope", "allYears", "all"], default="all",
                        help="Plotting mode to generate (default: all)")
    args = parser.parse_args()

    base_dir = f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/cards/{args.folder_tag}"
    out_dir_base = f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.folder_tag}/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/nll_scans/observed"
    out_dir_2023 = f"{out_dir_base}/by_era/2023"

    os.makedirs(out_dir_base, exist_ok=True)
    os.makedirs(out_dir_2023, exist_ok=True)

    if args.mode in ["compare", "all"]:
        plot_compare_2023(base_dir, out_dir_2023)
    if args.mode in ["stat_vs_total", "all"]:
        plot_stat_vs_total(base_dir, out_dir_2023)
    if args.mode in ["envelope", "all"]:
        plot_envelope_functions(base_dir, out_dir_2023)
    if args.mode in ["allYears", "all"]:
        plot_compare_allYears(base_dir, out_dir_base)

if __name__ == "__main__":
    main()
