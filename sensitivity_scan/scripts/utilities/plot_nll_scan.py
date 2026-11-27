#!/usr/bin/env python3
import argparse
import os
import ROOT
from functools import partial
import HiggsAnalysis.CombinedLimit.util.plotting as plot

ROOT.PyConfig.IgnoreCommandLineOptions = True
ROOT.gROOT.SetBatch(ROOT.kTRUE)

# Enlarge canvas and expand left/bottom margins to clear axis titles
plot.ModTDRStyle(width=800, height=600, l=0.23, b=0.12, r=0.05, t=0.08)
ROOT.gStyle.SetNdivisions(510, "XYZ")

NAMECOUNTER = 0

LABELS = {
    "envelope": "Envelope",
    "idx0": "Bernstein (idx 0)",
    "idx1": "Chebyshev (idx 1)",
    "idx2": "PolyExp (idx 2)",
    "dCB": "Double Crystal Ball",
    "gaussian": "Gaussian",
}

# Standard CMS categorical palette
COLORS = {
    "envelope": ROOT.kBlack,
    "idx0": ROOT.TColor.GetColor("#1f77b4"),     # Muted Blue
    "idx1": ROOT.TColor.GetColor("#d62728"),     # Muted Red / Orange-Red
    "idx2": ROOT.TColor.GetColor("#2ca02c"),     # Green
    "dCB": ROOT.TColor.GetColor("#1f77b4"),
    "gaussian": ROOT.TColor.GetColor("#d62728"),
}

LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.6,
}


def read_envelope_tree(filepath: str, poi: str, delta_nll_only: bool = False) -> ROOT.TGraph:
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Input file not found: {filepath}")
    tfile = ROOT.TFile.Open(filepath)
    if not tfile or tfile.IsZombie():
        raise RuntimeError(f"Cannot open ROOT file: {filepath}")

    tree = tfile.Get("limit")
    if not tree:
        raise RuntimeError(f"Could not find 'limit' tree in {filepath}")

    r_vals = []
    y_vals = []

    for idx, entry in enumerate(tree):
        if idx == 0:
            continue  # Skip best-fit snapshot row
        r_vals.append(getattr(entry, poi))
        if delta_nll_only:
            y_vals.append(2.0 * entry.deltaNLL)
        else:
            y_vals.append(2.0 * (entry.deltaNLL + entry.nll + entry.nll0))

    tfile.Close()

    if len(r_vals) == 0:
        raise RuntimeError(f"Zero points extracted from {filepath}")

    graph = ROOT.TGraph(len(r_vals))
    for i, (rx, yv) in enumerate(zip(r_vals, y_vals)):
        graph.SetPoint(i, rx, yv)

    graph.Sort()
    plot.RemoveGraphXDuplicates(graph)
    return graph


def Eval(obj, x, params):
    return obj.Eval(x[0])


def build_scan_from_graph(graph: ROOT.TGraph, key: str, color: int, ycut: float = None):
    if ycut is not None:
        plot.RemoveGraphYAbove(graph, ycut)
    if graph.GetN() <= 1:
        raise RuntimeError("TGraph has zero or one point remaining after processing")

    graph.SetMarkerColor(color)
    graph.SetLineColor(color)

    # Empty open circles for envelope, solid small markers for sub-fits
    if key == "envelope":
        graph.SetMarkerStyle(24)  # Open circle
        graph.SetMarkerSize(1.2)
        graph.SetLineWidth(2)
    else:
        graph.SetMarkerStyle(20)  # Filled circle
        graph.SetMarkerSize(0.7)
        graph.SetLineWidth(2)

    global NAMECOUNTER
    spline = ROOT.TSpline3(f"spline3_{NAMECOUNTER}", graph)
    func_method = partial(Eval, spline)
    func = ROOT.TF1(
        f"splinefn_{NAMECOUNTER}",
        func_method,
        graph.GetX()[0],
        graph.GetX()[graph.GetN() - 1],
        1,
    )
    func._method = func_method
    func.SetLineColor(color)
    func.SetLineWidth(2)
    if key == "envelope":
        func.SetLineWidth(3)
        func.SetLineStyle(1)
    else:
        func.SetLineStyle(2)

    NAMECOUNTER += 1

    return {
        "graph": graph,
        "spline": spline,
        "func": func,
    }


