#!/usr/bin/env python3
"""
B-only Post-Fit Overlay Plotter for Sliding-Window Analyses.

Plots data_obs and overlays Chebyshev and Log-polynomial B-only fit models
for a given sliding-window mass point, with pull distributions below.
Supports both single-era and allYears (plotting per subera and combined).
"""

import argparse
import math
import os
import sys
from pathlib import Path

import ROOT

CMS_PALETTE = [
    "#5790fc",  # Blue (Chebyshev)
    "#f89c20",  # Orange (Log-poly)
    "#e42536",  # Red
    "#964a8b",  # Purple
]

LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.57,
}

ALL_SUBERAS = ["2022", "2022EE", "2023", "2023BPix"]

BKG_MODELS = [
    ("chebyshev", "Chebyshev", CMS_PALETTE[0]),
    ("logpoly", "Log-poly", CMS_PALETTE[1]),
]


def open_workspace(path):
    tf = ROOT.TFile.Open(str(path), "READ")
    if not tf or tf.IsZombie():
        return None, None
    ws = tf.Get("w")
    if ws is None:
        tf.Close()
        return None, None
    return tf, ws


def plot_single_pad(
    mass_var,
    dataset_slice,
    models,
    out_base,
    title_text,
    lumi_text,
    region="region0",
    bins=None,
    log_scale=False,
):
    """Render a 2-pad canvas with data + models on top and pulls on the bottom."""
    x_min = mass_var.getMin()
    x_max = mass_var.getMax()
    n_bins = mass_var.getBins() if (bins is None or bins <= 0) else bins

    frame = mass_var.frame(ROOT.RooFit.Range(x_min, x_max), ROOT.RooFit.Bins(n_bins))
    frame.SetTitle("")
    frame.GetXaxis().SetTitle("m(ee) [GeV]")
    frame.GetYaxis().SetTitle("Events")
    frame.GetXaxis().SetLabelSize(0)

    # Plot data with Poisson error bars (matching plot_bonly_overlay.py)
    dataset_slice.plotOn(
        frame,
        ROOT.RooFit.Name("data_obs"),
        ROOT.RooFit.MarkerStyle(20),
        ROOT.RooFit.MarkerSize(0.8),
        ROOT.RooFit.DataError(ROOT.RooAbsData.Poisson),
    )

    plotted_curves = []
    for curve_idx, (bkg_key, bkg_label, color, ws, cat, slice_chan) in enumerate(models):
        model_b = ws.pdf("model_b")
        if model_b is None:
            continue
        ws.loadSnapshot("MultiDimFit")
        curve_name = f"model_{bkg_key}"
        line_style = ROOT.kSolid if curve_idx == 0 else ROOT.kDashed
        opts = [
            ROOT.RooFit.Name(curve_name),
            ROOT.RooFit.LineColor(ROOT.TColor.GetColor(color)),
            ROOT.RooFit.LineStyle(line_style),
            ROOT.RooFit.LineWidth(3),
        ]
        if cat is not None and slice_chan:
            opts.append(ROOT.RooFit.Slice(cat, slice_chan))
            opts.append(ROOT.RooFit.ProjWData(cat, dataset_slice))
        elif cat is not None:
            opts.append(ROOT.RooFit.ProjWData(cat, dataset_slice))

        model_b.plotOn(frame, *opts)
        plotted_curves.append((bkg_label, color, curve_name, line_style))

    if not plotted_curves:
        print(f"WARNING: No curves successfully plotted for {out_base}")
        return False

    canvas = ROOT.TCanvas("c_bonly", "c_bonly", 900, 900)
    canvas.Divide(1, 2)

    # Top Pad
    top_pad = canvas.cd(1)
    top_pad.SetPad(0.0, 0.30, 1.0, 1.0)
    top_pad.SetBottomMargin(0.02)
    top_pad.SetGrid()

    # Determine data & curve min/max to adapt y-axis
    data_hist = frame.getHist("data_obs")
    y_vals = []
    if data_hist:
        for i in range(data_hist.GetN()):
            y = data_hist.GetPointY(i)
            ey = data_hist.GetErrorYlow(i)
            ey_h = data_hist.GetErrorYhigh(i)
            if y > 0:
                y_vals.append(max(0.0, y - ey))
                y_vals.append(y + ey_h)
    for _, _, curve_name, _ in plotted_curves:
        curve = frame.getCurve(curve_name)
        if curve:
            for i in range(curve.GetN()):
                cy = curve.GetPointY(i)
                if cy > 0:
                    y_vals.append(cy)

    if y_vals:
        y_data_min = min(y_vals)
        y_data_max = max(y_vals)
    else:
        y_data_min = 1.0
        y_data_max = 100.0

    if log_scale:
        top_pad.SetLogy(True)
        y_min = max(y_data_min * 0.7, 0.1)
        y_max = y_data_max * 2.2
    else:
        top_pad.SetLogy(False)
        y_span = max(y_data_max - y_data_min, 1.0)
        y_min = max(0.0, y_data_min - 0.25 * y_span)
        y_max = y_data_max + 0.50 * y_span

    frame.SetMinimum(y_min)
    frame.SetMaximum(y_max)

    frame.Draw()

    # Legend coordinates
    x_width = 0.38
    y_width = 0.24
    coords = {
        "region0": (0.50, 0.65, 0.50 + x_width, 0.65 + y_width),
        "region1": (0.50, 0.65, 0.50 + x_width, 0.65 + y_width),
        "region2": (0.50, 0.65, 0.50 + x_width, 0.65 + y_width),
    }
    leg_coord = coords.get(region, (0.50, 0.65, 0.50 + x_width, 0.65 + y_width))
    legend = ROOT.TLegend(*leg_coord)
    legend.SetFillStyle(0)
    legend.SetBorderSize(0)

    data_obj = frame.findObject("data_obs")
    if data_obj:
        legend.AddEntry(data_obj, "Data", "pe")

    for bkg_label, _, curve_name, _ in plotted_curves:
        obj = frame.findObject(curve_name)
        if obj:
            legend.AddEntry(obj, f"B-only {bkg_label}", "l")

    legend.Draw()

    # Title & CMS labels
    title = ROOT.TLatex()
    title.SetNDC()
    title.SetTextFont(42)
    title.SetTextSize(0.032)
    title.DrawLatex(0.12, 0.965, title_text)

    cms = ROOT.TLatex()
    cms.SetNDC()
    cms.SetTextFont(61)
    cms.SetTextSize(0.045)
    cms.DrawLatex(0.12, 0.92, "CMS")

    prelim = ROOT.TLatex()
    prelim.SetNDC()
    prelim.SetTextFont(52)
    prelim.SetTextSize(0.035)
    prelim.DrawLatex(0.21, 0.92, "Preliminary")

    meta = ROOT.TLatex()
    meta.SetNDC()
    meta.SetTextFont(42)
    meta.SetTextSize(0.035)
    meta.SetTextAlign(31)
    meta.DrawLatex(0.90, 0.92, lumi_text)

    # Bottom Pad (Pulls)
    bottom_pad = canvas.cd(2)
    bottom_pad.SetPad(0.0, 0.0, 1.0, 0.30)
    bottom_pad.SetTopMargin(0.03)
    bottom_pad.SetBottomMargin(0.30)
    bottom_pad.SetGrid()

    pull_frame = mass_var.frame(ROOT.RooFit.Range(x_min, x_max), ROOT.RooFit.Bins(n_bins))
    pull_frame.SetTitle("")
    pull_frame.GetXaxis().SetTitle("m(ee) [GeV]")
    pull_frame.GetXaxis().SetLabelSize(0.10)
    pull_frame.GetXaxis().SetTitleSize(0.11)
    pull_frame.GetXaxis().SetTitleOffset(1.0)
    pull_frame.GetYaxis().SetTitle("Pull")
    pull_frame.GetYaxis().SetLabelSize(0.09)
    pull_frame.GetYaxis().SetTitleSize(0.10)
    pull_frame.GetYaxis().SetTitleOffset(0.45)
    pull_frame.GetYaxis().SetNdivisions(505)
    pull_frame.SetMinimum(-5.0)
    pull_frame.SetMaximum(5.0)

    for idx, (bkg_label, color, curve_name, _) in enumerate(plotted_curves):
        pull_hist = frame.pullHist("data_obs", curve_name)
        if not pull_hist:
            continue
        pull_hist.SetName(f"pull_{curve_name}_{idx}")
        root_color = ROOT.TColor.GetColor(color)
        pull_hist.SetMarkerColor(root_color)
        pull_hist.SetLineColor(root_color)
        pull_hist.SetMarkerStyle(20 if idx == 0 else 24)
        pull_hist.SetMarkerSize(0.7)
        pull_hist.SetTitle("")
        pull_hist.GetXaxis().SetTitle("m(ee) [GeV]")
        pull_hist.GetYaxis().SetTitle("Pull")

        draw_opt = "P"
        pull_frame.addPlotable(pull_hist, draw_opt)

    pull_frame.Draw()
    zero_line = ROOT.TLine(x_min, 0.0, x_max, 0.0)
    zero_line.SetLineColor(ROOT.kGray + 1)
    zero_line.SetLineStyle(2)
    zero_line.Draw("same")

    canvas.SaveAs(f"{out_base}.png")
    canvas.SaveAs(f"{out_base}.pdf")
    print(f"Saved B-only overlay: {out_base}.png/.pdf")
    return True


