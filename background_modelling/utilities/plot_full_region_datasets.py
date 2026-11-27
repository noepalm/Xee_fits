#!/usr/bin/env python3
"""
Plot full region datasets across 0.3 - 20.0 GeV.

Plots the overall data dataset, MinBias, and each resonant MC dataset (phi, omega,
jpsi, psi2s, upsilon1s, upsilon2s) divided by era.
"""
import os
import sys
import shutil
import argparse
from pathlib import Path
import ROOT

ROOT.gROOT.SetBatch(True)
ROOT.gStyle.SetOptStat(0)

# Luminosity by era (fb^-1)
LUMI_BY_ERA = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
}

RESONANCES_INFO = {
    "phi": {
        "title": "#phi",
        "color": ROOT.TColor.GetColor("#5790fc"),
        "zoom": (0.8, 1.3),
    },
    "omega": {
        "title": "#omega",
        "color": ROOT.TColor.GetColor("#f89c20"),
        "zoom": (0.6, 1.0),
    },
    "jpsi": {
        "title": "J/#psi",
        "color": ROOT.TColor.GetColor("#e42536"),
        "zoom": (2.6, 3.6),
    },
    "psi2s": {
        "title": "#psi(2S)",
        "color": ROOT.TColor.GetColor("#964a8b"),
        "zoom": (3.4, 4.0),
    },
    "upsilon1s": {
        "title": "#Upsilon(1S)",
        "color": ROOT.TColor.GetColor("#7a21dd"),
        "zoom": (8.8, 10.2),
    },
    "upsilon2s": {
        "title": "#Upsilon(2S)",
        "color": ROOT.TColor.GetColor("#00994d"),
        "zoom": (9.5, 10.8),
    },
}

INDEX_PHP_SOURCE = "/eos/home-n/npalmeri/www/DiElectron/PS_reweighting/fw_output/era2023/base_0_Baseline/index.php"


def draw_cms_header(era: str, lumi: float, is_sim: bool = False):
    """Draw standard CMS header labels"""
    latex_cms = ROOT.TLatex()
    latex_cms.SetNDC()
    latex_cms.SetTextFont(61)
    latex_cms.SetTextSize(0.05)
    latex_cms.DrawLatex(0.10, 0.93, "CMS")

    latex_prelim = ROOT.TLatex()
    latex_prelim.SetNDC()
    latex_prelim.SetTextFont(52)
    latex_prelim.SetTextSize(0.04)
    subtitle = "Simulation Preliminary" if is_sim else "Preliminary"
    latex_prelim.DrawLatex(0.19, 0.93, subtitle)

    latex_era = ROOT.TLatex()
    latex_era.SetNDC()
    latex_era.SetTextFont(42)
    latex_era.SetTextSize(0.04)
    latex_era.SetTextAlign(31)
    latex_era.DrawLatex(0.95, 0.93, f"{era}   {lumi:.2f} fb^{{-1}} (13.6 TeV)")


