import ROOT
import argparse
import os
import sys
import subprocess
from math import sqrt

# argparse
parser = argparse.ArgumentParser()
parser.add_argument('-i', '--input', type=str, default='Xee_ee_4_2023.root', help='File containing input dataset and models; output of text2workspace')
parser.add_argument('-f', '--fit_file', type=str, default='fitDiagnosticsTest.root', help='File containing fit results')
parser.add_argument('-o', '--output_folder', type=str, default='plots', help='Output folder')
parser.add_argument('-m', '--mass', type=float, default=3.0, help='Mass value to plot')
parser.add_argument('-c', '--cat_id', type=int, default=4, help='Category ID to plot')
parser.add_argument('-r', '--region', type=str, default='region1', choices=["region0", "region1", "region2"],)
parser.add_argument('--era', type=str, default='2023', choices=["2022", "2022EE", "2023", "2023BPix", "allYears"], help='Data-taking era')
# parser.add_argument("--no_res", type=bool, default=False, help='Exclude resonant backgrounds from the plot')
parser.add_argument('--binned', type=bool, default=False, help='Use binned dataset for plotting')
parser.add_argument('--tag', type=str, default='', help='Tag to append to output folder name')

args = parser.parse_args()
cat_id = args.cat_id
tag_label = f"_{args.tag}" if args.tag else ""
era = args.era
mass_string = f"{args.mass:.2f}" if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}"

# print all arguments
print("Arguments:")
for arg in vars(args):
    print(f"{arg}: {getattr(args, arg)}")

# now retrieve RooRealVar to plot from other workspace
f1 = ROOT.TFile.Open(args.input, "READ")
w1 = f1.Get("w") if (f1 and not f1.IsZombie()) else None

# Check if this is a sliding window workspace / fit FIRST, regardless of whether 'mass' is in w1
is_sliding = False
if w1 and (w1.var(f"mass_SR_{args.era}") or w1.var("mass_SR") or any(v.GetName().startswith("mass_SR_") for v in w1.allVars())):
    is_sliding = True
elif os.path.exists(args.fit_file):
    f_check = ROOT.TFile.Open(args.fit_file, "READ")
    if f_check and not f_check.IsZombie():
        for sdir in ["shapes_fit_s", "shapes_fit_b", "shapes_prefit"]:
            tdir = f_check.Get(sdir)
            if tdir:
                k_names = [k.GetName() for k in tdir.GetListOfKeys()]
                if any(k.startswith(f"ch_SR_{args.era}") or k.startswith("ch_SR") for k in k_names):
                    if any(k.startswith("ch_CR_") for k in k_names) or (w1 and any(v.GetName().startswith("mass_SR") for v in w1.allVars())):
                        is_sliding = True
                        break
        f_check.Close()

if is_sliding:
    import subprocess, sys
    out_s = args.output_folder if args.output_folder.endswith("/s") else os.path.join(args.output_folder, "s")
    out_b = args.output_folder if args.output_folder.endswith("/b") else os.path.join(args.output_folder, "b")

    cmd_sw_s = [
        sys.executable,
        os.path.join(os.path.dirname(__file__), "utilities", "plot_sliding_window_fit.py"),
        "-f", args.fit_file,
        "-m", str(args.mass),
        "-e", args.era,
        "-o", out_s,
    ]
    if args.tag:
        cmd_sw_s.extend(["--tag", args.tag])

    print(f">> Delegating sliding-window S+B plot to plot_sliding_window_fit.py: {' '.join(cmd_sw_s)}")
    subprocess.run(cmd_sw_s, check=True)

    if out_b != out_s:
        cmd_sw_b = list(cmd_sw_s)
        cmd_sw_b[cmd_sw_b.index(out_s)] = out_b
        print(f">> Delegating sliding-window plot to: {' '.join(cmd_sw_b)}")
        subprocess.run(cmd_sw_b, check=True)
    sys.exit(0)

