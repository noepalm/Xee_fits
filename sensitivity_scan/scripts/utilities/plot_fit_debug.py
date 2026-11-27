import ROOT
import argparse
import os
from math import sqrt
from pathlib import Path

# ==============================================================================
# CONFIGURATION: Custom Bounds
# ==============================================================================
# CUSTOM_XMIN = 1.7   # e.g. 1.8
# CUSTOM_XMAX = 2.2   # e.g. 2.2

# CUSTOM_XMIN = 1.6   # e.g. 1.8
# CUSTOM_XMAX = 2.4   # e.g. 2.2

CUSTOM_XMIN = 7   # e.g. 1.8
CUSTOM_XMAX = 10   # e.g. 2.2

# Manual per-era Y-bounds (None enables automatic computation)
ERA_Y_BOUNDS = {
    "2022":     None,
    "2022EE":   None,
    "2023":     None,
    "2023BPix": None,
    "allYears": None,
}

AUTO_YMAX_FACTOR = 1.2  # buffer above highest point in [xmin, xmax]
AUTO_YMIN_FACTOR = 0.8  # buffer below lowest non-zero point in [xmin, xmax]
ABS_YMIN_FLOOR   = 0.5   # absolute positive floor (log scale)

PULL_YMIN = -4.5
PULL_YMAX =  4.5
# ==============================================================================

def str2bool(v):
    if isinstance(v, bool):
        return v
    if v.lower() in ('yes', 'true', 't', 'y', '1'):
        return True
    elif v.lower() in ('no', 'false', 'f', 'n', '0'):
        return False
    else:
        raise argparse.ArgumentTypeError('Boolean value expected.')

parser = argparse.ArgumentParser()
parser.add_argument('-i', '--input', type=str, default='Xee_ee_4_2023.root', help='File containing input dataset and models')
parser.add_argument('--basefolder', type=str, default='.', help='Base folder for input files')
parser.add_argument('-f', '--fit_file', type=str, default='fitDiagnosticsTest.root', help='File containing fit results')
parser.add_argument('-o', '--output_folder', type=str, default='plots', help='Output folder')
parser.add_argument('-m', '--mass', type=float, default=3.0, help='Mass value to plot')
parser.add_argument('-c', '--cat_id', type=int, default=4, help='Category ID to plot')
parser.add_argument('-r', '--region', type=str, default='region1', choices=["region0", "region1", "region2"])
parser.add_argument('--era', type=str, default='2023', choices=["2022", "2022EE", "2023", "2023BPix", "allYears"])
parser.add_argument('--binned', type=str2bool, nargs='?', const=True, default=False, help='Use binned dataset for plotting')
parser.add_argument('--tag', type=str, default='', help='Tag to append to output filename')
parser.add_argument(
    '--full_spectrum',
    '--full-spectrum',
    action='store_true',
    default=False,
    help='Optionally use the full mass spectrum as taken from the dataset/workspace (for sliding windows where the window is dynamic based on mass and already zoomed)',
)
parser.add_argument('--xmin', type=float, default=None, help='Custom minimum mass boundary')
parser.add_argument('--xmax', type=float, default=None, help='Custom maximum mass boundary')
parser.add_argument('--legend_xmin', '--legend-xmin', type=float, default=None, help='Custom legend xmin (NDC, default: 0.45)')
parser.add_argument('--legend_ymin', '--legend-ymin', type=float, default=None, help='Custom legend ymin (NDC, default: 0.10)')
parser.add_argument('--legend_width', '--legend-width', type=float, default=None, help='Custom legend width (NDC, default: 0.45)')
parser.add_argument('--legend_height', '--legend-height', type=float, default=None, help='Custom legend height (NDC)')
parser.add_argument('--legend_textsize', '--legend-textsize', type=float, default=None, help='Custom legend text size')
parser.add_argument('--no_components', '--no-components', action='store_true', default=False, help='Optionally disable component histograms in the plot')
args = parser.parse_args()

mass_string = f"{args.mass:.2f}" if round(args.mass,2) != round(args.mass,1) else f"{args.mass:.1f}"

