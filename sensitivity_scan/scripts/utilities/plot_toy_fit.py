#!/usr/bin/env python3
import argparse
import math
import re
from pathlib import Path

import ROOT

CMS_PALETTE = [
    "#5790fc",
    "#f89c20",
    "#e42536",
]


LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
    "allYears": 58.57,
}

ALL_SUBERAS = ["2022", "2022EE", "2023", "2023BPix"]


def open_fitdiag_shapes(path, channel_name=None, category=None, era=None, subera=None):
    tf = ROOT.TFile.Open(str(path), "READ")
    if not tf or tf.IsZombie():
        return None, None, None, None, None

    shapes_dir = tf.Get("shapes_fit_s")
    if not shapes_dir:
        shapes_dir = tf.Get("shapes_prefit")
    if not shapes_dir:
        tf.Close()
        return None, None, None, None, None

    available = [k.GetName() for k in shapes_dir.GetListOfKeys()]

    # 1. Target era / subera resolution
    target_era = subera if subera else era
    cat_id = category_to_cat_id(category) if category else None

    matched_channels = []
    # If explicit channel_name given and present in shapes_dir, use it!
    if channel_name and channel_name in available:
        matched_channels = [channel_name]
    elif target_era and target_era != "allYears":
        era_candidates = [
            f"ch_SR_{target_era}",
            f"ch1_ch_SR_{target_era}",
            f"ch2_ch_SR_{target_era}",
            f"ch3_ch_SR_{target_era}",
            f"ch4_ch_SR_{target_era}",
            f"ch_SR_{cat_id}_{target_era}" if cat_id is not None else "",
            "ch_SR",
            f"Xee_ee_{cat_id}_{target_era}" if cat_id is not None else "",
            f"Xee_ee_{target_era}",
        ]
        for cand in era_candidates:
            if cand and cand in available:
                matched_channels = [cand]
                break

        if not matched_channels:
            for c in available:
                if "CR" not in c and "SR" in c and (c.endswith(f"_{target_era}") or f"_{target_era}_" in c):
                    matched_channels = [c]
                    break

    # 3. If still not matched (e.g. era == 'allYears' with no subera or combined cards):
    if not matched_channels:
        sr_chans = [c for c in available if "CR" not in c and ("SR" in c or "Xee_ee" in c)]
        if sr_chans:
            matched_channels = sr_chans
        else:
            non_cr = [c for c in available if "CR" not in c]
            if non_cr:
                matched_channels = non_cr

    if not matched_channels:
        print(f"DEBUG: Could not find matching SR channel in {path}. Available channels: {available}")
        tf.Close()
        return None, None, None, None, None

    if len(matched_channels) == 1:
        ch = matched_channels[0]
        data = shapes_dir.Get(f"{ch}/data")
        total = shapes_dir.Get(f"{ch}/total")
        total_bkg = shapes_dir.Get(f"{ch}/total_background")
        
        print(f"DEBUG: opened {path} (channel={ch}): data={data}, total={total}, total_bkg={total_bkg}")
        
        if not total or not bool(total):
            tf.Close()
            return None, None, None, None, None
            
        if not data or not bool(data):
            data = None
        if not total_bkg or not bool(total_bkg):
            total_bkg = None
            
        return tf, data, total, total_bkg, get_best_fit_r_label(tf)
    else:
        # Multiple SR channels (e.g. allYears sub-eras combined): sum them up
        tot0 = shapes_dir.Get(f"{matched_channels[0]}/total")
        bkg0 = shapes_dir.Get(f"{matched_channels[0]}/total_background")
        d0 = shapes_dir.Get(f"{matched_channels[0]}/data")
        
        if not tot0 or not bool(tot0):
            tf.Close()
            return None, None, None, None, None
            
        total = tot0.Clone("total_combined_SR")
        total.SetDirectory(0)
        total_bkg = bkg0.Clone("total_bkg_combined_SR") if (bkg0 and bool(bkg0)) else None
        if total_bkg:
            total_bkg.SetDirectory(0)
            
        for ch in matched_channels[1:]:
            t_ch = shapes_dir.Get(f"{ch}/total")
            if t_ch and bool(t_ch):
                total.Add(t_ch)
            if total_bkg:
                b_ch = shapes_dir.Get(f"{ch}/total_background")
                if b_ch and bool(b_ch):
                    total_bkg.Add(b_ch)
                    
        # Combine data graphs if available
        data = None
        if d0 and bool(d0):
            d_list = [shapes_dir.Get(f"{ch}/data") for ch in matched_channels]
            valid_d = [g for g in d_list if g and bool(g)]
            if valid_d:
                n_pts = d0.GetN()
                combined_data = ROOT.TGraphAsymmErrors(n_pts)
                for i in range(n_pts):
                    x = d0.GetX()[i]
                    ex_l = d0.GetErrorXlow(i)
                    ex_h = d0.GetErrorXhigh(i)
                    y_tot = sum(g.GetY()[i] for g in valid_d)
                    ey_l = math.sqrt(sum(g.GetErrorYlow(i)**2 for g in valid_d))
                    ey_h = math.sqrt(sum(g.GetErrorYhigh(i)**2 for g in valid_d))
                    combined_data.SetPoint(i, x, y_tot)
                    combined_data.SetPointError(i, ex_l, ex_h, ey_l, ey_h)
                data = combined_data
            
        print(f"DEBUG: opened {path} (combined {len(matched_channels)} SR channels): data={data}, total={total}, total_bkg={total_bkg}")
        return tf, data, total, total_bkg, get_best_fit_r_label(tf)