m = w1.var("mass") if w1 else None
if not m:
    import subprocess, sys
    out_s = args.output_folder if args.output_folder.endswith("/s") else os.path.join(args.output_folder, "s")
    out_b = args.output_folder if args.output_folder.endswith("/b") else os.path.join(args.output_folder, "b")

    cmd_s = [
        sys.executable,
        os.path.join(os.path.dirname(__file__), "utilities", "plot_split_regions_fit.py"),
        "-i", args.input,
        "-f", args.fit_file,
        "-o", out_s,
        "-m", str(args.mass),
        "-c", str(args.cat_id),
        "-r", args.region,
        "--era", args.era,
        "--binned", str(args.binned),
        "--tag", args.tag
    ]
    print(f">> Delegating split-region S+B plot to plot_split_regions_fit.py: {' '.join(cmd_s)}")
    subprocess.run(cmd_s, check=True)

    cmd_b = [
        sys.executable,
        os.path.join(os.path.dirname(__file__), "utilities", "plot_split_regions_fit.py"),
        "-i", args.input,
        "-f", args.fit_file,
        "-o", out_b,
        "-m", str(args.mass),
        "-c", str(args.cat_id),
        "-r", args.region,
        "--era", args.era,
        "--binned", str(args.binned),
        "--tag", args.tag,
        "--b_only"
    ]
    print(f">> Delegating split-region B-only plot to plot_split_regions_fit.py: {' '.join(cmd_b)}")
    subprocess.run(cmd_b, check=True)
    sys.exit(0)

m_min = m.getMin()
m_max = m.getMax()

# sigma_mass = 0.025
# if args.mass > 2.0:
#     sigma_mass = 0.07
# if args.mass > 7.1:
#     sigma_mass = 0.1    
# m_min, m_max = args.mass - sigma_mass*3, args.mass + sigma_mass*2

print(f"Mass range: {m_min} - {m_max}")

lumi = 6.68

# if running binned, need to retrieve INPUT dataset to get correct uncertainties
if args.binned:
    input_path = f"Xee_ee_{era}.input.root" if os.path.exists(f"Xee_ee_{era}.input.root") else f"../common/Xee_ee_{era}.input.root"
    f2 = ROOT.TFile.Open(input_path, "READ")
    dataset = f2.Get("w").data("data_obs")
    # also retrieve luminosity
    lumi = f2.Get("w").var(f"luminosity_{era}").getVal()
else:
    dataset = f1.Get("w").data("data_obs")

print(f"Running on luminosity: {lumi} fb^-1")

# # DEBUG: iterate over dataset entries and print weight + weightError
# for i in range(dataset.numEntries()):
#     entry = dataset.get(i)
#     weight = dataset.weight()
#     weight_error = dataset.weightError(ROOT.RooAbsData.SumW2)
#     print(f"DEBUG: Entry {i}: weight = {weight}, weight_error = {weight_error}")

error_type = ROOT.RooAbsData.Poisson if args.binned and "data" not in args.tag else ROOT.RooAbsData.SumW2

# finally, retrieve total S+B fit distribution from last file
f2 = ROOT.TFile.Open(args.fit_file, "READ")
# total_distro = f2.Get(f"shapes_fit_b/Xee_ee_{cat_id}_2023/total_background")
# dy_bkg = f2.Get(f"shapes_fit_b/Xee_ee_{cat_id}_2023/dy")
# psi2s_bkg = f2.Get(f"shapes_fit_b/Xee_ee_{cat_id}_2023/psi2s")
# jpsi_bkg = f2.Get(f"shapes_fit_b/Xee_ee_{cat_id}_2023/jpsi")
# dy_n = f2.Get("norm_fit_b").selectByName(f"Xee_ee_{cat_id}_2023/dy").first().getValV()
# psi2s_n = f2.Get("norm_fit_b").selectByName(f"Xee_ee_{cat_id}_2023/psi2s").first().getValV()
# jpsi_n = f2.Get("norm_fit_b").selectByName(f"Xee_ee_{cat_id}_2023/jpsi").first().getValV()
# total_n = f2.Get("norm_fit_b").selectByName(f"Xee_ee_{cat_id}_2023/total_background").first().getValV()

# Define region-specific configurations
region_config = {
    "region0": {
        # "resonant_bkgs": ["phi", "omega", "eta"],
        # "bkg_labels": ["Non-resonant", "#phi", "#omega", "#eta"],
        # "all_labels": ["#phi", "#omega", "#eta", "Non-resonant", "Signal", "Total S+B"]
        "resonant_bkgs": ["phi", "omega"],
        "bkg_labels": ["Nonresonant", "#phi", "#omega"],
        "all_labels": ["#phi", "#omega", "Nonresonant", "Signal", "Total S+B"]
    },
    "region1": {
        "resonant_bkgs": ["jpsi", "psi2s"],
        "bkg_labels": ["Nonresonant", "J/#psi", "#psi(2S)"],
        "all_labels": ["J/#psi", "#psi(2S)", "Nonresonant", "Signal", "Total S+B"]
    },
    "region2": {
        "resonant_bkgs": ["upsilon1s", "upsilon2s"],
        "bkg_labels": ["Nonresonant", "#Upsilon(1S)", "#Upsilon(2S)"],
        "all_labels": ["#Upsilon(1S)", "#Upsilon(2S)" "Nonresonant", "Signal", "Total S+B"]
    }
}