ROOT.gROOT.SetBatch(True)
ROOT.gStyle.SetOptStat(0)

# Load workspace and variable
f_ws = ROOT.TFile.Open(str(Path(args.basefolder) / mass_string / args.input), "READ")
if not f_ws or f_ws.IsZombie():
    raise FileNotFoundError(f"Failed to open input workspace: {args.input}")

ws = f_ws.Get("w")
m = ws.var("mass")
m.setUnit("GeV")

if args.full_spectrum:
    m_min = m.getMin()
    m_max = m.getMax()
else:
    xmin_val = args.xmin if args.xmin is not None else CUSTOM_XMIN
    xmax_val = args.xmax if args.xmax is not None else CUSTOM_XMAX
    m_min = xmin_val if xmin_val is not None else m.getMin()
    m_max = xmax_val if xmax_val is not None else m.getMax()

print(f"DEBUG: Plotting mass range: [{m_min:.4f}, {m_max:.4f}] GeV (full_spectrum={args.full_spectrum})")

# Retrieve dataset and luminosity
lumi = 6.68
if args.binned:
    local_path = Path(args.basefolder) / mass_string / f"Xee_ee_{args.era}.input.root"
    common_path = Path(args.basefolder) / f"common/Xee_ee_{args.era}.input.root"
    target_path = local_path if local_path.exists() else common_path
    f_in = ROOT.TFile.Open(str(target_path), "READ")
    if f_in and not f_in.IsZombie():
        ws_in = f_in.Get("w")
        dataset = ws_in.data("data_obs")
        lumi_var = ws_in.var(f"luminosity_{args.era}")
        if lumi_var:
            lumi = lumi_var.getVal()
    else:
        dataset = ws.data("data_obs")
else:
    dataset = ws.data("data_obs")


error_type = ROOT.RooAbsData.Poisson if (args.binned and "data" not in args.tag) else ROOT.RooAbsData.SumW2

# Load fit diagnostics file
f_fit = ROOT.TFile.Open(str(Path(args.basefolder) / mass_string / args.fit_file), "READ")
if not f_fit or f_fit.IsZombie():
    raise FileNotFoundError(f"Failed to open fit file: {args.fit_file}")

channel_name = f"Xee_ee_{args.cat_id}_{args.era}"

# Retrieve shapes
bkg_total = f_fit.Get(f"shapes_fit_b/{channel_name}/total_background")
bkg_s     = f_fit.Get(f"shapes_fit_s/{channel_name}/total_background")
sb_total  = f_fit.Get(f"shapes_fit_s/{channel_name}/total")
sig_shape = f_fit.Get(f"shapes_fit_s/{channel_name}/Zd")

if not bkg_total or not sb_total:
    raise ValueError(f"Could not load shapes for {channel_name} from {args.fit_file}")

# Retrieve resonances for current region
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

res_list = REGION_RESONANCES.get(args.region, [])
bkg_res_shapes = {}
sb_res_shapes = {}

for res in res_list:
    h_b = f_fit.Get(f"shapes_fit_b/{channel_name}/{res}")
    if h_b:
        bkg_res_shapes[res] = h_b
    h_s = f_fit.Get(f"shapes_fit_s/{channel_name}/{res}")
    if h_s:
        sb_res_shapes[res] = h_s

# Retrieve non-resonant shape (e.g. dy)
nonres_candidates = ["dy", "nonresonant", "nonresonant_bkg", "non_resonant"]
nonres_b = None
nonres_s = None

for name in nonres_candidates:
    h = f_fit.Get(f"shapes_fit_b/{channel_name}/{name}")
    if h:
        nonres_b = h
        break

for name in nonres_candidates:
    h = f_fit.Get(f"shapes_fit_s/{channel_name}/{name}")
    if h:
        nonres_s = h
        break