def category_to_cat_id(category):
    mapping = {
        "etaHigh": 0,
        "etaLow": 1,
        "dRHigh": 2,
        "dRLow": 3,
        "inclusive": 4,
    }
    return mapping.get(category)


def get_channel_name(category, era):
    cat_id = category_to_cat_id(category)
    if cat_id is None:
        return None
    return f"Xee_ee_{cat_id}_{era}"


def open_toy_dataset(toy_file, toy_index):
    tf = ROOT.TFile.Open(str(toy_file), "READ")
    if not tf or tf.IsZombie():
        return None, None, None

    toys_dir = tf.Get("toys")
    if toys_dir is None:
        tf.Close()
        return None, None, None

    toy_names = sorted(
        [k.GetName() for k in toys_dir.GetListOfKeys() if k.GetName().startswith("toy_")],
        key=toy_sort_key,
    )
    if not toy_names:
        tf.Close()
        return None, None, None

    if f"toy_{toy_index}" in toy_names:
        toy_name = f"toy_{toy_index}"
    else:
        idx = toy_index
        if idx < 0:
            idx = 0
        if idx >= len(toy_names):
            idx = len(toy_names) - 1
        toy_name = toy_names[idx]
    ds = toys_dir.Get(toy_name)
    print("DEBUG: opened toy dataset:", toy_name, ds)
    if ds is None:
        tf.Close()
        return None, None, None

    return tf, ds, toy_name


def toy_sort_key(name):
    match = re.match(r"toy_(\d+)$", name)
    if match:
        return (0, int(match.group(1)))
    return (1, name)

def get_graph_yerr(graph, idx):
    """Return a positive y-error from either TGraphErrors or TGraphAsymmErrors."""
    try:
        err = float(graph.GetErrorY(idx))
        if err > 0:
            return err
    except Exception:
        pass

    err_low = 0.0
    err_high = 0.0
    try:
        err_low = float(graph.GetErrorYlow(idx))
    except Exception:
        pass
    try:
        err_high = float(graph.GetErrorYhigh(idx))
    except Exception:
        pass

    err = 0.5 * (max(0.0, err_low) + max(0.0, err_high))
    return err if err > 0 else 0.0


def _best_fit_r_param(tf):
    for obj_name in ("fit_s", "fit_mdf", "fit_b"):
        fit_result = tf.Get(obj_name)
        if fit_result is None:
            continue

        try:
            params = fit_result.floatParsFinal()
            r_var = params.find("r")
            if r_var is None:
                continue
            return r_var
        except Exception:
            continue

    return None


def _round_to_significant_digits(value, significant_digits=2):
    value = abs(float(value))
    if value <= 0.0 or not math.isfinite(value):
        return 0

    exponent = math.floor(math.log10(value))
    return max(0, significant_digits - 1 - exponent)