# if args.no_res:
#     print(f"DEBUG: No resonant backgrounds will be included in the plot", flush=True)
#     for region in ["region0", "region1", "region2"]:
#         region_config[region]["resonant_bkgs"] = []
#         region_config[region]["bkg_labels"] = ["Non-resonant"]
#         region_config[region]["all_labels"] = ["Non-resonant", "Signal", "Total S+B"]

# Label mapping for background/signal components
component_labels = {
    "dy": "Nonresonant",
    "phi": "#phi",
    "omega": "#omega",
    "eta": "#eta",
    "jpsi": "J/#psi",
    "psi2s": "#psi(2S)",
    "upsilon1s": "#Upsilon(1S)",
    "upsilon2s": "#Upsilon(2S)",
    "Zd": "Signal",
    "total": "Total S+B",
    "total_background": "Total B Fit",
}

candidate_resonant_bkgs = region_config[args.region]["resonant_bkgs"]
candidate_all_bkgs = ["dy"] + candidate_resonant_bkgs + ["total_background"]

# Build channel name based on era
channel_name = f"Xee_ee_{cat_id}_{era}"

norm_fit_b = f2.Get("norm_fit_b")
shapes_dir_b = f2.Get(f"shapes_fit_b/{channel_name}")

# If the standard single-channel directory is not found, check if this is a split-region fit
if not shapes_dir_b:
    shapes_fit_b_dir = f2.Get("shapes_fit_b")
    shapes_prefit_dir = f2.Get("shapes_prefit")
    target_dir = shapes_fit_b_dir if shapes_fit_b_dir else shapes_prefit_dir
    if target_dir:
        dir_keys = [k.GetName() for k in target_dir.GetListOfKeys()]
        if any(k.startswith("ch_CR_") for k in dir_keys) or (w1 and any(v.GetName().startswith("mass_SR") for v in w1.allVars())):
            import subprocess
            script_dir = os.path.dirname(os.path.abspath(__file__))
            sw_plot_script = os.path.join(script_dir, "utilities", "plot_sliding_window_fit.py")
            cmd_sw = [
                sys.executable, sw_plot_script,
                "-f", args.fit_file,
                "-m", str(args.mass),
                "-e", args.era,
                "-o", os.path.join(args.output_folder, "s"),
            ]
            if args.tag:
                cmd_sw.extend(["--tag", args.tag])
            print(f">> Delegating sliding-window plot to: {' '.join(cmd_sw)}")
            subprocess.run(cmd_sw, check=True)
            os._exit(0)
        elif any(k.startswith("ch_CR") or k.startswith("ch_SR") for k in dir_keys):
            import subprocess
            script_dir = os.path.dirname(os.path.abspath(__file__))
            split_plot_script = os.path.join(script_dir, "utilities", "plot_split_regions_fit.py")

            base_cmd = [
                sys.executable, split_plot_script,
                "-i", args.input,
                "-f", args.fit_file,
                "-m", str(args.mass),
                "-c", str(args.cat_id),
                "-r", args.region,
                "--era", args.era,
                "--binned", str(args.binned),
            ]
            if args.tag:
                base_cmd.extend(["--tag", args.tag])

            # Plot B-only to output_folder/b
            b_folder = os.path.join(args.output_folder, "b")
            subprocess.run(base_cmd + ["-o", b_folder, "--b_only"], check=True)

            # Plot S+B to output_folder/s
            s_folder = os.path.join(args.output_folder, "s")
            subprocess.run(base_cmd + ["-o", s_folder], check=True)

            os._exit(0)

all_bkgs = []
bkgs = {}
bkg_norms = {}

for bkg_name in candidate_all_bkgs:
    obj = f2.Get(f"shapes_fit_b/{channel_name}/{bkg_name}")
    norm_obj = norm_fit_b.selectByName(f"{channel_name}/{bkg_name}").first() if norm_fit_b else None
    if obj and norm_obj:
        print(f'DEBUG: Found {channel_name}/{bkg_name} in fit_b: {norm_obj.getValV():.1f}')
        all_bkgs.append(bkg_name)
        bkgs[bkg_name] = obj
        bkg_norms[bkg_name] = norm_obj.getValV()
    else:
        print(f'DEBUG: {channel_name}/{bkg_name} not present in fit_b (skipped)')