def plot_single_dataset(data, mass_var, title: str, era: str, out_prefix: str,
                        xrange=(0.3, 20.0), is_sim: bool = False, color=ROOT.kBlack,
                        marker_style=20, marker_size=0.8, is_zoom: bool = False):
    """Plot a single RooDataHist or RooDataSet across xrange in linear and log scale"""
    lumi = LUMI_BY_ERA.get(era, 0.0)
    canvas_w = 1100 if is_zoom else 1400
    canvas_h = 700

    xmin, xmax = xrange
    nbins_total = mass_var.getBins()
    full_min = mass_var.getMin()
    full_max = mass_var.getMax()
    bw = (full_max - full_min) / float(nbins_total) * 1000.0  # in MeV
    bw_str = f"{bw:.1f} MeV" if abs(bw - round(bw)) > 0.05 else f"{bw:.0f} MeV"

    for logy in [False, True]:
        c = ROOT.TCanvas(f"c_{out_prefix}_{'log' if logy else 'lin'}", "c", canvas_w, canvas_h)
        c.SetTopMargin(0.09)
        c.SetBottomMargin(0.13)
        c.SetLeftMargin(0.10)
        c.SetRightMargin(0.05)
        c.SetGrid()
        if logy:
            c.SetLogy()

        frame = mass_var.frame(xmin, xmax)
        frame.SetTitle("")
        frame.GetXaxis().SetTitle("m(e^{+}e^{-}) [GeV]")
        frame.GetXaxis().SetTitleSize(0.045)
        frame.GetXaxis().SetLabelSize(0.04)
        frame.GetXaxis().SetTitleOffset(1.1)

        frame.GetYaxis().SetTitle(f"Events / {bw_str}")
        frame.GetYaxis().SetTitleSize(0.045)
        frame.GetYaxis().SetLabelSize(0.04)
        frame.GetYaxis().SetTitleOffset(1.0)

        data_draw_args = [
            ROOT.RooFit.Name("data_hist"),
            ROOT.RooFit.MarkerColor(color),
            ROOT.RooFit.LineColor(color),
            ROOT.RooFit.MarkerStyle(marker_style),
            ROOT.RooFit.MarkerSize(marker_size),
        ]
        data.plotOn(frame, *data_draw_args)

        # Set axis limits
        max_val = frame.GetMaximum()
        if logy:
            frame.SetMinimum(max(0.5, frame.GetMinimum()))
            frame.SetMaximum(max_val * 8.0)
        else:
            frame.SetMinimum(0)
            frame.SetMaximum(max_val * 1.25)

        frame.Draw()

        draw_cms_header(era, lumi, is_sim=is_sim)

        # Legend
        leg = ROOT.TLegend(0.65, 0.72, 0.93, 0.88)
        leg.SetBorderSize(0)
        leg.SetFillStyle(0)
        leg.SetTextFont(42)
        leg.SetTextSize(0.038)
        entries_str = f"N = {data.sumEntries():.0f}"
        leg.AddEntry(frame.findObject("data_hist"), f"#splitline{{{title}}}{{{entries_str}}}", "pe" if not is_sim else "lpe")
        leg.Draw()

        log_tag = "_log" if logy else ""
        for ext in ["png", "pdf"]:
            out_file = f"{out_prefix}{log_tag}.{ext}"
            c.SaveAs(out_file)
        c.Close()


def plot_overlay_all(datasets_dict, mass_var, era: str, out_prefix: str):
    """Plot data, minbias, and all resonant MCs overlaid across 0.3 - 20.0 GeV"""
    lumi = LUMI_BY_ERA.get(era, 0.0)
    canvas_w = 1500
    canvas_h = 750

    nbins_total = mass_var.getBins()
    full_min = mass_var.getMin()
    full_max = mass_var.getMax()
    bw = (full_max - full_min) / float(nbins_total) * 1000.0  # in MeV
    bw_str = f"{bw:.1f} MeV" if abs(bw - round(bw)) > 0.05 else f"{bw:.0f} MeV"

    c = ROOT.TCanvas(f"c_overlay_{era}", "c", canvas_w, canvas_h)
    c.SetTopMargin(0.09)
    c.SetBottomMargin(0.13)
    c.SetLeftMargin(0.10)
    c.SetRightMargin(0.05)
    c.SetGrid()
    c.SetLogy()

    frame = mass_var.frame(full_min, full_max)
    frame.SetTitle("")
    frame.GetXaxis().SetTitle("m(e^{+}e^{-}) [GeV]")
    frame.GetXaxis().SetTitleSize(0.045)
    frame.GetXaxis().SetLabelSize(0.04)
    frame.GetXaxis().SetTitleOffset(1.1)

    frame.GetYaxis().SetTitle(f"Events / {bw_str}")
    frame.GetYaxis().SetTitleSize(0.045)
    frame.GetYaxis().SetLabelSize(0.04)
    frame.GetYaxis().SetTitleOffset(1.0)

    # 1. Plot Data
    data_obs = datasets_dict.get("data_obs")
    if data_obs:
        data_obs.plotOn(frame,
                        ROOT.RooFit.Name("data_obs_plot"),
                        ROOT.RooFit.MarkerColor(ROOT.kBlack),
                        ROOT.RooFit.LineColor(ROOT.kBlack),
                        ROOT.RooFit.MarkerStyle(20),
                        ROOT.RooFit.MarkerSize(0.7))

    # 2. Plot MinBias
    data_minbias = datasets_dict.get("data_obs_minbias")
    if data_minbias:
        data_minbias.plotOn(frame,
                            ROOT.RooFit.Name("data_minbias_plot"),
                            ROOT.RooFit.MarkerColor(ROOT.kGray + 2),
                            ROOT.RooFit.LineColor(ROOT.kGray + 2),
                            ROOT.RooFit.MarkerStyle(24),
                            ROOT.RooFit.MarkerSize(0.6))

    # 3. Plot each resonant MC
    plotted_resonances = []
    for res_name, res_info in RESONANCES_INFO.items():
        ds_name = f"data_obs_{res_name}"
        ds = datasets_dict.get(ds_name)
        if ds:
            ds.plotOn(frame,
                      ROOT.RooFit.Name(f"{ds_name}_plot"),
                      ROOT.RooFit.MarkerColor(res_info["color"]),
                      ROOT.RooFit.LineColor(res_info["color"]),
                      ROOT.RooFit.MarkerStyle(20),
                      ROOT.RooFit.MarkerSize(0.6))
            plotted_resonances.append((res_name, ds_name, res_info))

    frame.SetMinimum(0.5)
    frame.SetMaximum(frame.GetMaximum() * 15.0)
    frame.Draw()

    draw_cms_header(era, lumi, is_sim=False)

    # Legend (wide, 2 columns)
    leg = ROOT.TLegend(0.48, 0.62, 0.94, 0.89)
    leg.SetNColumns(2)
    leg.SetBorderSize(0)
    leg.SetFillStyle(0)
    leg.SetTextFont(42)
    leg.SetTextSize(0.032)

    if data_obs:
        leg.AddEntry(frame.findObject("data_obs_plot"), f"Data ({data_obs.sumEntries():.0f})", "pe")
    if data_minbias:
        leg.AddEntry(frame.findObject("data_minbias_plot"), f"MinBias MC ({data_minbias.sumEntries():.0f})", "pe")

    for res_name, ds_name, res_info in plotted_resonances:
        obj = frame.findObject(f"{ds_name}_plot")
        ds = datasets_dict.get(ds_name)
        if obj and ds:
            leg.AddEntry(obj, f"{res_info['title']} MC ({ds.sumEntries():.0f})", "pe")

    leg.Draw()

    for ext in ["png", "pdf"]:
        out_file = f"{out_prefix}_overlay_log.{ext}"
        c.SaveAs(out_file)
    c.Close()