# Retrieve norms
bkg_total_norm = f_fit.Get("norm_fit_b").selectByName(f"{channel_name}/total_background").first().getValV()
bkg_s_norm_obj = f_fit.Get("norm_fit_s").selectByName(f"{channel_name}/total_background").first()
bkg_s_norm     = bkg_s_norm_obj.getValV() if bkg_s_norm_obj else 0.0
sb_total_norm  = f_fit.Get("norm_fit_s").selectByName(f"{channel_name}/total").first().getValV()
sig_norm_obj   = f_fit.Get("norm_fit_s").selectByName(f"{channel_name}/Zd").first()
sig_norm       = sig_norm_obj.getValV() if sig_norm_obj else 0.0

# Retrieve best-fit signal strength r
fit_tree = f_fit.Get("tree_fit_sb")
if fit_tree and fit_tree.GetEntries() > 0:
    fit_tree.GetEntry(0)
    signal_r, r_hi, r_lo = fit_tree.r, fit_tree.rHiErr, fit_tree.rLoErr
else:
    signal_r, r_hi, r_lo = 0.0, 0.0, 0.0

# ----------------- Retrieve Post-Fit Nuisances & Parameters -----------------
fit_result_s = f_fit.Get("fit_s")
fit_params = fit_result_s.floatParsFinal() if fit_result_s else None

# 1. Format mass parameter name (e.g. 9.6 -> 9p6)
mass_str = mass_string.replace('.', 'p')
mean_var_name = f"mean_test_M{mass_str}_{args.era}"

mean_val, mean_err = None, None
if fit_params:
    mean_param = fit_params.find(mean_var_name)
    if mean_param:
        mean_val = mean_param.getVal()
        mean_err = mean_param.getError()

# Fallback: check workspace if it was kept constant or not floated
if mean_val is None:
    ws_mean_param = ws.obj(mean_var_name)
    # also retrieve scale value and set to post-fit; only par left floating in the RooFormula
    ws_scale_param = ws.obj(f"CMS_scale_e")
    ws_postfit_scale = fit_params.find(f"CMS_scale_e") #post-fit value
    # ws_postfit_scale = fit_result_s.constPars().find(f"CMS_scale_e") #post-fit value
    ws_postfit_scale_val = None
    try:
        ws_postfit_scale_val = ws_postfit_scale.getVal()
    except:
        print("DEBUG: Could not retrieve post-fit scale value for CMS_scale_e. Setting to 0")
        ws_postfit_scale_val = 0.0
    ws_scale_param.setVal(ws_postfit_scale_val)  # set to post-fit value
    if ws_mean_param:
        mean_val = ws_mean_param.getVal()
        # mean_err = ws_mean_param.getError()

# print("DEBUG: found mean parameter:", mean_var_name, "=", mean_val, ", with scale = ", ws_scale_param.getVal())

# 2. Retrieve CMS_scale_e post-fit value
scale_e_val, scale_e_err = None, None
if fit_params:
    # Try multiple naming conventions
    possible_scale_names = [
        "CMS_scale_e",
        f"CMS_scale_e_{args.era}",
        "CMS_scale_e_13TeV",
        f"CMS_scale_e_{args.region}"
    ]
    for name in possible_scale_names:
        scale_param = fit_params.find(name)
        if scale_param:
            scale_e_val = scale_param.getVal()
            scale_e_err = scale_param.getError()
            break

# Scale histograms by bin width to match event counts
bin_width = bkg_total.GetBinWidth(1)
all_shapes_to_scale = [bkg_total, bkg_s, sb_total, sig_shape, nonres_b, nonres_s] + list(bkg_res_shapes.values()) + list(sb_res_shapes.values())
for h in all_shapes_to_scale:
    if h:
        h.Scale(bin_width)

# Style distributions
bkg_total.SetLineColor(ROOT.kAzure + 1)
bkg_total.SetLineWidth(2)
bkg_total.SetLineStyle(2)

if nonres_b:
    nonres_b.SetLineColor(bkg_total.GetLineColor())
    nonres_b.SetLineWidth(1)
    nonres_b.SetLineStyle(4)

for h in bkg_res_shapes.values():
    h.SetLineColor(bkg_total.GetLineColor())
    h.SetLineWidth(1)
    h.SetLineStyle(1)