bkg_components = [b for b in all_bkgs if b != "total_background"]
bkg_component_labels = [component_labels.get(b, b) for b in bkg_components]


# draw
ROOT.gROOT.SetBatch()

c = ROOT.TCanvas("c", "c", 800, 800)

# split canvas between 70% for plot and 30% for pulls
c.Divide(1, 2)
c.cd(1)
ROOT.gPad.SetPad(0, 0.3, 1, 1)
ROOT.gPad.SetBottomMargin(0.001)
ROOT.gPad.SetGrid()
c.cd(2)
# ROOT.gPad.SetTopMargin(0)
ROOT.gPad.SetPad(0, 0, 1, 0.3)
ROOT.gPad.SetGrid()

c.cd(1)

m.setUnit("GeV")
frame = m.frame(m_min, m_max)
frame.SetTitle("")
frame.GetXaxis().SetTitle(r"m_{ee} [GeV]")
frame.GetYaxis().SetTitle(f"Events / {round(bkgs['total_background'].GetBinWidth(1), 4)} GeV")

dataset.plotOn(frame, ROOT.RooFit.DataError(error_type), ROOT.RooFit.MarkerSize(0.5))

frame.Draw()
ROOT.gPad.SetLogy()

# colors = ["#5790fc", "#f89c20", "#e42536"]

colors = [
    "#3f90da",
    "#ffa90e",
    "#bd1f01",
    "#94a4a2",
    "#832db6",
    "#a96b59",
    "#e76300",
]

# rescale histogram to same area as dataset
for idx, bkg_name in enumerate(all_bkgs):
    bkgs[bkg_name].Scale(bkgs[bkg_name].GetBinWidth(1))
    if bkg_name != "total_background":
        bkgs[bkg_name].SetLineColor(ROOT.TColor.GetColor(colors[idx]))
    bkgs[bkg_name].Draw("same")

# dy_bkg.Scale(dy_bkg.GetBinWidth(1))
# dy_bkg.SetLineColor(ROOT.TColor.GetColor(colors[0]))
# dy_bkg.Draw("same")

# jpsi_bkg.Scale(jpsi_bkg.GetBinWidth(1))
# jpsi_bkg.SetLineColor(ROOT.TColor.GetColor(colors[1]))
# jpsi_bkg.Draw("same")

# psi2s_bkg.Scale(jpsi_bkg.GetBinWidth(1))
# psi2s_bkg.SetLineColor(ROOT.TColor.GetColor(colors[2]))
# psi2s_bkg.Draw("same")

# # rescale histogram to same area as dataset
# total_distro.Scale(total_distro.GetBinWidth(1))
# total_distro.Draw("same")

# # compute chi2 of data wrt total model
# data_h = dataset.createHistogram("data_hist", m, ROOT.RooFit.Binning(bkgs["total_background"].GetNbinsX()))
# chi2 = bkgs["total_background"].Chi2Test(data_h, "UU CHI2")
# n_free_params = f1.Get("w").pdf("model_b").getParameters(f1.Get("w").data("data_obs")).selectByAttrib("Constant", False).getSize()
# reduced_chi2 = chi2 / (bkgs["total_background"].GetNbinsX() - 1 - n_free_params)
# print("DEBUG: chi2 =", chi2, "nbins =", bkgs ["total_background"].GetNbinsX(), "n_free_params =", n_free_params, "reduced_chi2 =", reduced_chi2)

# compute chi2 manually from bins
data_h = dataset.createHistogram("data_hist", m, ROOT.RooFit.Binning(bkgs["total_background"].GetNbinsX()))

chi2 = 0.0
for i in range(1, data_h.GetNbinsX() + 1):
    obs = data_h.GetBinContent(i)
    exp = bkgs["total_background"].GetBinContent(i)
    err = data_h.GetBinError(i)
    if err > 0:
        chi2 += ((obs - exp) / err)**2

n_free_params = f1.Get("w").pdf("model_b").getParameters(f1.Get("w").data("data_obs")).selectByAttrib("Constant", False).getSize()
ndof = bkgs["total_background"].GetNbinsX() - 1 - n_free_params
reduced_chi2 = chi2 / ndof if ndof > 0 else 0
print(f"DEBUG: chi2 = {chi2:.2f}, nbins = {bkgs['total_background'].GetNbinsX()}, n_free_params = {n_free_params}, reduced_chi2 = {reduced_chi2:.2f}")