def process_era(era: str, workspace_path: Path, output_dir: Path):
    """Process and plot all datasets for a single era"""
    print(f"\n{'='*70}")
    print(f"PROCESSING ERA: {era}")
    print(f"Workspace: {workspace_path}")
    print(f"Output directory: {output_dir}")
    print(f"{'='*70}")

    if not workspace_path.exists():
        print(f"❌ Workspace file not found: {workspace_path}")
        return False

    output_dir.mkdir(parents=True, exist_ok=True)
    if os.path.exists(INDEX_PHP_SOURCE):
        shutil.copy2(INDEX_PHP_SOURCE, output_dir / "index.php")

    f = ROOT.TFile.Open(str(workspace_path), "READ")
    if not f or f.IsZombie():
        print(f"❌ Failed to open workspace file: {workspace_path}")
        return False

    ws = f.Get("w")
    if not ws:
        print(f"❌ Workspace 'w' not found in {workspace_path}")
        f.Close()
        return False

    mass_var = ws.var("mass")
    if not mass_var:
        print(f"❌ Mass variable 'mass' not found in workspace")
        f.Close()
        return False

    print(f"Mass variable range: [{mass_var.getMin()}, {mass_var.getMax()}] GeV, Bins: {mass_var.getBins()}")

    # Find and load all available datasets
    datasets_dict = {}
    print("\nAvailable datasets in workspace:")
    for data in ws.allData():
        name = data.GetName()
        datasets_dict[name] = data
        print(f"  - {name}: {data.numEntries()} bins, sumEntries = {data.sumEntries():.1f}")

    # 1. Plot Data
    if "data_obs" in datasets_dict:
        print("\nPlotting overall Data dataset...")
        plot_single_dataset(
            datasets_dict["data_obs"], mass_var,
            title="Data (Collision)",
            era=era,
            out_prefix=str(output_dir / f"dataset_data_obs_{era}"),
            xrange=(mass_var.getMin(), mass_var.getMax()),
            is_sim=False,
            color=ROOT.kBlack,
        )

    # 2. Plot MinBias
    if "data_obs_minbias" in datasets_dict:
        print("\nPlotting MinBias dataset...")
        plot_single_dataset(
            datasets_dict["data_obs_minbias"], mass_var,
            title="MinBias MC",
            era=era,
            out_prefix=str(output_dir / f"dataset_data_minbias_{era}"),
            xrange=(mass_var.getMin(), mass_var.getMax()),
            is_sim=True,
            color=ROOT.kAzure + 2,
        )

    # 3. Plot each Resonant MC
    for res_name, res_info in RESONANCES_INFO.items():
        ds_name = f"data_obs_{res_name}"
        if ds_name in datasets_dict:
            print(f"\nPlotting resonant MC: {res_name}...")
            # Full range
            plot_single_dataset(
                datasets_dict[ds_name], mass_var,
                title=f"{res_info['title']} MC (Full Range)",
                era=era,
                out_prefix=str(output_dir / f"dataset_{ds_name}_{era}_full"),
                xrange=(mass_var.getMin(), mass_var.getMax()),
                is_sim=True,
                color=res_info["color"],
                marker_style=20,
            )
            # Zoomed range
            zoom_range = res_info["zoom"]
            plot_single_dataset(
                datasets_dict[ds_name], mass_var,
                title=f"{res_info['title']} MC (Peak)",
                era=era,
                out_prefix=str(output_dir / f"dataset_{ds_name}_{era}_zoom"),
                xrange=zoom_range,
                is_sim=True,
                color=res_info["color"],
                marker_style=20,
                is_zoom=True,
            )

    # 4. Overlaid summary plot
    print("\nPlotting overlaid summary of Data and Resonances...")
    plot_overlay_all(
        datasets_dict, mass_var,
        era=era,
        out_prefix=str(output_dir / f"dataset_all_resonances_{era}")
    )

    f.Close()
    print(f"✅ Successfully finished plotting era {era} to {output_dir}")
    return True