def main():
    parser = argparse.ArgumentParser(description="Plot NLL scan results matching Combine plot1DScan style.")
    parser.add_argument("--signal", action="store_true", help="Plot signal-only NLL scan")
    parser.add_argument("-o", "--output", type=str, default="nll_scan_comparison.png", help="Output filename")
    parser.add_argument("-i", "--input", type=str, default=None, help="Input ROOT file")
    parser.add_argument("--deltaNLL", action="store_true", help="Plot 2*deltaNLL instead of 2*(deltaNLL + nll + nll0)")
    parser.add_argument("--year", "--era", dest="year", type=str, default="", help="Year/era to process")
    parser.add_argument("--title", type=str, default="", help="Unused (kept for CLI compatibility)")
    parser.add_argument("--poi", type=str, default="r", help="POI name to plot on x-axis")
    parser.add_argument("--tag", type=str, default="", help="Tag suffix for filename resolution")
    parser.add_argument("--y-max", type=float, default=None, help="Optional y-axis maximum (auto-computed if omitted)")
    parser.add_argument("--y-cut", type=float, default=None, help="Optional cut on points above y-cut before spline interpolation")
    parser.add_argument("--x-min", type=float, default=None, help="Optional x-axis minimum")
    parser.add_argument("--x-max", type=float, default=None, help="Optional x-axis maximum")
    parser.add_argument("--logo", default="CMS")
    parser.add_argument("--logo-sub", default="Preliminary")
    parser.add_argument("--lumi-label", default=None, help="Luminosity label for top-right (inferred from year/era if omitted)")
    parser.add_argument("--sliding-window", "--sliding_window", action="store_true", help="Use sliding window background models (Chebyshev for idx0, Logpoly for idx1)")
    args = parser.parse_args()

    active_labels = dict(LABELS)
    active_colors = dict(COLORS)
    if args.sliding_window:
        active_labels["idx0"] = "Chebyshev (idx 0)"
        active_labels["idx1"] = "Log-poly (idx 1)"
        active_colors["idx0"] = ROOT.TColor.GetColor("#5790fc")
        active_colors["idx1"] = ROOT.TColor.GetColor("#f89c20")

    # Determine luminosity label
    era_key = args.year
    if not era_key and args.tag:
        for e in ["2022EE", "2023BPix", "2022", "2023"]:
            if e in args.tag.split("_"):
                era_key = e
                break

    if args.lumi_label is not None:
        lumi_label = args.lumi_label
    elif era_key in LUMI_BY_ERA and era_key != "allYears":
        lumi_label = f"{LUMI_BY_ERA[era_key]:.2f} fb^{{-1}} (13.6 TeV)"
    else:
        lumi_label = "58.6 fb^{-1} (13.6 TeV)"

    if args.signal:
        keys = ["envelope", "dCB", "gaussian"]
    else:
        keys = ["envelope", "idx0", "idx1"]

    scans = {}
    for key in keys:
        suffix = "" if key == "envelope" else f"_{key}Only" if args.signal else f"_{key}"
        if args.year and (not args.tag or args.year not in args.tag.split("_")):
            suffix = suffix + f"_{args.year}"
        if args.tag:
            suffix = suffix + f"_{args.tag}"

        if args.input:
            filepath = args.input
        else:
            filepath = f"higgsCombine.nll_scan_{'signal' if args.signal else 'bkg'}Envelope{suffix}.MultiDimFit.mH120.root"

        graph = read_envelope_tree(filepath, args.poi, delta_nll_only=args.deltaNLL)
        scans[key] = build_scan_from_graph(graph, key, active_colors.get(key, ROOT.kBlack), ycut=args.y_cut)

    # Base Canvas setup
    out_base = os.path.splitext(args.output)[0]
    canv = ROOT.TCanvas(out_base, out_base, 800, 600)
    pads = plot.OnePad()

    main_scan = scans["envelope"]
    main_scan["graph"].Draw("AP")

    axishist = plot.GetAxisHist(pads[0])

    # Dynamic Y axis limits with adequate headroom
    all_ymin = min(min(s["graph"].GetY()) for s in scans.values())
    all_ymax = max(max(s["graph"].GetY()) for s in scans.values())
    y_range = all_ymax - all_ymin if (all_ymax > all_ymin) else 1.0

    y_min_target = all_ymin - 0.05 * y_range
    y_max_target = args.y_max if args.y_max is not None else (all_ymax + 0.28 * y_range)

    axishist.SetMinimum(y_min_target)
    axishist.SetMaximum(y_max_target)

    # Suppress default Y-axis title so it can be cleanly drawn centered via TLatex
    ytitle = "- 2 #Delta ln L" if args.deltaNLL else "2 #times (#Delta ln L + ln L_{0})"
    axishist.GetYaxis().SetTitle("")

    poi_title = "#mu" if args.poi == "r" else args.poi
    axishist.GetXaxis().SetTitle(poi_title)
    axishist.GetXaxis().SetTitleOffset(1.1)

    # Global X bounds
    mins = [s["graph"].GetX()[0] for s in scans.values()]
    maxs = [s["graph"].GetX()[s["graph"].GetN() - 1] for s in scans.values()]
    xmin_val = args.x_min if args.x_min is not None else min(mins)
    xmax_val = args.x_max if args.x_max is not None else max(maxs)
    axishist.GetXaxis().SetLimits(xmin_val, xmax_val)

    # Draw individual function components first, then overlay the envelope on top
    for key in keys:
        if key != "envelope":
            scans[key]["graph"].Draw("PSAME")
            scans[key]["func"].Draw("SAME")

    scans["envelope"]["graph"].Draw("PSAME")
    scans["envelope"]["func"].Draw("SAME")

    pads[0].GetFrame().Draw()
    pads[0].RedrawAxis()

    # Draw CMS Logo inside the frame at top-left
    l = pads[0].GetLeftMargin()
    t = pads[0].GetTopMargin()
    r = pads[0].GetRightMargin()
    b = pads[0].GetBottomMargin()

    latex = ROOT.TLatex()
    latex.SetNDC()
    latex.SetTextColor(ROOT.kBlack)

    # Centered Y-axis title
    latex.SetTextAngle(90)
    latex.SetTextAlign(22)
    latex.SetTextFont(42)
    latex.SetTextSize(0.045)
    latex.DrawLatex(0.04, 0.5 * (1 - t - b) + b, ytitle)

    latex.SetTextAngle(0)

    posX = l + 0.04 * (1 - l - r)
    posY = 1 - t - 0.05 * (1 - t - b)

    latex.SetTextFont(62)
    latex.SetTextSize(0.045)
    latex.SetTextAlign(13)
    latex.DrawLatex(posX, posY, args.logo)

    latex.SetTextFont(52)
    latex.SetTextSize(0.038)
    latex.SetTextAlign(13)
    latex.DrawLatex(posX + 0.08, posY, args.logo_sub)

    if lumi_label:
        plot.DrawTitle(pads[0], lumi_label, 3)

    # Legend Configuration
    legend = ROOT.TLegend(0.60, 0.72, 0.93, 0.90, "", "NBNDC")
    legend.SetTextFont(42)
    legend.SetTextSize(0.035)
    for key in keys:
        legend.AddEntry(scans[key]["graph"], active_labels.get(key, key), "LP")
    legend.Draw()

    # Save outputs
    canv.Print(out_base + ".png")
    canv.Print(out_base + ".pdf")


if __name__ == "__main__":
    main()