def plot_bonly_overlay_sliding_window(
    mass_dir: str,
    output_folder: str,
    mass: float,
    era: str = "allYears",
    category: str = "inclusive",
    region: str = "region0",
    tag: str = "",
    subera: str = None,
    bins: int = None,
    log_scale: bool = False,
):
    """Main plotting routine for B-only fits in a sliding-window mass folder."""
    in_dir = Path(mass_dir)
    out_dir = Path(output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)

    tag_suffix = f"_{tag}" if tag else ""
    mass_str = f"{mass:g}"

    opened_files = []
    models_data = []

    for bkg_key, bkg_label, color in BKG_MODELS:
        # Search for workspace in mass_dir or fallback
        ws_candidates = [
            in_dir / f"higgsCombine_{category}{tag_suffix}_{bkg_key}_{era}_Bonly.MultiDimFit.mH120.root",
            in_dir / f"higgsCombine_{category}_{bkg_key}_{era}_Bonly.MultiDimFit.mH120.root",
        ]
        ws_path = None
        for cand in ws_candidates:
            if cand.exists():
                ws_path = cand
                break

        if not ws_path:
            print(f"WARNING: B-only workspace not found for {bkg_label}: tried {ws_candidates}")
            continue

        tf, ws = open_workspace(ws_path)
        if not ws:
            continue
        opened_files.append(tf)
        models_data.append((bkg_key, bkg_label, color, ws))

    if not models_data:
        print(f"ERROR: No valid B-only workspaces found in {in_dir}")
        return False

    base_ws = models_data[0][3]
    dataset = base_ws.data("data_obs")
    cat = base_ws.cat("CMS_channel")

    if not dataset:
        print(f"ERROR: data_obs missing from workspace in {in_dir}")
        for tf in opened_files:
            tf.Close()
        return False

    # Determine suberas to plot
    if era == "allYears":
        if subera:
            suberas_to_plot = [subera]
        else:
            suberas_to_plot = ALL_SUBERAS
    else:
        suberas_to_plot = [era]

    # Map available channel names
    all_channels = []
    if cat is not None:
        it = cat.typeIterator()
        while True:
            t = it.Next()
            if not t:
                break
            all_channels.append(t.GetName())

    success_count = 0
    for sub in suberas_to_plot:
        # Find SR channel matching this subera
        matched_chan = None
        for c in all_channels:
            if "CR" not in c and "SR" in c and c.endswith(f"_{sub}"):
                matched_chan = c
                break
        if not matched_chan:
            for c in all_channels:
                if "CR" not in c and sub in c:
                    matched_chan = c
                    break
        if not matched_chan:
            for c in all_channels:
                if "CR" not in c and "SR" in c:
                    matched_chan = c
                    break
        if not matched_chan and all_channels:
            for c in all_channels:
                if "CR" not in c:
                    matched_chan = c
                    break

        # Find mass observable
        mass_var = base_ws.var(f"mass_SR_{sub}")
        if not mass_var:
            mass_var = base_ws.var("mass_SR")
        if not mass_var:
            mass_var = base_ws.var("mass")
        if not mass_var:
            print(f"WARNING: Could not find mass variable for subera {sub} at M{mass_str}")
            continue

        if matched_chan:
            d_slice = dataset.reduce(f"CMS_channel==CMS_channel::{matched_chan}")
        else:
            d_slice = dataset

        models_for_pad = []
        for bkg_key, bkg_label, color, ws in models_data:
            models_for_pad.append((bkg_key, bkg_label, color, ws, cat, matched_chan))

        lumi_val = LUMI_BY_ERA.get(sub, 58.57)
        lumi_text = f"{lumi_val:.2f} fb^{{-1}} (13.6 TeV)"
        title_text = f"B-only fit ({category}, {region}, {sub}, M{mass_str})"
        out_base = str(out_dir / f"bonly_overlay_{category}_{region}_{sub}_M{mass_str}{tag_suffix}")

        ok = plot_single_pad(
            mass_var=mass_var,
            dataset_slice=d_slice,
            models=models_for_pad,
            out_base=out_base,
            title_text=title_text,
            lumi_text=lumi_text,
            region=region,
            bins=bins,
            log_scale=log_scale,
        )
        if ok:
            success_count += 1

    for tf in opened_files:
        tf.Close()

    return success_count > 0