def get_best_fit_r_label(tf):
    r_var = _best_fit_r_param(tf)
    if r_var is None:
        return None

    try:
        r_value = float(r_var.getVal())
    except Exception:
        return None

    r_err_hi = None
    r_err_lo = None
    for method_name in ("getErrorHi", "getAsymErrorHi"):
        if hasattr(r_var, method_name):
            try:
                r_err_hi = float(getattr(r_var, method_name)())
                break
            except Exception:
                pass
    for method_name in ("getErrorLo", "getAsymErrorLo"):
        if hasattr(r_var, method_name):
            try:
                r_err_lo = float(getattr(r_var, method_name)())
                break
            except Exception:
                pass

    try:
        sym_err = float(r_var.getError())
    except Exception:
        sym_err = 0.0

    if r_err_hi is None:
        r_err_hi = sym_err
    if r_err_lo is None:
        r_err_lo = -sym_err

    err_for_digits = max(abs(r_err_lo), abs(r_err_hi))
    decimals = _round_to_significant_digits(err_for_digits)

    r_value_str = f"{r_value:.{decimals}f}"
    r_err_hi_str = f"{abs(r_err_hi):.{decimals}f}"
    r_err_lo_str = f"{abs(r_err_lo):.{decimals}f}"
    return f"r = {r_value_str}^{{+{r_err_hi_str}}}_{{-{r_err_lo_str}}}"


def build_pull_graph(data_graph, fit_hist, name, color):
    """Build pull graph: (data - fit) / sigma_data for each data point."""
    pull = ROOT.TGraphErrors()
    pull.SetName(name)

    n = data_graph.GetN() if data_graph is not None else 0
    ip = 0
    for i in range(n):
        x = float(data_graph.GetX()[i])
        y = float(data_graph.GetY()[i])
        err = get_graph_yerr(data_graph, i)
        if err <= 0:
            continue

        fit_y = float(fit_hist.GetBinContent(fit_hist.FindBin(x)))
        pull_y = (y - fit_y) / err
        pull.SetPoint(ip, x, pull_y)
        pull.SetPointError(ip, 0.0, 1.0)
        ip += 1

    pull.SetMarkerColor(color)
    pull.SetLineColor(color)
    pull.SetMarkerStyle(20)
    pull.SetMarkerSize(0.55)
    return pull