def main():
    parser = argparse.ArgumentParser(description="Plot full region datasets across 0.3-20.0 GeV")
    parser.add_argument("--era", default="all", choices=["2022", "2022EE", "2023", "2023BPix", "all"],
                        help="Data-taking era to plot (default: all)")
    parser.add_argument("--folder_tag", default="261106",
                        help="Subfolder tag where datasets are stored (default: 261106)")
    parser.add_argument("--tag", default="data_allCorrections",
                        help="Tag used when creating workspace (default: data_allCorrections)")
    parser.add_argument("--output_base", default="/eos/home-n/npalmeri/www/DiElectron/background_model/261106",
                        help="Base output directory for plots")
    parser.add_argument("--workspace", default=None,
                        help="Direct path to a workspace file (overrides era loop)")
    args = parser.parse_args()

    eras = ["2022", "2022EE", "2023", "2023BPix"] if args.era == "all" else [args.era]
    out_base = Path(args.output_base)
    out_base.mkdir(parents=True, exist_ok=True)
    if os.path.exists(INDEX_PHP_SOURCE):
        shutil.copy2(INDEX_PHP_SOURCE, out_base / "index.php")

    if args.workspace:
        ws_path = Path(args.workspace)
        era = args.era if args.era != "all" else "2023"
        out_dir = out_base / era
        process_era(era, ws_path, out_dir)
        return

    success_all = True
    base_dir = Path(__file__).resolve().parent.parent
    for era in eras:
        # Pattern matching for workspace file
        # datasets/{folder_tag}/{era}/dataset_data_region_full_binned_{tag}_{era}_full.root
        expected_dir = base_dir / "datasets" / args.folder_tag / era
        ws_candidates = list(expected_dir.glob("dataset_data_region_full_binned*full.root"))

        if not ws_candidates:
            # Fallback check
            ws_candidates = list(expected_dir.glob("*.root"))

        if not ws_candidates:
            print(f"❌ No workspace found in {expected_dir}")
            success_all = False
            continue

        ws_path = ws_candidates[0]
        out_dir = out_base / era
        success = process_era(era, ws_path, out_dir)
        if not success:
            success_all = False

    if success_all:
        print("\n🎉 All era plots created successfully!")
    else:
        print("\n⚠️ Some eras encountered issues.")


if __name__ == "__main__":
    main()
