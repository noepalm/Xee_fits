#!/usr/bin/env python3
import ROOT
import argparse
import os
from math import sqrt
from pathlib import Path

# Region ranges
REGION_MASS_RANGES = {
    "region0": {"min": 0.3, "max": 2.4},
    "region1": {"min": 2.0, "max": 7.0},
    "region2": {"min": 6.0, "max": 12.0},
}

REGION_RESONANCES = {
    "region0": ["omega", "phi"],
    "region1": ["jpsi", "psi2s"],
    "region2": ["upsilon1s", "upsilon2s"],
}

RESONANCE_TITLES = {
    "omega": "#omega",
    "phi": "#phi",
    "jpsi": "J/#psi",
    "psi2s": "#psi(2S)",
    "upsilon1s": "Y(1S)",
    "upsilon2s": "Y(2S)",
}

LUMI_MAP = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}

PULL_YMIN = -4.5
PULL_YMAX = 4.5

def main():
    parser = argparse.ArgumentParser(description="Fit total background to sidebands and generate diagnostic plot")
    parser.add_argument("-m", "--mass", type=float, default=9.0, help="Signal mass hypothesis (GeV)")
    parser.add_argument("--era", type=str, default="2022", choices=["2022", "2022EE", "2023", "2023BPix", "allYears"])
    parser.add_argument("-r", "--region", type=str, default="region2", choices=["region0", "region1", "region2"])
    parser.add_argument("-c", "--cat_id", type=int, default=4, help="Category ID (default 4 = inclusive)")
    parser.add_argument("--cat", type=str, default="inclusive", choices=["inclusive", "eta", "dR"])
    parser.add_argument("--input_folder_tag", type=str, default="261028", help="Tag for input dataset folder")
    parser.add_argument("--output_folder_tag", type=str, default="261029", help="Tag for output plot folder")
    parser.add_argument("--input_tag", type=str, default="envelope_allCorrections", help="Input dataset tag")
    parser.add_argument("--output_dir", type=str, default=None, help="Custom output directory for plots")
    parser.add_argument("--bkg_type", type=str, default="chebyshev", choices=["chebyshev", "bernstein"], help="Non-resonant bkg model")
    parser.add_argument("--nsigma", type=float, default=5.0, help="Number of sigmas for blinding window (+- nsigma)")
    parser.add_argument("--legend_xmin", type=float, default=None, help="Legend xmin (NDC)")
    parser.add_argument("--legend_ymin", type=float, default=None, help="Legend ymin (NDC)")
    parser.add_argument("--legend_width", type=float, default=None, help="Legend width (NDC)")
    parser.add_argument("--legend_height", type=float, default=None, help="Legend height (NDC)")
    parser.add_argument("--legend_textsize", type=float, default=None, help="Legend text size")
    args = parser.parse_args()

    ROOT.gROOT.SetBatch(True)
    ROOT.gStyle.SetOptStat(0)

    # 1. Locate and open input dataset file
    input_file = (
        f"/eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/background_modelling/datasets/"
        f"{args.input_folder_tag}/{args.era}/dataset_data_{args.region}_binned_data_"
        f"{args.input_tag}_{args.era}_envelope_full.root"
    )
    if not os.path.exists(input_file):
        raise FileNotFoundError(f"Input dataset file not found: {input_file}")

    print(f">> Opening dataset: {input_file}")
    f_in = ROOT.TFile.Open(input_file, "READ")
    if not f_in or f_in.IsZombie():
        raise RuntimeError(f"Could not open file: {input_file}")

    ws = f_in.Get("w")
    if not ws:
        raise RuntimeError("Workspace 'w' not found in file")

    mass_var = ws.var("mass")
    mass_var.setUnit("GeV")
    data_obs = ws.data("data_obs")
    if not data_obs:
        raise RuntimeError("Dataset 'data_obs' not found in workspace")

    lumi = LUMI_MAP.get(args.era, 7.73)
    lumi_var = ws.var(f"luminosity_{args.era}")
    if lumi_var:
        lumi = lumi_var.getVal()

    m_min = REGION_MASS_RANGES[args.region]["min"]
    m_max = REGION_MASS_RANGES[args.region]["max"]

    # 2. Retrieve resolution (sigma)
    mass_tag = f"{args.mass:.2f}".replace('.', 'p') if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}".replace('.', 'p')
    sig_var = ws.obj(f"sigma_test_M{mass_tag}_{args.era}")
    if sig_var:
        sigma = sig_var.getVal() if hasattr(sig_var, "getVal") else sig_var.evaluate()
    else:
        sigma = 0.02 * args.mass
        print(f"Warning: sigma_test_M{mass_tag}_{args.era} not found, falling back to 2%: {sigma:.4f} GeV")

    # 3. Define blinding window & sideband ranges
    window_min = max(m_min, args.mass - args.nsigma * sigma)
    window_max = min(m_max, args.mass + args.nsigma * sigma)
    print(f">> Signal mass: {args.mass:.2f} GeV, resolution sigma: {sigma:.4f} GeV")
    print(f">> Blinding window: [{window_min:.4f}, {window_max:.4f}] GeV (+- {args.nsigma:.1f} sigma)")

    mass_var.setRange("sb_low", m_min, window_min)
    mass_var.setRange("sb_high", window_max, m_max)
    mass_var.setRange("full", m_min, m_max)

    # 4. Construct background model
    if args.bkg_type == "chebyshev":
        bkg_nonres = ws.pdf(f"dy_component_1_{args.era}")
        nonres_label = "Non-res. (Chebyshev)"
    else:
        bkg_nonres = ws.pdf(f"dy_component_0_{args.era}")
        nonres_label = "Non-res. (Bernstein)"

    if not bkg_nonres:
        raise RuntimeError(f"Non-resonant background PDF not found for {args.bkg_type} in era {args.era}")

    ndy_var = ws.var(f"ndy_{args.era}")
    if not ndy_var:
        raise RuntimeError(f"Normalization var ndy_{args.era} not found")

    res_names = REGION_RESONANCES.get(args.region, [])
    pdf_list = ROOT.RooArgList(bkg_nonres)
    norm_list = ROOT.RooArgList(ndy_var)

    res_pdfs = {}
    res_norms = {}
    for res in res_names:
        r_pdf = ws.pdf(f"{res}_{args.era}")
        r_norm = ws.var(f"n{res}_{args.era}")
        if r_pdf and r_norm:
            res_pdfs[res] = r_pdf
            res_norms[res] = r_norm
            pdf_list.add(r_pdf)
            norm_list.add(r_norm)
            print(f">> Added resonance: {res}_{args.era} (initial yield: {r_norm.getVal():.1f})")

    bkg_model = ROOT.RooAddPdf("bkg_model_sidebands", "Total Background Model", pdf_list, norm_list)

    # 5. Fit to sidebands
    print(">> Fitting background model to sidebands [sb_low, sb_high]...")
    fit_result = bkg_model.fitTo(
        data_obs,
        ROOT.RooFit.Range("sb_low,sb_high"),
        ROOT.RooFit.SplitRange(True),
        ROOT.RooFit.Save(),
        ROOT.RooFit.PrintLevel(-1),
        ROOT.RooFit.SumW2Error(True),
    )

    print(f">> Fit status: {fit_result.status()}, covQual: {fit_result.covQual()}, edm: {fit_result.edm():.4e}")
    print(f">> Post-fit ndy: {ndy_var.getVal():.1f} +- {ndy_var.getError():.1f}")
    for res, r_norm in res_norms.items():
        print(f">> Post-fit {res} norm: {r_norm.getVal():.1f} +- {r_norm.getError():.1f}")

    if args.bkg_type == "chebyshev":
        for i in range(15):
            par = ws.var(f"t{i}_{args.era}_envelope")
            if par:
                print(f"   t{i}_{args.era}_envelope = {par.getVal():.4f} +- {par.getError():.4f}")

    # 6. Plotting
    c = ROOT.TCanvas("c", "c", 800, 800)
    c.Divide(1, 2)

    # Top pad (Main spectrum)
    c.cd(1)
    ROOT.gPad.SetPad(0, 0.3, 1, 1)
    ROOT.gPad.SetBottomMargin(0.001)
    ROOT.gPad.SetLeftMargin(0.12)
    ROOT.gPad.SetRightMargin(0.05)
    ROOT.gPad.SetLogy()

    frame = mass_var.frame(m_min, m_max)
    frame.SetTitle("")
    frame.GetXaxis().SetTitle("m(ee) [GeV]")
    frame.GetXaxis().SetLabelSize(0)
    frame.GetXaxis().SetTitleSize(0)

    # Bin width from mass observable
    nbins = mass_var.getBinning().numBins() if hasattr(mass_var.getBinning(), "numBins") else 450
    bin_width = (m_max - m_min) / float(nbins)
    frame.GetYaxis().SetTitle(f"Events / {bin_width:.4f} GeV")
    frame.GetYaxis().SetTitleSize(0.045)
    frame.GetYaxis().SetTitleOffset(1.2)

    data_obs.plotOn(frame, ROOT.RooFit.DataError(ROOT.RooAbsData.Poisson), ROOT.RooFit.MarkerSize(0.6), ROOT.RooFit.Name("data_obs"))

    # Total background curve
    bkg_model.plotOn(
        frame,
        ROOT.RooFit.Range("full"),
        ROOT.RooFit.NormRange("sb_low,sb_high"),
        ROOT.RooFit.LineColor(ROOT.kAzure + 1),
        ROOT.RooFit.LineWidth(2),
        ROOT.RooFit.LineStyle(1),
        ROOT.RooFit.Name("bkg_total"),
    )

    # Non-resonant component (thin dash-dot)
    bkg_model.plotOn(
        frame,
        ROOT.RooFit.Components(bkg_nonres.GetName()),
        ROOT.RooFit.Range("full"),
        ROOT.RooFit.NormRange("sb_low,sb_high"),
        ROOT.RooFit.LineColor(ROOT.kAzure + 1),
        ROOT.RooFit.LineWidth(1),
        ROOT.RooFit.LineStyle(4),
        ROOT.RooFit.Name("nonres"),
    )

    # Resonances (thin solid)
    for res in res_names:
        if res in res_pdfs:
            bkg_model.plotOn(
                frame,
                ROOT.RooFit.Components(res_pdfs[res].GetName()),
                ROOT.RooFit.Range("full"),
                ROOT.RooFit.NormRange("sb_low,sb_high"),
                ROOT.RooFit.LineColor(ROOT.kAzure + 1),
                ROOT.RooFit.LineWidth(1),
                ROOT.RooFit.LineStyle(1),
                ROOT.RooFit.Name(f"res_{res}"),
            )

    # Redraw data on top
    data_obs.plotOn(frame, ROOT.RooFit.DataError(ROOT.RooAbsData.Poisson), ROOT.RooFit.MarkerSize(0.6))

    # Y limits
    frame.GetXaxis().SetRangeUser(m_min, m_max)
    frame.SetMinimum(0.5)
    data_hist_temp = data_obs.createHistogram("data_h_temp", mass_var)
    max_content = data_hist_temp.GetMaximum()
    frame.SetMaximum(max_content * 2.5)

    frame.Draw()

    # Draw shaded exclusion window on top pad
    box_top = ROOT.TBox(window_min, 0.5, window_max, max_content * 2.5)
    box_top.SetFillColorAlpha(ROOT.kYellow - 9, 0.35)
    box_top.SetLineColor(ROOT.kOrange + 7)
    box_top.SetLineStyle(2)
    box_top.SetLineWidth(1)
    box_top.Draw("same")

    # Redraw curves & data over the box
    frame.Draw("same")

    # Legend
    leg_xmin = args.legend_xmin if args.legend_xmin is not None else 0.45
    leg_ymin = args.legend_ymin if args.legend_ymin is not None else 0.55
    leg_width = args.legend_width if args.legend_width is not None else 0.45
    leg_height = args.legend_height if args.legend_height is not None else 0.35
    leg_textsize = args.legend_textsize if args.legend_textsize is not None else 0.026

    legend = ROOT.TLegend(leg_xmin, leg_ymin, leg_xmin + leg_width, leg_ymin + leg_height)
    legend.SetFillStyle(0)
    legend.SetBorderSize(0)
    legend.SetTextFont(42)
    legend.SetTextSize(leg_textsize)

    tot_events = data_obs.sumEntries()
    tot_fit = ndy_var.getVal() + sum(r.getVal() for r in res_norms.values())
    legend.AddEntry(frame.findObject("data_obs"), f"Data ({tot_events:.0f} ev.)", "p")
    legend.AddEntry(frame.findObject("bkg_total"), f"Total Bkg Sideband Fit ({tot_fit:.0f} ev.)", "l")
    legend.AddEntry(frame.findObject("nonres"), f"{nonres_label} = {ndy_var.getVal():.0f}", "l")
    for res in res_names:
        if res in res_norms:
            r_title = RESONANCE_TITLES.get(res, res)
            legend.AddEntry(frame.findObject(f"res_{res}"), f"{r_title} = {res_norms[res].getVal():.0f}", "l")
    legend.AddEntry(box_top, f"Blinded ({args.mass:.2f} #pm {args.nsigma:.0f}#sigma)", "f")
    legend.Draw()

    # Latex headers
    latex_cms = ROOT.TLatex()
    latex_cms.SetNDC()
    latex_cms.SetTextFont(61)
    latex_cms.SetTextSize(0.05)
    latex_cms.DrawLatex(0.12, 0.92, "CMS")

    latex_prelim = ROOT.TLatex()
    latex_prelim.SetNDC()
    latex_prelim.SetTextFont(52)
    latex_prelim.SetTextSize(0.04)
    latex_prelim.DrawLatex(0.20, 0.92, "Preliminary")

    latex_lumi = ROOT.TLatex()
    latex_lumi.SetNDC()
    latex_lumi.SetTextFont(42)
    latex_lumi.SetTextSize(0.045)
    latex_lumi.SetTextAlign(31)
    latex_lumi.DrawLatex(0.95, 0.92, f"{lumi:.2f} fb^{{#font[122]{{-}}1}} (13.6 TeV)")

    # Bottom pad (Pulls)
    c.cd(2)
    ROOT.gPad.SetPad(0, 0, 1, 0.3)
    ROOT.gPad.SetBottomMargin(0.25)
    ROOT.gPad.SetTopMargin(0.02)
    ROOT.gPad.SetLeftMargin(0.12)
    ROOT.gPad.SetRightMargin(0.05)

    pull_hist = frame.pullHist("data_obs", "bkg_total")
    pull_graph = ROOT.TGraphAsymmErrors()

    for i in range(pull_hist.GetN()):
        x = pull_hist.GetPointX(i)
        y = pull_hist.GetPointY(i)
        # Check if inside blinded window
        idx = pull_graph.GetN()
        pull_graph.SetPoint(idx, x, y)
        pull_graph.SetPointError(idx, 0, 0, 1, 1)

    pull_graph.SetMarkerStyle(20)
    pull_graph.SetMarkerSize(0.5)
    pull_graph.SetMarkerColor(ROOT.kAzure + 1)
    pull_graph.SetLineColor(ROOT.kAzure + 1)

    pull_graph.GetXaxis().SetLimits(m_min, m_max)
    pull_graph.GetXaxis().SetTitle("m(ee) [GeV]")
    pull_graph.GetXaxis().SetLabelSize(0.07)
    pull_graph.GetXaxis().SetTitleSize(0.1)
    pull_graph.GetYaxis().SetTitle("Pulls")
    pull_graph.GetYaxis().SetLabelSize(0.07)
    pull_graph.GetYaxis().SetTitleSize(0.1)
    pull_graph.GetYaxis().SetTitleOffset(0.4)
    pull_graph.GetYaxis().SetRangeUser(PULL_YMIN, PULL_YMAX)
    pull_graph.GetYaxis().SetNdivisions(505)

    pull_graph.Draw("AP E1")

    # Shaded exclusion window on bottom pad
    box_bot = ROOT.TBox(window_min, PULL_YMIN, window_max, PULL_YMAX)
    box_bot.SetFillColorAlpha(ROOT.kYellow - 9, 0.35)
    box_bot.SetLineColor(ROOT.kOrange + 7)
    box_bot.SetLineStyle(2)
    box_bot.SetLineWidth(1)
    box_bot.Draw("same")

    pull_graph.Draw("P E1 same")

    # Reference lines
    line0 = ROOT.TLine(m_min, 0, m_max, 0)
    line0.SetLineColor(ROOT.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("same")

    for y_band in [-2.0, 2.0]:
        line_band = ROOT.TLine(m_min, y_band, m_max, y_band)
        line_band.SetLineColor(ROOT.kGray + 1)
        line_band.SetLineStyle(3)
        line_band.Draw("same")

    # Save output
    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        out_dir = Path(
            f"/eos/home-n/npalmeri/www/DiElectron/sensitivity/{args.output_folder_tag}/"
            f"fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/sidebands_fit"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    mass_str = f"{args.mass:.2f}" if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}"
    out_base = out_dir / f"sidebands_fit_M{mass_str}_{args.era}"
    c.SaveAs(f"{out_base}.png")
    c.SaveAs(f"{out_base}.pdf")
    print(f">> Saved sidebands fit plot to: {out_base}.png (.pdf)")
    os._exit(0)

if __name__ == "__main__":
    main()