# Make legend
xmin = 0.5 if args.region == "region0" else 0.535 #if args.region == "region1" else 0.2
ymin = 0.15 if args.region == "region0" else 0.6 #if args.region == "region1" else 0.2
# yheight = 0.25 if args.region == "region1" else 0.35
yheight = 0.35 if args.region == "region0" else 0.25
legend = ROOT.TLegend(xmin, ymin, xmin + 0.3, ymin + yheight)
legend.SetFillStyle(0)
legend.SetBorderSize(0)
legend.SetTextSize(0.03)
legend.AddEntry(dataset, "Data", "p")
legend.AddEntry(bkgs["total_background"], f"#splitline{{Total B Fit = {bkg_norms['total_background']:.0f}}}{{#chi^2/ndof = {chi2:.2f} / {(bkgs['total_background'].GetNbinsX() - 1 - n_free_params):.0f} = {reduced_chi2:.2f}}}", "l")
for bkg_label, (bkg_name, bkg_norm) in zip(bkg_component_labels, bkg_norms.items()):
    legend.AddEntry(bkgs[bkg_name], f"{bkg_label} bkg = {bkg_norm:.0f}", "l")
# legend.AddEntry(dy_bkg, f"DY bkg = {dy_n:.0f}", "l")
# legend.AddEntry(jpsi_bkg, f"J/psi bkg = {jpsi_n:.0f}", "l")
# legend.AddEntry(psi2s_bkg, f"psi(2S) bkg = {psi2s_n:.0f}", "l")
legend.Draw()

# Add CMS labels
latex = ROOT.TLatex()
latex.SetNDC()
latex.SetTextFont(42)
latex.SetTextSize(0.045)

# CMS Preliminary label (top left)
latex_cms = ROOT.TLatex()
latex_cms.SetNDC()
latex_cms.SetTextFont(61)  # Bold font for "CMS"
latex_cms.SetTextSize(0.05)
latex_cms.DrawLatex(0.1, 0.92, "CMS")

latex_prelim = ROOT.TLatex()
latex_prelim.SetNDC()
latex_prelim.SetTextFont(52)  # Italic font for "Preliminary"
latex_prelim.SetTextSize(0.04)
latex_prelim.DrawLatex(0.18, 0.92, "Preliminary")

# Luminosity and energy label (top right)
latex.SetTextAlign(31)  # Right align
latex.DrawLatex(0.91, 0.92, f"{lumi:.2f}" + " fb^{#font[122]{\55}1} (13.6 TeV)")

# if args.region == "region1":
#     frame.SetMinimum(8e2)
# elif args.region == "region2":
#     frame.SetMinimum(10)
# elif args.region == "region0":
#     frame.SetMinimum(1)

if args.region == "region1":
    frame.SetMinimum(10)
elif args.region == "region2":
    frame.SetMinimum(1)
elif args.region == "region0":
    frame.SetMinimum(1)

max_factor = 2 if args.region == "region1" else 5

frame.SetMaximum(data_h.GetMaximum() * max_factor)

c.cd(2)
# compute pulls
pulls = ROOT.TGraphAsymmErrors()

for i in range(bkgs["total_background"].GetNbinsX()):
    x = bkgs["total_background"].GetBinCenter(i + 1)
    y = bkgs["total_background"].GetBinContent(i + 1)
    data_y = data_h.GetBinContent(i + 1)
    data_y_err = data_h.GetBinError(i + 1)

    # print(f"DEBUG: Bin {i+1}: x = {x}, y = {y}, data_y = {data_y}, data_y_err = {data_y_err} => pull = {(data_y - y)/data_y_err}", flush = True)

    # print(f"DEBUG: x = {x}, y = {y}, data_y = {data_y}, data_y_err = {data_y_err}", flush = True)
    # print(f"       total bkg = {bkg_norms['total_background']}, dy = {bkg_norms['dy']}, jpsi = {bkg_norms.get('jpsi', 'N/A')}, psi2s = {bkg_norms.get('psi2s', 'N/A')}", flush = True)

    pull_value = 0
    if data_y_err > 0:
        pull_value = (data_y - y) / data_y_err
    else:
        print(f"WARNING: data_y_err is zero at bin {i+1}, setting pull to 0", flush = True)
    pulls.SetPoint(i, x, pull_value)
    pulls.SetPointError(i, 0, 0, 1, 1)