if bkg_s:
    bkg_s.SetLineColor(ROOT.kTeal + 2)
    bkg_s.SetLineWidth(2)
    bkg_s.SetLineStyle(3)

sb_res_color = bkg_s.GetLineColor() if bkg_s else (ROOT.kRed + 1)

if nonres_s:
    nonres_s.SetLineColor(sb_res_color)
    nonres_s.SetLineWidth(1)
    nonres_s.SetLineStyle(4)

for h in sb_res_shapes.values():
    h.SetLineColor(sb_res_color)
    h.SetLineWidth(1)
    h.SetLineStyle(1)

sb_total.SetLineColor(ROOT.kRed + 1)
sb_total.SetLineWidth(2)

if sig_shape:
    sig_shape.SetLineColor(ROOT.kBlack)
    sig_shape.SetLineWidth(2)

# Build data histogram
nbins = bkg_total.GetNbinsX()
data_h = dataset.createHistogram("data_hist", m, ROOT.RooFit.Binning(nbins))

# Ensure bin uncertainties are Poisson errors: if TH1 error was populated as sumw2 = N^2 (error == content), fix to sqrt(N)
if data_h.GetNbinsX() > 0 and data_h.GetBinContent(1) > 1 and abs(data_h.GetBinError(1) - data_h.GetBinContent(1)) < 1e-4:
    for i in range(1, data_h.GetNbinsX() + 1):
        c = data_h.GetBinContent(i)
        data_h.SetBinError(i, sqrt(c) if c > 0 else 1.0)

# ==============================================================================
# AUTOMATIC OR OVERRIDDEN Y-BOUND DETERMINATION
# ==============================================================================
era_override = ERA_Y_BOUNDS.get(args.era, None)

if era_override is not None and era_override[0] is not None and era_override[1] is not None:
    y_min, y_max = era_override
else:
    window_max = 0.0
    window_min = float('inf')

    for i in range(1, nbins + 1):
        x_center = data_h.GetBinCenter(i)
        if m_min <= x_center <= m_max:
            d_val = data_h.GetBinContent(i)
            d_err = data_h.GetBinError(i)
            b_val = bkg_total.GetBinContent(i)
            sb_val = sb_total.GetBinContent(i)

            current_max = max(d_val + d_err, b_val, sb_val)
            if current_max > window_max:
                window_max = current_max

            positive_candidates = [val for val in (d_val - d_err, d_val, b_val, sb_val) if val > 0]
            if positive_candidates:
                current_min = min(positive_candidates)
                if current_min < window_min:
                    window_min = current_min

    if window_min == float('inf'):
        window_min = ABS_YMIN_FLOOR

    y_max = window_max * AUTO_YMAX_FACTOR
    y_min = max(window_min * AUTO_YMIN_FACTOR, ABS_YMIN_FLOOR)

# Compute chi2 for S+B manually
chi2 = 0.0
for i in range(1, nbins + 1):
    obs = data_h.GetBinContent(i)
    exp = sb_total.GetBinContent(i)
    err = data_h.GetBinError(i)
    if err > 0:
        chi2 += ((obs - exp) / err) ** 2

# TEMPORARY FOR SLIDING WINDOW: freeze pdf params manually
eras_for_freeze = ["2022", "2022EE", "2023", "2023BPix"]
freeze_params = ",".join(
    [f"t{i}_{era}_envelope" for i in range(2, 15) for era in eras_for_freeze]
    + [f"a{i}_{era}_envelope" for i in range(3, 15) for era in eras_for_freeze]
    # + [f"CMS_EXO25020_bkgEnvelopeIdx_{era}" for era in eras_for_freeze]
)

# freeze all pdf params in the list
for param_name in freeze_params.split(","):
    param = ws.pdf("model_s").getParameters(ws.data("data_obs")).find(param_name)
    if param:
        # print("DEBUG: successfuly froze parameter:", param_name)
        param.setConstant(True)

n_free_params = ws.pdf("model_s").getParameters(ws.data("data_obs")).selectByAttrib("Constant", False).getSize()
ndof = max(nbins - 1 - n_free_params, 1)
print("DEBUG: ndof = ", ndof, " (nbins=", nbins, ", n_free_params=", n_free_params, ")")
reduced_chi2 = chi2 / ndof