def main():
    parser = argparse.ArgumentParser(description="Overlay B-only post-fit models in sliding-window analyses.")
    parser.add_argument("-i", "--mass-dir", required=True, help="Directory containing sliding window workspaces (ee/{mass})")
    parser.add_argument("-o", "--output-folder", required=True, help="Output folder")
    parser.add_argument("-m", "--mass", type=float, required=True, help="Mass value in GeV")
    parser.add_argument("-c", "--category", default="inclusive", help="Category name")
    parser.add_argument("-e", "--era", default="allYears", help="Era (e.g. 2022, allYears)")
    parser.add_argument("-r", "--region", default="region0", choices=["region0", "region1", "region2"], help="Region name")
    parser.add_argument("-t", "--tag", default="", help="Optional fit tag")
    parser.add_argument("--subera", default=None, help="Optional specific subera to plot")
    parser.add_argument("--bins", type=int, default=None, help="Optional number of bins (defaults to native workspace binning)")
    parser.add_argument("--log", action="store_true", help="Plot top pad with log y-axis scale (default: linear adapted)")
    args = parser.parse_args()

    ROOT.gROOT.SetBatch(True)
    ROOT.gStyle.SetOptStat(0)

    success = plot_bonly_overlay_sliding_window(
        mass_dir=args.mass_dir,
        output_folder=args.output_folder,
        mass=args.mass,
        era=args.era,
        category=args.category,
        region=args.region,
        tag=args.tag,
        subera=args.subera,
        bins=args.bins,
        log_scale=args.log,
    )
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