pulls.SetMarkerStyle(20)
pulls.SetMarkerSize(0.5)

# change x-axis range to match the frame
pulls.GetXaxis().SetLimits(frame.GetXaxis().GetXmin(), frame.GetXaxis().GetXmax())
pulls.GetXaxis().SetTitle(r"m_{ee} [GeV]")
pulls.GetXaxis().SetLabelSize(0.07)
pulls.GetXaxis().SetTitleSize(0.1)
pulls.GetYaxis().SetTitle("Pulls")
pulls.GetYaxis().SetLabelSize(0.07)
pulls.GetYaxis().SetTitleSize(0.1)
pulls.GetYaxis().SetTitleOffset(0.3)

# # change y-axis limits to +/- 5
# pulls.GetYaxis().SetRangeUser(-5, 5)

# change bottom padding
ROOT.gPad.SetBottomMargin(0.25)
pulls.Draw("AP E1")

# draw horizontal line at 0
line = ROOT.TLine(frame.GetXaxis().GetXmin(), 0, frame.GetXaxis().GetXmax(), 0)
line.SetLineColor(ROOT.kGray)
line.SetLineStyle(2)
line.Draw("same")

for ext in ['png', 'pdf']:
    c.SaveAs(os.path.join(args.output_folder, "b", f"mu0_fit_b_M{mass_string}{tag_label}.{ext}"))

candidate_all_funcs = candidate_resonant_bkgs + ["dy", "Zd", "total"]

norm_fit_s = f2.Get("norm_fit_s")
all_funcs = []
all_distros = {}
all_norms = {}

for name in candidate_all_funcs:
    obj = f2.Get(f"shapes_fit_s/{channel_name}/{name}")
    norm_obj = norm_fit_s.selectByName(f"{channel_name}/{name}").first() if norm_fit_s else None
    if obj and norm_obj:
        print(f'DEBUG: Found {channel_name}/{name} in fit_s: {norm_obj.getValV():.1f}')
        all_funcs.append(name)
        all_distros[name] = obj
        all_norms[name] = norm_obj.getValV()
    else:
        print(f'DEBUG: {channel_name}/{name} not present in fit_s (skipped)')

all_distro_labels = [component_labels.get(name, name) for name in all_funcs]
# extract best fit r from tree_fit_sb tree in f2
fit_tree = f2.Get("tree_fit_sb")
fit_tree.GetEntry(0)
signal_r = fit_tree.r
signal_rHiErr = fit_tree.rHiErr
signal_rLoErr = fit_tree.rLoErr
print(f"DEBUG: signal_r = {signal_r}, signal_rHiErr = {signal_rHiErr}, signal_rLoErr = {signal_rLoErr}")

# total_distro = f2.Get(f"shapes_fit_s/Xee_ee_{cat_id}_2023/total")
# dy_bkg = f2.Get(f"shapes_fit_s/Xee_ee_{cat_id}_2023/dy")
# psi2s_bkg = f2.Get(f"shapes_fit_s/Xee_ee_{cat_id}_2023/psi2s")
# jpsi_bkg = f2.Get(f"shapes_fit_s/Xee_ee_{cat_id}_2023/jpsi")
# signal = f2.Get(f"shapes_fit_s/Xee_ee_{cat_id}_2023/Zd")

# total_n = f2.Get("norm_fit_s").selectByName(f"Xee_ee_{cat_id}_2023/total").first().getValV()
# dy_n = f2.Get("norm_fit_s").selectByName(f"Xee_ee_{cat_id}_2023/dy").first().getValV()
# psi2s_n = f2.Get("norm_fit_s").selectByName(f"Xee_ee_{cat_id}_2023/psi2s").first().getValV()
# jpsi_n = f2.Get("norm_fit_s").selectByName(f"Xee_ee_{cat_id}_2023/jpsi").first().getValV()
# signal_n = f2.Get("norm_fit_s").selectByName(f"Xee_ee_{cat_id}_2023/Zd").first().getValV()

c2 = ROOT.TCanvas("c2", "c2", 800, 800)

# split canvas between 70% for plot and 30% for pulls
c2.Divide(1, 2)
c2.cd(1)
ROOT.gPad.SetPad(0, 0.3, 1, 1)
ROOT.gPad.SetBottomMargin(0.001)
ROOT.gPad.SetGrid()
c2.cd(2)
# ROOT.gPad.SetTopMargin(0)
ROOT.gPad.SetPad(0, 0, 1, 0.3)
ROOT.gPad.SetGrid()