# ----------------- Canvas Setup -----------------
c = ROOT.TCanvas("c", "c", 800, 800)
c.Divide(1, 2)

# Top pad (Main plot)
c.cd(1)
ROOT.gPad.SetPad(0, 0.3, 1, 1)
ROOT.gPad.SetBottomMargin(0.001)
ROOT.gPad.SetLeftMargin(0.12)
ROOT.gPad.SetRightMargin(0.05)
ROOT.gPad.SetLogy()

frame = m.frame(m_min, m_max)
frame.SetTitle("")
frame.GetXaxis().SetTitle("m(ee) [GeV]")
frame.GetXaxis().SetLabelSize(0)
frame.GetXaxis().SetTitleSize(0)
frame.GetYaxis().SetTitle(f"Events / {round(bin_width, 4)} GeV")
frame.GetYaxis().SetTitleSize(0.045)
frame.GetYaxis().SetTitleOffset(1.2)

dataset.plotOn(frame, ROOT.RooFit.DataError(error_type), ROOT.RooFit.MarkerSize(0.5))
frame.Draw()

bkg_total.Draw("same hist")

if bkg_s:
    bkg_s.Draw("same hist")

if not args.no_components:
    if nonres_b:
        nonres_b.Draw("same hist")
    for h in bkg_res_shapes.values():
        h.Draw("same hist")
    if nonres_s:
        nonres_s.Draw("same hist")
    for h in sb_res_shapes.values():
        h.Draw("same hist")


sb_total.Draw("same hist")
if sig_shape:
    sig_shape.Draw("same hist")

frame.GetXaxis().SetRangeUser(m_min, m_max)
frame.SetMinimum(y_min)
frame.SetMaximum(y_max)

# ----------------- Legend Setup -----------------
leg_xmin = args.legend_xmin if args.legend_xmin is not None else 0.45
leg_ymin = args.legend_ymin if args.legend_ymin is not None else 0.10
leg_width = args.legend_width if args.legend_width is not None else 0.45

num_extra_entries = len(bkg_res_shapes) + len(sb_res_shapes) + (1 if nonres_b else 0) + (1 if nonres_s else 0)
default_yheight = 0.37 + (0.015 * num_extra_entries if num_extra_entries > 0 else 0.0)
leg_height = args.legend_height if args.legend_height is not None else default_yheight

default_textsize = 0.024 if num_extra_entries > 0 else 0.028
leg_textsize = args.legend_textsize if args.legend_textsize is not None else default_textsize

legend = ROOT.TLegend(leg_xmin, leg_ymin, leg_xmin + leg_width, leg_ymin + leg_height)
legend.SetFillStyle(0)
legend.SetBorderSize(0)
legend.SetTextFont(42)
legend.SetTextSize(leg_textsize)
legend.AddEntry(dataset, "Data", "p")
legend.AddEntry(sb_total, f"#splitline{{Total S+B Fit = {sb_total_norm:.0f}}}{{#chi^2/ndof = {chi2:.2f} / {ndof} = {reduced_chi2:.2f}}}", "l")
if bkg_s:
    legend.AddEntry(bkg_s, f"B component (S+B fit) = {bkg_s_norm:.0f}", "l")
legend.AddEntry(bkg_total, f"Total B Fit (B-only) = {bkg_total_norm:.0f}", "l")

if not args.no_components:
    if nonres_b:
        legend.AddEntry(nonres_b, "Non-res. (B-only)", "l")
    if nonres_s:
        legend.AddEntry(nonres_s, "Non-res. (S+B)", "l")

    for res in res_list:
        title = RESONANCE_TITLES.get(res, res)
        if res in bkg_res_shapes:
            legend.AddEntry(bkg_res_shapes[res], f"{title} (B-only)", "l")
        if res in sb_res_shapes:
            legend.AddEntry(sb_res_shapes[res], f"{title} (S+B)", "l")