def render_toy_plot(args, subera, toy_name, opened_fitdiag, out_dir):
    """Render and save a toy + S+B fit plot for a specific subera or era."""
    plotted_labels = []
    data_graph = None
    for idx in range(len(args.sb_files)):
        fit_label = args.fit_labels[idx]
        _, data_g, total_hist, bkg_hist, r_label = opened_fitdiag[idx]

        if data_graph is None and data_g and bool(data_g):
            data_graph = data_g.Clone(f"toy_data_graph_{subera}")

        color = ROOT.TColor.GetColor(CMS_PALETTE[idx % len(CMS_PALETTE)])
        total_hist = total_hist.Clone(f"total_{fit_label}_{subera}_{idx}")
        total_hist.SetDirectory(0)
        total_hist.SetLineColor(color)
        total_hist.SetLineWidth(3)

        bkg_clone = None
        if bkg_hist is not None:
            bkg_clone = bkg_hist.Clone(f"bkg_{fit_label}_{subera}_{idx}")
            bkg_clone.SetDirectory(0)
            bkg_clone.SetLineColor(color)
            bkg_clone.SetLineStyle(2)
            bkg_clone.SetLineWidth(2)

        plotted_labels.append((fit_label, r_label, total_hist, bkg_clone))

    if not plotted_labels:
        print(f"WARNING: No valid fitDiagnostics curves for {subera}")
        return False

    canvas = ROOT.TCanvas(f"c_toyfit_{subera}", f"c_toyfit_{subera}", 900, 900)
    canvas.Divide(1, 2)
    top_pad = canvas.cd(1)
    top_pad.SetPad(0.0, 0.30, 1.0, 1.0)
    top_pad.SetBottomMargin(0.02)
    top_pad.SetGrid()
    top_pad.SetLogy()

    bottom_pad = canvas.cd(2)
    bottom_pad.SetPad(0.0, 0.0, 1.0, 0.30)
    bottom_pad.SetTopMargin(0.03)
    bottom_pad.SetBottomMargin(0.30)
    bottom_pad.SetGrid()

    axis_hist = plotted_labels[0][2].Clone(f"axis_hist_{subera}")
    axis_hist.SetDirectory(0)
    axis_hist.Reset("ICES")
    axis_hist.SetTitle("")
    axis_hist.GetXaxis().SetTitle("m(ee) [GeV]")
    axis_hist.GetYaxis().SetTitle("Event density")
    axis_hist.GetXaxis().SetLabelSize(0)

    y_max_cands = [h.GetMaximum() for _, _, h, _ in plotted_labels]
    y_min_cands = [h.GetMinimum() for _, _, h, _ in plotted_labels]
    if data_graph and bool(data_graph):
        y_max_cands.append(data_graph.GetMaximum())
        y_min_cands.append(data_graph.GetMinimum())
    y_max = max(y_max_cands) if y_max_cands else 10.0
    y_min = max(y_min_cands) if y_min_cands else 0.1
    axis_hist.SetMinimum(max(y_min * 0.8, 1e-3))
    axis_hist.SetMaximum(y_max * 1.3)

    top_pad.cd()
    axis_hist.Draw("axis")

    if data_graph and bool(data_graph):
        data_graph.SetMarkerStyle(20)
        data_graph.SetMarkerSize(0.8)
        data_graph.Draw("P same")
    for _, _, total_hist, bkg_hist in plotted_labels:
        total_hist.Draw("hist same")
        if bkg_hist is not None:
            bkg_hist.Draw("hist same")

    # Legend coordinates based on region
    x_width = 0.38
    y_width = 0.26
    legend_coordinates = {
        "region0": (0.50, 0.20, 0.50 + x_width, 0.20 + y_width),
        "region1": (0.50, 0.62, 0.50 + x_width, 0.62 + y_width),
        "region2": (0.20, 0.20, 0.20 + x_width, 0.20 + y_width),
    }
    leg_coords = legend_coordinates.get(args.region, (0.50, 0.20, 0.50 + x_width, 0.20 + y_width))
    legend = ROOT.TLegend(*leg_coords)
    legend.SetFillStyle(0)
    legend.SetBorderSize(0)
    if data_graph and bool(data_graph):
        toy_disp = f"Toy #{toy_name.replace('toy_', '')}" if toy_name.startswith("toy_") else f"Toy {toy_name}"
        legend.AddEntry(data_graph, toy_disp, "pe")

    for fit_label, r_label, total_hist, bkg_hist in plotted_labels:
        label_text = fit_label if not r_label else f"{fit_label}, {r_label}"
        legend.AddEntry(total_hist, label_text, "l")
        if bkg_hist is not None:
            legend.AddEntry(bkg_hist, f"{fit_label} (bkg only)", "l")

    legend.Draw()

    title = ROOT.TLatex()
    title.SetNDC()
    title.SetTextFont(42)
    title.SetTextSize(0.03)
    title.DrawLatex(
        0.12,
        0.965,
        f"Toy + S+B fits ({args.category}, {args.region}, {subera}, M{args.mass}, truth {args.truth_label})",
    )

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
    lumi_val = LUMI_BY_ERA.get(subera, 58.57)
    meta.DrawLatex(0.90, 0.92, f"{lumi_val:.2f} fb^{{-1}} (13.6 TeV), {subera}")

    # Pull panel
    bottom_pad.cd()
    pull_axis = axis_hist.Clone(f"pull_axis_{subera}")
    pull_axis.Reset("ICES")
    pull_axis.SetTitle("")
    pull_axis.GetXaxis().SetTitle("m(ee) [GeV]")
    pull_axis.GetYaxis().SetTitle("Pull")
    pull_axis.GetXaxis().SetLabelSize(0.10)
    pull_axis.GetXaxis().SetTitleSize(0.11)
    pull_axis.GetXaxis().SetTitleOffset(1.0)
    pull_axis.GetYaxis().SetLabelSize(0.09)
    pull_axis.GetYaxis().SetTitleSize(0.10)
    pull_axis.GetYaxis().SetTitleOffset(0.45)
    pull_axis.SetMinimum(-5.0)
    pull_axis.SetMaximum(5.0)
    pull_axis.Draw("axis")

    line0 = ROOT.TLine(pull_axis.GetXaxis().GetXmin(), 0.0, pull_axis.GetXaxis().GetXmax(), 0.0)
    line0.SetLineStyle(2)
    line0.SetLineColor(ROOT.kGray + 2)
    line0.Draw("same")

    pull_graphs = []
    for idx, (_, _, total_hist, _) in enumerate(plotted_labels):
        color = ROOT.TColor.GetColor(CMS_PALETTE[idx % len(CMS_PALETTE)])
        pull_graph = build_pull_graph(data_graph, total_hist, f"pull_{subera}_{idx}", color)
        pull_graphs.append(pull_graph)
        pull_graph.Draw("P same")

    extra = f"_{args.tag}" if args.tag else ""
    run_suffix = f"_{args.run_label}" if args.run_label else ""
    out_base = out_dir / (
        f"toy_fit_{args.category}_{args.region}_{subera}_M{args.mass}"
        f"_truth{args.truth_label}_toy{args.toy_index}{run_suffix}{extra}"
    )

    top_pad.SetGrid()
    bottom_pad.SetGrid()
    top_pad.Update()
    bottom_pad.Update()

    canvas.SaveAs(f"{out_base}.png")
    canvas.SaveAs(f"{out_base}.pdf")
    print(f"Saved: {out_base}.png/.pdf")
    return True