c2.cd(1)

# m.setUnit("GeV")
n_bins_fit = all_distros["total"].GetNbinsX()

# Force the frame to use the exact number of bins from the fit
frame = m.frame(
    ROOT.RooFit.Range(m_min, m_max), ROOT.RooFit.Bins(n_bins_fit)
)
# frame = m.frame(m_min, m_max)

frame.SetTitle("") 
frame.GetXaxis().SetTitle(r"m_{ee} [GeV]")
# frame.GetYaxis().SetTitle("Events / 6 MeV");

dataset.plotOn(frame, ROOT.RooFit.DataError(error_type), ROOT.RooFit.MarkerSize(0.5), ROOT.RooFit.Binning(n_bins_fit))

frame.Draw()
ROOT.gPad.SetLogy()

# rescale histogram to same area as dataset
for idx, (distro_name, distro) in enumerate(all_distros.items()):
    distro.Scale(distro.GetBinWidth(1))
    if list(all_distros.keys())[idx] != "":
        distro.SetLineColor(ROOT.TColor.GetColor(colors[idx]))
    if distro_name == "Zd":
        distro.SetLineColor(ROOT.kBlack)
        distro.SetLineWidth(2)
    distro.Draw("same")

# dy_bkg.Scale(dy_bkg.GetBinWidth(1))
# dy_bkg.SetLineColor(ROOT.TColor.GetColor(colors[0]))
# dy_bkg.Draw("same")

# jpsi_bkg.Scale(jpsi_bkg.GetBinWidth(1))
# jpsi_bkg.SetLineColor(ROOT.TColor.GetColor(colors[1]))
# jpsi_bkg.Draw("same")

# psi2s_bkg.Scale(jpsi_bkg.GetBinWidth(1))
# psi2s_bkg.SetLineColor(ROOT.TColor.GetColor(colors[2]))
# psi2s_bkg.Draw("same")

# signal.Scale(signal.GetBinWidth(1))
# signal.SetLineColor(ROOT.kBlack)
# signal.SetLineWidth(2)
# signal.Draw("same")

# # rescale histogram to same area as dataset
# total_distro.Scale(total_distro.GetBinWidth(1))
# total_distro.Draw("same")

# # compute chi2 of data wrt total model
# chi2 = all_distros["total"].Chi2Test(data_h, "UU CHI2")
# n_free_params = f1.Get("w").pdf("model_s").getParameters(f1.Get("w").data("data_obs")).selectByAttrib("Constant", False).getSize()
# reduced_chi2 = chi2 / (all_distros["total"].GetNbinsX() - 1 - n_free_params)

# compute chi2 manually from bins
chi2 = 0.0
for i in range(1, data_h.GetNbinsX() + 1):
    obs = data_h.GetBinContent(i)
    exp = all_distros["total"].GetBinContent(i)
    err = data_h.GetBinError(i)
    if err > 0:
        chi2 += ((obs - exp) / err)**2

n_free_params = f1.Get("w").pdf("model_s").getParameters(f1.Get("w").data("data_obs")).selectByAttrib("Constant", False).getSize()
ndof = all_distros["total"].GetNbinsX() - 1 - n_free_params
reduced_chi2 = chi2 / ndof if ndof > 0 else 0

# # change minimum to 0.1
# if args.region == "region1":
#     frame.SetMinimum(0.1)
# elif args.region == "region2":
#     frame.SetMinimum(10)
# elif args.region == "region0":
#     frame.SetMinimum(1)

# change minimum to 0.1
if args.region == "region1":
    frame.SetMinimum(10)
elif args.region == "region2":
    frame.SetMinimum(1)
elif args.region == "region0":
    frame.SetMinimum(1)

frame.SetMaximum(data_h.GetMaximum() * 5)