if sig_shape:
    # Build informative signal label with r, mean, and scale_e
    sig_line1 = f"Signal = {sig_norm:.0f} (r = {signal_r:.2g}^{{+{r_hi:.2g}}}_{{-{r_lo:.2g}}})"
    
    sub_lines = []
    if mean_val is not None:
        sub_lines.append(f"#mu = {mean_val:.4f}")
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
latex_lumi.DrawLatex(0.95, 0.92, f"{lumi:.2f}" + " fb^{#font[122]{\55}1} (13.6 TeV)")

# ----------------- Bottom Pad (Pulls) -----------------
c.cd(2)
ROOT.gPad.SetPad(0, 0, 1, 0.3)
ROOT.gPad.SetBottomMargin(0.25)
ROOT.gPad.SetTopMargin(0.02)
ROOT.gPad.SetLeftMargin(0.12)
ROOT.gPad.SetRightMargin(0.05)

pulls_sb = ROOT.TGraphAsymmErrors()
pulls_b = ROOT.TGraphAsymmErrors()

dx = bin_width * 0.12

for i in range(nbins):
    x = sb_total.GetBinCenter(i + 1)
    if not (m_min <= x <= m_max):
        continue

    data_y = data_h.GetBinContent(i + 1)
    data_y_err = data_h.GetBinError(i + 1)

    val_sb = (data_y - sb_total.GetBinContent(i + 1)) / data_y_err if data_y_err > 0 else 0.0
    val_b  = (data_y - bkg_total.GetBinContent(i + 1)) / data_y_err if data_y_err > 0 else 0.0

    idx = pulls_sb.GetN()
    pulls_sb.SetPoint(idx, x + dx, val_sb)
    pulls_sb.SetPointError(idx, 0, 0, 1, 1)

    pulls_b.SetPoint(idx, x - dx, val_b)
    pulls_b.SetPointError(idx, 0, 0, 1, 1)

# Pull formatting
pulls_sb.SetMarkerStyle(20)
pulls_sb.SetMarkerSize(0.5)
pulls_sb.SetMarkerColor(ROOT.kRed + 1)
pulls_sb.SetLineColor(ROOT.kRed + 1)

pulls_b.SetMarkerStyle(24)
pulls_b.SetMarkerSize(0.5)
pulls_b.SetMarkerColor(ROOT.kAzure + 1)
pulls_b.SetLineColor(ROOT.kAzure + 1)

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
line0 = ROOT.TLine(m_min, 0, m_max, 0)
line0.SetLineColor(ROOT.kGray + 2)
line0.SetLineStyle(2)
line0.Draw("same")

for y_band in [-2.0, 2.0]:
    line_band = ROOT.TLine(m_min, y_band, m_max, y_band)
    line_band.SetLineColor(ROOT.kGray + 1)
    line_band.SetLineStyle(3)
    line_band.Draw("same")

# Sub-legend for pulls
leg_pull = ROOT.TLegend(0.15, 0.76, 0.35, 0.94)
leg_pull.SetNColumns(2)
leg_pull.SetBorderSize(0)
leg_pull.SetFillStyle(0)
leg_pull.SetTextFont(42)
leg_pull.SetTextSize(0.065)
leg_pull.AddEntry(pulls_sb, "S+B", "pe")
leg_pull.AddEntry(pulls_b, "B-only", "pe")
leg_pull.Draw()

# ----------------- Save Outputs -----------------
# tag_label = f"_{args.tag}" if args.tag else ""
tag_label = args.tag
out_dir = args.output_folder #os.path.join(args.output_folder, "overlay")
# out_dir = os.path.join(args.output_folder, "frozenNonRes")
os.makedirs(out_dir, exist_ok=True)

for ext in ['png', 'pdf']:
    out_file = os.path.join(out_dir, f"fit_overlay_M{mass_string}{tag_label}_{args.era}.{ext}")
    c.SaveAs(out_file)

print(f"[OK] Saved plots to {out_dir}")

# Cleanup
f_ws.Close()
if args.binned and 'f_in' in locals() and f_in:
    f_in.Close()
f_fit.Close()