def main():
    parser = argparse.ArgumentParser(description="Plot one toy with S+B fits for background functions")
    parser.add_argument("--toy-file", required=True, help="GenerateOnly toys ROOT file")
    parser.add_argument("--sb-files", nargs="+", required=True, help="fitDiagnostics.<label>.root files")
    parser.add_argument("--fit-labels", nargs="+", default=["Chebyshev", "Logpoly"], help="Labels for fit functions")
    parser.add_argument("--toy-index", type=int, default=0, help="Toy index to plot")
    parser.add_argument("--category", required=True)
    parser.add_argument("--era", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--mass", required=True)
    parser.add_argument("--truth-label", required=True)
    parser.add_argument("--run-label", default="")
    parser.add_argument("-o", "--output-folder", required=True)
    parser.add_argument("-t", "--tag", default="")
    parser.add_argument("--subera", default=None, help="Specific subera to plot (default: all suberas if allYears)")
    args = parser.parse_args()

    print("Arguments:")
    for arg_name, arg_value in vars(args).items():
        print(f"  {arg_name}: {arg_value}")

    ROOT.gROOT.SetBatch(True)
    ROOT.gStyle.SetOptStat(0)

    out_dir = Path(args.output_folder)
    out_dir.mkdir(parents=True, exist_ok=True)

    channel_name = get_channel_name(args.category, args.era)
    toy_tf, toy_ds, toy_name = open_toy_dataset(args.toy_file, args.toy_index)
    if toy_ds is None:
        toy_name = f"toy_{args.toy_index}"

    if args.era == "allYears":
        if args.subera:
            suberas_to_plot = [args.subera]
        else:
            suberas_to_plot = ALL_SUBERAS
    else:
        suberas_to_plot = [args.era]

    any_success = False
    for sub in suberas_to_plot:
        opened_fitdiag = []
        for fitdiag_file in args.sb_files:
            tf, data_g, total_h, bkg_h, r_label = open_fitdiag_shapes(
                fitdiag_file, channel_name=None, category=args.category, era=args.era, subera=sub
            )
            if total_h is None:
                print(f"WARNING: Could not open shapes from {fitdiag_file} for subera {sub}")
                continue
            opened_fitdiag.append((tf, data_g, total_h, bkg_h, r_label))

        if len(opened_fitdiag) == len(args.sb_files):
            ok = render_toy_plot(args, sub, toy_name, opened_fitdiag, out_dir)
            if ok:
                any_success = True

        for tf_open, _, _, _, _ in opened_fitdiag:
            try:
                tf_open.Close()
            except Exception:
                pass

    if toy_tf:
        try:
            toy_tf.Close()
        except Exception:
            pass

    return 0 if any_success else 1


if __name__ == "__main__":
    raise SystemExit(main())