# Make legend
xmin = 0.5 if args.region == "region0" else 0.535 # if args.region == "region1" else 0.2
ymin = 0.15 if args.region == "region0" else 0.5 # if args.region == "region1" else 0.2
# yheight = 0.25 if args.region == "region1" else 0.35
yheight = 0.35 if args.region == "region0" else 0.35
legend = ROOT.TLegend(xmin, ymin, xmin + 0.3, ymin + yheight)
legend.SetFillStyle(0)
legend.SetBorderSize(0)
legend.SetTextSize(0.03)
legend.AddEntry(dataset, "Data", "p")
legend.AddEntry(all_distros["total"], f"#splitline{{Total S+B Fit = {all_norms['total']:.0f}}}{{chi2/ndof = {chi2:.2f} / {(all_distros['total'].GetNbinsX() - 1 - n_free_params):.0f} = {reduced_chi2:.2f}}}", "l")
for distro_label, (distro_name, norm) in zip(all_distro_labels, all_norms.items()):
    if distro_name != "total":
        if distro_label == "Signal":
            legend.AddEntry(all_distros[distro_name], f"#splitline{{{distro_label} = {norm:.0f}}}{{(r = {signal_r:.2g} +{signal_rHiErr:.2g}/-{signal_rLoErr:.2g})}}", "l")
        else:
            legend.AddEntry(all_distros[distro_name], f"{distro_label} = {norm:.0f}", "l")
# legend.AddEntry(dy_bkg, f"DY bkg = {dy_n:.0f}", "l")
# legend.AddEntry(jpsi_bkg, f"J/psi bkg = {jpsi_n:.0f}", "l")
# legend.AddEntry(psi2s_bkg, f"psi(2S) bkg = {psi2s_n:.0f}", "l")
# legend.AddEntry(signal, f"Signal = {signal_n:.0f}", "l")
legend.Draw()

# Add CMS labels
latex2 = ROOT.TLatex()
latex2.SetNDC()
latex2.SetTextFont(42)
latex2.SetTextSize(0.045)

# CMS Preliminary label (top left)
latex_cms2 = ROOT.TLatex()
latex_cms2.SetNDC()
latex_cms2.SetTextFont(61)  # Bold font for "CMS"
latex_cms2.SetTextSize(0.05)
latex_cms2.DrawLatex(0.12, 0.91, "CMS")

latex_prelim2 = ROOT.TLatex()
latex_prelim2.SetNDC()
latex_prelim2.SetTextFont(52)  # Italic font for "Preliminary"
latex_prelim2.SetTextSize(0.04)
latex_prelim2.DrawLatex(0.20, 0.91, "Preliminary")

# Luminosity and energy label (top right)
latex2.SetTextAlign(31)  # Right align
latex2.DrawLatex(0.90, 0.91, f"{lumi:.2f}" + " fb^{#font[122]{\55}1} (13.6 TeV)")

c2.cd(2)
# compute pulls
pulls = ROOT.TGraphAsymmErrors()

for i in range(all_distros["total"].GetNbinsX()):
    x = all_distros["total"].GetBinCenter(i + 1)
    y = all_distros["total"].GetBinContent(i + 1)
    data_y = data_h.GetBinContent(i + 1)
    data_y_err = data_h.GetBinError(i + 1)

    # print(f"DEBUG: Bin {i+1}: x = {x}, y = {y}, data_y = {data_y}, data_y_err = {data_y_err}", flush = True)

    pull_value = 0
    if data_y_err > 0:
        pull_value = (data_y - y) / data_y_err
    else:
        print(f"WARNING: data_y_err is zero at bin {i+1}, setting pull to 0", flush = True)
    pulls.SetPoint(i, x, pull_value)
    pulls.SetPointError(i, 0, 0, 1, 1)

pulls.SetMarkerStyle(20)
pulls.SetMarkerSize(0.5)

# change x-axis range to match the frame
pulls.GetXaxis().SetLimits(frame.GetXaxis().GetXmin(), frame.GetXaxis().GetXmax())
pulls.GetXaxis().SetTitle(r"m_{ee} [GeV]")
pulls.GetXaxis().SetLabelSize(0.07)
pulls.GetXaxis().SetTitleSize(0.1)
pulls.GetYaxis().SetTitle("Pulls")
pulls.GetYaxis().SetLabelSize(0.07)
pulls.GetYaxis().SetTitleSize(0.1)
pulls.GetYaxis().SetTitleOffset(0.3)

# change bottom padding
ROOT.gPad.SetBottomMargin(0.25)
pulls.Draw("AP E1")

# draw horizontal line at 0
line = ROOT.TLine(frame.GetXaxis().GetXmin(), 0, frame.GetXaxis().GetXmax(), 0)
line.SetLineColor(ROOT.kGray)
line.SetLineStyle(2)
line.Draw("same")

for ext in ['png', 'pdf']:
    c2.SaveAs(os.path.join(args.output_folder, "s", f"mu0_fit_s_M{mass_string}{tag_label}.{ext}"))

# CLOSE ALL FILES
f1.Close()
if args.binned:
    f2.Close()