#!/usr/bin/env python3
import ROOT
import argparse
import os
from math import sqrt
from pathlib import Path

REGION_CONFIGS = {
    "region0": {
        "xmin": 0.5,
        "xmax": 2.4,
        "boundary": 1.2,
        "left_label": "CR",
        "right_label": "SR",
        "resonances": [
            ("phi", "#phi", ROOT.kViolet + 1),
            ("omega", "#omega", ROOT.kTeal + 2),
        ],
        "left_title": "#leftarrow CR [0.7 - 1.1 GeV]",
        "right_title": "SR [1.1 - 2.4 GeV] #rightarrow",
        "left_text_pos": 0.38,
        "right_text_pos": 0.68,
    },
    "region1": {
        "xmin": 2.0,
        "xmax": 7.0,
        "boundary": 4.0,
        "left_label": "CR",
        "right_label": "SR",
        "resonances": [
            ("jpsi", "J/#psi", ROOT.kViolet + 1),
            ("psi2s", "#psi(2S)", ROOT.kTeal + 2),
        ],
        "left_title": "#leftarrow CR [2.5 - 4.0 GeV]",
        "right_title": "SR [4.0 - 7.0 GeV] #rightarrow",
        "left_text_pos": 0.38,
        "right_text_pos": 0.68,
    },
    "region2": {
        "xmin": 6.0,
        # "xmax": 10.511111111111111,
        "xmax": 12,
        # "boundary": 6.0 + 103 * (14.0 / 450.0),
        "boundary": 8.0, #was 8.8
        "left_label": "SR1",
        "right_label": "CR",
        "resonances": [
            ("upsilon1s", "#Upsilon(1S)", ROOT.kViolet + 1),
            ("upsilon2s", "#Upsilon(2S)", ROOT.kTeal + 2),
        ],
        "left_title": "#leftarrow SR1 [6.0 - 8.8 GeV]",
        "right_title": "CR [8.8 - 12.0 GeV] #rightarrow",
        "left_text_pos": 0.38,
        "right_text_pos": 0.68,
    },
}

RESONANCE_METADATA = {
    "phi": ("#phi", ROOT.kViolet + 1),
    "omega": ("#omega", ROOT.kTeal + 2),
    "jpsi": ("J/#psi", ROOT.kViolet + 1),
    "psi2s": ("#psi(2S)", ROOT.kTeal + 2),
    "upsilon1s": ("#Upsilon(1S)", ROOT.kViolet + 1),
    "upsilon2s": ("#Upsilon(2S)", ROOT.kTeal + 2),
    "upsilon3s": ("#Upsilon(3S)", ROOT.kSpring + 2),
}

AUTO_YMAX_FACTOR = 1.3
AUTO_YMIN_FACTOR = 0.8
ABS_YMIN_FLOOR   = 0.5

def fmt_energy(val):
    """Format energy values cleanly, snapping boundary values within 0.025 to 1 decimal place."""
    val_r1 = round(val, 1)
    if abs(val - val_r1) < 0.025:
        val = val_r1
    s = f"{val:.2f}".rstrip("0").rstrip(".")
    if "." not in s:
        s += ".0"
    return s

def detect_region_layout(f_file, fit_dir, eras):
    """
    Dynamically detect subregion boundaries, orientation (CR vs SR),
    and resonant components directly from the fit output file.
    """
    d = f_file.Get(fit_dir)
    if not d:
        return None
    all_keys = [k.GetName() for k in d.GetListOfKeys()]

    # Pick the reference era to inspect channel shapes
    e0 = eras[0]
    e_chs = [k for k in all_keys if k.endswith(f"_{e0}")]
    if len(e_chs) < 2:
        e_chs = [k for k in all_keys if f"_{e0}_" in k or k.endswith(f"_{e0}")]
    if len(e_chs) < 2:
        e_chs = all_keys[:2]

    ch_info = []
    for ch in e_chs:
        subd = f_file.Get(f"{fit_dir}/{ch}")
        if not subd:
            continue
        h = subd.Get("total") or subd.Get("dy") or subd.Get("total_background")
        if not h:
            for sk in subd.GetListOfKeys():
                obj = sk.ReadObj()
                if obj and obj.InheritsFrom("TH1"):
                    h = obj
                    break
        if not h:
            continue
        xmin = float(h.GetXaxis().GetXmin())
        xmax = float(h.GetXaxis().GetXmax())

        # Determine label from channel name tokens
        toks = ch.split("_")
        if "CR" in toks:
            lbl = "CR"
        elif "SR1" in toks:
            lbl = "SR1"
        elif "SR2" in toks:
            lbl = "SR2"
        elif "SR" in toks:
            lbl = "SR"
        else:
            lbl = toks[1] if len(toks) > 1 else ch

        std_procs = {"data", "dy", "Zd", "total", "total_signal", "total_background", "total_covar"}
        procs = [k.GetName() for k in subd.GetListOfKeys()]
        res_names = [p for p in procs if p not in std_procs]
        ch_info.append({"name": ch, "label": lbl, "xmin": xmin, "xmax": xmax, "res": res_names})

    if len(ch_info) < 2:
        return None

    ch_info.sort(key=lambda c: c["xmin"])
    left, right = ch_info[0], ch_info[1]

    xmin = left["xmin"]
    boundary = left["xmax"]
    xmax = right["xmax"]

    # Union of discovered resonance names
    discovered_res = []
    for r in left["res"] + right["res"]:
        if r not in discovered_res:
            discovered_res.append(r)

    # Calculate centered NDC text positions
    x_c_left = (xmin + boundary) / 2.0
    x_c_right = (boundary + xmax) / 2.0
    pad_w = xmax - xmin
    ndc_left = 0.12 + ((x_c_left - xmin) / pad_w) * 0.83 if pad_w > 0 else 0.38
    ndc_right = 0.12 + ((x_c_right - xmin) / pad_w) * 0.83 if pad_w > 0 else 0.68

    return {
        "xmin": xmin,
        "boundary": boundary,
        "xmax": xmax,
        "left_label": left["label"],
        "right_label": right["label"],
        "ndc_left": ndc_left,
        "ndc_right": ndc_right,
        "resonances": discovered_res,
    }

PULL_YMIN = -4.5
PULL_YMAX =  4.5

def str2bool(v):
    if isinstance(v, bool):
        return v
    if v.lower() in ('yes', 'true', 't', 'y', '1'):
        return True
    elif v.lower() in ('no', 'false', 'f', 'n', '0'):
        return False
    else:
        raise argparse.ArgumentTypeError('Boolean value expected.')

parser = argparse.ArgumentParser(description="Plot joined split-region fit results showing seamless continuity at boundary.")
parser.add_argument('-i', '--input', type=str, default='Xee_ee_4_2022.root', help='File containing input dataset and models')
parser.add_argument('--basefolder', type=str, default='.', help='Base folder for input files')
parser.add_argument('-f', '--fit_file', type=str, default='fitDiagnostics_inclusive_2022.root', help='File containing fit results')
parser.add_argument('-o', '--output_folder', type=str, default='plots', help='Output folder')
parser.add_argument('-m', '--mass', type=float, default=9.0, help='Mass value to plot')
parser.add_argument('-c', '--cat_id', type=int, default=4, help='Category ID to plot')
parser.add_argument('-r', '--region', type=str, default='region2', choices=["region0", "region1", "region2"])
parser.add_argument('--era', type=str, default='2022', choices=["2022", "2022EE", "2023", "2023BPix", "allYears"])
parser.add_argument('--binned', type=str2bool, nargs='?', const=True, default=True, help='Use binned dataset')
parser.add_argument('--tag', type=str, default='', help='Tag to append to output filename')
parser.add_argument('--xmin', type=float, default=None, help='Custom minimum mass boundary')
parser.add_argument('--xmax', type=float, default=None, help='Custom maximum mass boundary')
parser.add_argument('--legend_xmin', type=float, default=None, help='Custom legend xmin (NDC)')
parser.add_argument('--legend_ymin', type=float, default=None, help='Custom legend ymin (NDC)')
parser.add_argument('--legend_width', type=float, default=None, help='Custom legend width (NDC)')
parser.add_argument('--legend_height', type=float, default=None, help='Custom legend height (NDC)')
parser.add_argument('--legend_textsize', type=float, default=None, help='Custom legend text size')
parser.add_argument('--b_only', action='store_true', help='Plot B-only fit instead of S+B fit')
parser.add_argument('--prefit', action='store_true', help='Plot prefit shapes instead of postfit shapes')
parser.add_argument('--logy', type=str2bool, nargs='?', const=True, default=True, help='Use log scale on y-axis (defaults to True)')
args = parser.parse_args()

mass_string = f"{args.mass:.2f}" if round(args.mass, 2) != round(args.mass, 1) else f"{args.mass:.1f}"

ROOT.gROOT.SetBatch(True)
ROOT.gStyle.SetOptStat(0)

# Locate fit results file
fit_path = Path(args.basefolder) / mass_string / args.fit_file
if not fit_path.exists():
    # Fallback to direct path
    fit_path = Path(args.fit_file)
if not fit_path.exists():
    raise FileNotFoundError(f"Cannot find fit file: {fit_path}")

f_fit = ROOT.TFile.Open(str(fit_path), "READ")
if not f_fit or f_fit.IsZombie():
    raise FileNotFoundError(f"Failed to open fit file: {fit_path}")

eras_to_load = ["2022", "2022EE", "2023", "2023BPix"] if args.era == "allYears" else [args.era]

dir_s = "shapes_prefit" if args.prefit else "shapes_fit_s"
dir_b = "shapes_prefit" if args.prefit else "shapes_fit_b"
inspect_dir = dir_b if (args.b_only or not f_fit.Get(dir_s)) else (dir_s if f_fit.Get(dir_s) else "shapes_prefit")

# Auto-detect layout, boundaries, orientation, and resonances
layout = detect_region_layout(f_fit, inspect_dir, eras_to_load)
reg_cfg = REGION_CONFIGS.get(args.region, REGION_CONFIGS["region2"])

if layout is not None:
    DEFAULT_XMIN = layout["xmin"]
    DEFAULT_XMAX = layout["xmax"]
    BOUNDARY_X   = layout["boundary"]
    sub_left     = layout["left_label"]
    sub_right    = layout["right_label"]
    left_title   = f"#leftarrow {sub_left} [{fmt_energy(DEFAULT_XMIN)} - {fmt_energy(BOUNDARY_X)} GeV]"
    right_title  = f"{sub_right} [{fmt_energy(BOUNDARY_X)} - {fmt_energy(DEFAULT_XMAX)} GeV] #rightarrow"
    left_text_pos = layout["ndc_left"]
    right_text_pos = layout["ndc_right"]
    active_resonances = [(r, *RESONANCE_METADATA.get(r, (r, ROOT.kCyan + 2))) for r in layout["resonances"]]
    print(
        f"[AutoDetect] Channels: {sub_left} [{fmt_energy(DEFAULT_XMIN)} - {fmt_energy(BOUNDARY_X)}] & "
        f"{sub_right} [{fmt_energy(BOUNDARY_X)} - {fmt_energy(DEFAULT_XMAX)}], "
        f"boundary={BOUNDARY_X:.3f}, resonances: {[r[0] for r in active_resonances]}"
    )
else:
    DEFAULT_XMIN = reg_cfg["xmin"]
    DEFAULT_XMAX = reg_cfg["xmax"]
    BOUNDARY_X   = reg_cfg["boundary"]
    sub_left     = reg_cfg["left_label"]
    sub_right    = reg_cfg["right_label"]
    left_title   = reg_cfg["left_title"]
    right_title  = reg_cfg["right_title"]
    left_text_pos = reg_cfg["left_text_pos"]
    right_text_pos = reg_cfg["right_text_pos"]
    active_resonances = reg_cfg["resonances"]

luminosities = {
    "2022": 7.73,
    "2022EE": 26.62,
    "2023": 14.54,
    "2023BPix": 9.68,
}
lumi = sum(luminosities[e] for e in eras_to_load)

# Helper functions to stitch histograms and graphs
def get_hist_safe(f, path):
    h = f.Get(path)
    return h if (h and h.InheritsFrom("TH1")) else None

def get_graph_safe(f, path):
    g = f.Get(path)
    return g if (g and g.InheritsFrom("TGraph")) else None

def stitch_histograms(h1, h2, name="stitched"):
    if not h1 and not h2:
        return None
    if not h1:
        h = h2.Clone(name)
        h.SetDirectory(0)
        return h
    if not h2:
        h = h1.Clone(name)
        h.SetDirectory(0)
        return h
    if h1.GetXaxis().GetXmin() < h2.GetXaxis().GetXmin():
        h_left, h_right = h1, h2
    else:
        h_left, h_right = h2, h1
    nb_l = h_left.GetNbinsX()
    nb_r = h_right.GetNbinsX()
    xmin = h_left.GetXaxis().GetXmin()
    xmax = h_right.GetXaxis().GetXmax()
    h = ROOT.TH1F(name, "", nb_l + nb_r, xmin, xmax)
    h.SetDirectory(0)
    for i in range(1, nb_l + 1):
        h.SetBinContent(i, h_left.GetBinContent(i))
        h.SetBinError(i, h_left.GetBinError(i))
    for i in range(1, nb_r + 1):
        h.SetBinContent(nb_l + i, h_right.GetBinContent(i))
        h.SetBinError(nb_l + i, h_right.GetBinError(i))
    return h

def stitch_graphs(g1, g2, name="stitched_graph"):
    if not g1 or not g2:
        return None
    pts = []
    for g in [g1, g2]:
        for i in range(g.GetN()):
            pts.append((
                g.GetPointX(i),
                g.GetPointY(i),
                g.GetErrorXlow(i),
                g.GetErrorXhigh(i),
                g.GetErrorYlow(i),
                g.GetErrorYhigh(i),
            ))
    pts.sort(key=lambda p: p[0])

    g_out = ROOT.TGraphAsymmErrors()
    g_out.SetName(name)
    for idx, (x, y, exl, exh, eyl, eyh) in enumerate(pts):
        g_out.SetPoint(idx, x, y)
        g_out.SetPointError(idx, exl, exh, eyl, eyh)
    return g_out

# Accumulate shapes across eras
stitched_sb_total = None
stitched_b_total  = None
stitched_b_sb     = None
stitched_dy_b     = None
stitched_dy_sb    = None
stitched_zd_sb    = None
stitched_data     = None

# Resonances dict: res_name -> master histogram
stitched_res_b  = {res[0]: None for res in active_resonances}
stitched_res_sb = {res[0]: None for res in active_resonances}

def find_channel_dir(f_file, fit_dir, suffix):
    d = f_file.Get(fit_dir)
    if not d:
        return None
    for k in d.GetListOfKeys():
        kname = k.GetName()
        if kname.endswith(suffix):
            return kname
    return None

def add_or_set(master, item):
    if item is None:
        return master
    if master is None:
        master = item.Clone(item.GetName() + "_master")
        master.SetDirectory(0)
    else:
        master.Add(item)
    return master

for e in eras_to_load:
    ch_l = (
        find_channel_dir(f_fit, dir_b, f"_{sub_left}_{e}")
        or find_channel_dir(f_fit, dir_s, f"_{sub_left}_{e}")
        or find_channel_dir(f_fit, dir_b, f"ch_{sub_left}_{e}")
        or find_channel_dir(f_fit, dir_s, f"ch_{sub_left}_{e}")
        or f"ch_{sub_left}_{e}"
    )
    ch_r = (
        find_channel_dir(f_fit, dir_b, f"_{sub_right}_{e}")
        or find_channel_dir(f_fit, dir_s, f"_{sub_right}_{e}")
        or find_channel_dir(f_fit, dir_b, f"ch_{sub_right}_{e}")
        or find_channel_dir(f_fit, dir_s, f"ch_{sub_right}_{e}")
        or f"ch_{sub_right}_{e}"
    )

    # Data
    g_d_l = get_graph_safe(f_fit, f"{dir_b}/{ch_l}/data") or get_graph_safe(f_fit, f"{dir_s}/{ch_l}/data")
    g_d_r = get_graph_safe(f_fit, f"{dir_b}/{ch_r}/data") or get_graph_safe(f_fit, f"{dir_s}/{ch_r}/data")
    g_d_era = stitch_graphs(g_d_l, g_d_r, f"data_{e}")

    # S+B shapes
    h_sb_tot_era = stitch_histograms(get_hist_safe(f_fit, f"{dir_s}/{ch_l}/total"), get_hist_safe(f_fit, f"{dir_s}/{ch_r}/total"), f"sb_tot_{e}")
    h_b_sb_era   = stitch_histograms(get_hist_safe(f_fit, f"{dir_s}/{ch_l}/total_background"), get_hist_safe(f_fit, f"{dir_s}/{ch_r}/total_background"), f"b_sb_{e}")
    h_dy_sb_era  = stitch_histograms(get_hist_safe(f_fit, f"{dir_s}/{ch_l}/dy"), get_hist_safe(f_fit, f"{dir_s}/{ch_r}/dy"), f"dy_sb_{e}")
    h_zd_sb_era  = stitch_histograms(get_hist_safe(f_fit, f"{dir_s}/{ch_l}/Zd"), get_hist_safe(f_fit, f"{dir_s}/{ch_r}/Zd"), f"zd_sb_{e}")

    # B-only shapes
    b_tot_proc = "total_background" if args.prefit else "total"
    h_b_tot_era  = stitch_histograms(get_hist_safe(f_fit, f"{dir_b}/{ch_l}/{b_tot_proc}") or get_hist_safe(f_fit, f"{dir_b}/{ch_l}/total"), get_hist_safe(f_fit, f"{dir_b}/{ch_r}/{b_tot_proc}") or get_hist_safe(f_fit, f"{dir_b}/{ch_r}/total"), f"b_tot_{e}")
    h_dy_b_era   = stitch_histograms(get_hist_safe(f_fit, f"{dir_b}/{ch_l}/dy"), get_hist_safe(f_fit, f"{dir_b}/{ch_r}/dy"), f"dy_b_{e}")

    # Resonances
    for res_name, _, _ in active_resonances:
        h_res_b_era  = stitch_histograms(get_hist_safe(f_fit, f"{dir_b}/{ch_l}/{res_name}"), get_hist_safe(f_fit, f"{dir_b}/{ch_r}/{res_name}"), f"{res_name}_b_{e}")
        h_res_sb_era = stitch_histograms(get_hist_safe(f_fit, f"{dir_s}/{ch_l}/{res_name}"), get_hist_safe(f_fit, f"{dir_s}/{ch_r}/{res_name}"), f"{res_name}_sb_{e}")
        stitched_res_b[res_name] = add_or_set(stitched_res_b[res_name], h_res_b_era)
        stitched_res_sb[res_name] = add_or_set(stitched_res_sb[res_name], h_res_sb_era)

    stitched_sb_total = add_or_set(stitched_sb_total, h_sb_tot_era)
    stitched_b_total  = add_or_set(stitched_b_total, h_b_tot_era)
    stitched_b_sb     = add_or_set(stitched_b_sb, h_b_sb_era)
    stitched_dy_b     = add_or_set(stitched_dy_b, h_dy_b_era)
    stitched_dy_sb    = add_or_set(stitched_dy_sb, h_dy_sb_era)
    stitched_zd_sb    = add_or_set(stitched_zd_sb, h_zd_sb_era)

    if stitched_data is None:
        stitched_data = g_d_era.Clone("master_data")
    else:
        for i in range(g_d_era.GetN()):
            x = g_d_era.GetPointX(i)
            y_curr = stitched_data.GetPointY(i)
            y_add  = g_d_era.GetPointY(i)
            y_tot  = y_curr + y_add
            stitched_data.SetPoint(i, x, y_tot)
            stitched_data.SetPointError(i, g_d_era.GetErrorXlow(i), g_d_era.GetErrorXhigh(i), sqrt(y_tot), sqrt(y_tot))

# Convert data to histogram for pulls and chi2
ref_hist = stitched_sb_total if stitched_sb_total is not None else stitched_b_total
if ref_hist is None:
    raise RuntimeError("Neither stitched_sb_total nor stitched_b_total was loaded from fit file!")
nbins = ref_hist.GetNbinsX()
bw = (DEFAULT_XMAX - DEFAULT_XMIN) / float(nbins)
m_min = args.xmin if args.xmin is not None else DEFAULT_XMIN
m_max = args.xmax if args.xmax is not None else DEFAULT_XMAX

# Scale all shapes and data points by bin width so that:
# 1) Y-axis values represent true events per bin ("Events / X.X MeV")
# 2) Histogram integrals represent physical event yields in the legend
all_master_hists = [stitched_sb_total, stitched_b_total, stitched_b_sb, stitched_dy_b,
                    stitched_dy_sb, stitched_zd_sb]
for res_name, _, _ in active_resonances:
    all_master_hists.extend([stitched_res_b[res_name], stitched_res_sb[res_name]])

for h in all_master_hists:
    if h:
        h.Scale(bw)

for i in range(stitched_data.GetN()):
    x = stitched_data.GetPointX(i)
    y = stitched_data.GetPointY(i) * bw
    ey_lo = stitched_data.GetErrorYlow(i) * bw
    ey_hi = stitched_data.GetErrorYhigh(i) * bw
    ex_lo = stitched_data.GetErrorXlow(i)
    ex_hi = stitched_data.GetErrorXhigh(i)
    stitched_data.SetPoint(i, x, y)
    stitched_data.SetPointError(i, ex_lo, ex_hi, ey_lo, ey_hi)

# Read fitted signal parameters
fit_s = f_fit.Get("fit_s")
fit_b = f_fit.Get("fit_b")

active_fit = fit_b if (args.b_only or fit_s is None) else fit_s
target_model = stitched_b_total if (args.b_only or stitched_sb_total is None) else stitched_sb_total

signal_r = 0.0
r_lo, r_hi = 0.0, 0.0
scale_e_val, scale_e_err = 0.0, 0.0

if fit_s and not args.b_only:
    r_var = fit_s.floatParsFinal().find("r")
    if r_var:
        signal_r = r_var.getVal()
        r_lo = abs(r_var.getAsymErrorLo()) if r_var.getAsymErrorLo() != 0 else r_var.getError()
        r_hi = r_var.getAsymErrorHi() if r_var.getAsymErrorHi() != 0 else r_var.getError()

    sc_var = fit_s.floatParsFinal().find("CMS_scale_e")
    if sc_var:
        scale_e_val = sc_var.getVal()
        scale_e_err = sc_var.getError()

# Calculate Chi2
chi2 = 0.0
ndof = 0
for i in range(stitched_data.GetN()):
    x = stitched_data.GetPointX(i)
    if not (m_min <= x <= m_max):
        continue
    y_data = stitched_data.GetPointY(i)
    y_err = stitched_data.GetErrorYhigh(i)
    y_fit = target_model.GetBinContent(i + 1)
    if y_err > 0:
        chi2 += ((y_data - y_fit) / y_err) ** 2
        ndof += 1

n_floating = active_fit.floatParsFinal().getSize() if active_fit else 10
ndof = max(1, ndof - n_floating)
reduced_chi2 = chi2 / ndof

is_logy = True if args.logy is None else args.logy

# Create Canvas
c = ROOT.TCanvas("c", "c", 900, 900)
c.Divide(1, 2)

ROOT.gStyle.SetPadTickX(1)
ROOT.gStyle.SetPadTickY(1)

# Top Pad
c.cd(1)
ROOT.gPad.SetPad(0, 0.28, 1, 1.0)
ROOT.gPad.SetBottomMargin(0.03)
ROOT.gPad.SetTopMargin(0.08)
ROOT.gPad.SetLeftMargin(0.12)
ROOT.gPad.SetRightMargin(0.05)
ROOT.gPad.SetTickx(1)
ROOT.gPad.SetTicky(1)
if is_logy:
    ROOT.gPad.SetLogy(1)

# Axis frame
h_frame = ROOT.TH1F("frame", "", nbins, m_min, m_max)
h_frame.SetDirectory(0)

# Determine y limits
y_max_val = 0.0
for i in range(stitched_data.GetN()):
    x = stitched_data.GetPointX(i)
    if m_min <= x <= m_max:
        y_max_val = max(y_max_val, stitched_data.GetPointY(i) + stitched_data.GetErrorYhigh(i))

if is_logy:
    y_min_val = 10.0 if args.region == "region1" else 1.0
    y_max = y_max_val * (6.0 if args.b_only else 12.0)
else:
    y_min_val = 0.0
    if not args.b_only and stitched_zd_sb and stitched_zd_sb.GetMinimum() < -100:
        y_min_val = min(0.0, stitched_zd_sb.GetMinimum() * 1.3)
    y_max = y_max_val * AUTO_YMAX_FACTOR

h_frame.GetYaxis().SetRangeUser(y_min_val, y_max)
bw_mev = bw * 1000.0
h_frame.GetYaxis().SetTitle(f"Events / {bw_mev:.1f} MeV")
h_frame.GetYaxis().SetTitleSize(0.055)
h_frame.GetYaxis().SetTitleOffset(0.95)
h_frame.GetYaxis().SetLabelSize(0.045)
h_frame.GetXaxis().SetLabelSize(0.0)
h_frame.GetXaxis().SetTitleSize(0.0)
h_frame.Draw()

if not is_logy and y_min_val < 0.0:
    zero_line = ROOT.TLine(m_min, 0, m_max, 0)
    zero_line.SetLineColor(ROOT.kGray + 1)
    zero_line.SetLineStyle(3)
    zero_line.Draw("SAME")

# Formatting and drawing background and component curves
if args.b_only:
    if stitched_dy_b:
        stitched_dy_b.SetLineColor(ROOT.kAzure - 2)
        stitched_dy_b.SetLineWidth(2)
        stitched_dy_b.SetLineStyle(2)
        stitched_dy_b.Draw("HIST SAME")

    for res_name, _, res_color in active_resonances:
        h_res = stitched_res_b[res_name]
        if h_res:
            h_res.SetLineColor(res_color)
            h_res.SetLineWidth(2)
            h_res.SetLineStyle(1)
            h_res.Draw("HIST SAME")

    if stitched_b_total:
        stitched_b_total.SetLineColor(ROOT.kAzure + 1)
        stitched_b_total.SetLineWidth(3)
        stitched_b_total.SetLineStyle(1)
        stitched_b_total.Draw("HIST SAME")
else:
    if stitched_b_total:
        stitched_b_total.SetLineColor(ROOT.kAzure + 1)
        stitched_b_total.SetLineWidth(2)
        stitched_b_total.SetLineStyle(2)
        stitched_b_total.Draw("HIST SAME")

    if stitched_b_sb:
        stitched_b_sb.SetLineColor(ROOT.kRed + 3)
        stitched_b_sb.SetLineWidth(2)
        stitched_b_sb.SetLineStyle(2)
        stitched_b_sb.Draw("HIST SAME")

    if stitched_dy_b:
        stitched_dy_b.SetLineColor(ROOT.kAzure - 2)
        stitched_dy_b.SetLineWidth(2)
        stitched_dy_b.SetLineStyle(3)
        stitched_dy_b.Draw("HIST SAME")

    if stitched_dy_sb:
        stitched_dy_sb.SetLineColor(ROOT.kOrange + 7)
        stitched_dy_sb.SetLineWidth(2)
        stitched_dy_sb.SetLineStyle(4)
        stitched_dy_sb.Draw("HIST SAME")

    for res_name, _, res_color in active_resonances:
        h_res = stitched_res_sb[res_name]
        if h_res:
            h_res.SetLineColor(res_color)
            h_res.SetLineWidth(2)
            h_res.SetLineStyle(1)
            h_res.Draw("HIST SAME")

    stitched_sb_total.SetLineColor(ROOT.kRed + 1)
    stitched_sb_total.SetLineWidth(3)
    stitched_sb_total.SetLineStyle(1)
    stitched_sb_total.Draw("HIST SAME")

    if stitched_zd_sb:# and abs(stitched_zd_sb.Integral()) > 0.1:
        stitched_zd_sb.SetLineColor(ROOT.kMagenta + 2)
        stitched_zd_sb.SetLineWidth(3)
        if stitched_zd_sb.Integral() < -0.1:
            stitched_zd_sb.SetLineStyle(2)
        else:
            stitched_zd_sb.SetLineStyle(1)
        stitched_zd_sb.Draw("HIST SAME")

# Data
stitched_data.SetMarkerStyle(20)
stitched_data.SetMarkerSize(0.8)
stitched_data.SetMarkerColor(ROOT.kBlack)
stitched_data.SetLineColor(ROOT.kBlack)
stitched_data.Draw("P E1 SAME")

# Vertical line at boundary
boundary_y_top = y_max * 0.8 if is_logy else (y_max * 0.95 if y_max > 0 else y_min_val + 1.0)
boundary_line = ROOT.TLine(BOUNDARY_X, y_min_val, BOUNDARY_X, boundary_y_top)
boundary_line.SetLineColor(ROOT.kGray + 2)
boundary_line.SetLineWidth(2)
boundary_line.SetLineStyle(7)
boundary_line.Draw("SAME")

# Boundary text annotations
txt_left = ROOT.TLatex()
txt_left.SetNDC()
txt_left.SetTextFont(62)
txt_left.SetTextSize(0.038)
txt_left.SetTextColor(ROOT.kGray + 3)
txt_left.SetTextAlign(22)
txt_left.DrawLatex(left_text_pos, 0.85, left_title)

txt_right = ROOT.TLatex()
txt_right.SetNDC()
txt_right.SetTextFont(62)
txt_right.SetTextSize(0.038)
txt_right.SetTextColor(ROOT.kGray + 3)
txt_right.SetTextAlign(22)
txt_right.DrawLatex(right_text_pos, 0.85, right_title)

# Legend (positioned by default in the upper right quadrant to avoid overlapping data points)
leg_x1 = args.legend_xmin if args.legend_xmin is not None else 0.50
leg_y1 = args.legend_ymin if args.legend_ymin is not None else 0.40
leg_w  = args.legend_width if args.legend_width is not None else 0.42
leg_h  = args.legend_height if args.legend_height is not None else 0.42

legend = ROOT.TLegend(leg_x1, leg_y1, leg_x1 + leg_w, leg_y1 + leg_h)
legend.SetBorderSize(0)
legend.SetFillStyle(0)
legend.SetTextFont(42)
legend.SetTextSize(args.legend_textsize if args.legend_textsize else 0.030)

legend.AddEntry(stitched_data, "Data", "pe")
if args.b_only:
    legend.AddEntry(stitched_b_total, f"#splitline{{Total B Fit = {stitched_b_total.Integral():.0f}}}{{#chi^{{2}}/ndof = {chi2:.1f}/{ndof} = {reduced_chi2:.2f}}}", "l")
    if stitched_dy_b:
        legend.AddEntry(stitched_dy_b, f"Continuum C^{{0}} (B-only) = {stitched_dy_b.Integral():.0f}", "l")
    for res_name, res_title, _ in active_resonances:
        h_res = stitched_res_b[res_name]
        if h_res and h_res.Integral() > 0.01:
            legend.AddEntry(h_res, f"{res_title} = {h_res.Integral():.0f}", "l")
else:
    legend.AddEntry(stitched_sb_total, f"#splitline{{Total S+B Fit = {stitched_sb_total.Integral():.0f}}}{{#chi^{{2}}/ndof = {chi2:.1f}/{ndof} = {reduced_chi2:.2f}}}", "l")
    if stitched_b_sb:
        legend.AddEntry(stitched_b_sb, f"B component (S+B) = {stitched_b_sb.Integral():.0f}", "l")
    if stitched_b_total:
        legend.AddEntry(stitched_b_total, f"Total B (B-only) = {stitched_b_total.Integral():.0f}", "l")
    if stitched_dy_b:
        legend.AddEntry(stitched_dy_b, f"Continuum C^{{0}} (B-only) = {stitched_dy_b.Integral():.0f}", "l")
    if stitched_dy_sb:
        legend.AddEntry(stitched_dy_sb, f"Continuum C^{{0}} (S+B) = {stitched_dy_sb.Integral():.0f}", "l")
    for res_name, res_title, _ in active_resonances:
        h_res = stitched_res_sb[res_name]
        if h_res and h_res.Integral() > 0.01:
            legend.AddEntry(h_res, f"{res_title} = {h_res.Integral():.0f}", "l")
    if fit_s and not args.b_only:
        sig_int_str = f" = {stitched_zd_sb.Integral():.0f}" if (stitched_zd_sb and abs(stitched_zd_sb.Integral()) > 0.1) else ""
        sig_label = f"#splitline{{Signal M={mass_string} GeV{sig_int_str}}}{{r = {signal_r:.2f}^{{+{r_hi:.2f}}}_{{-{r_lo:.2f}}}, #delta_{{scale}}={scale_e_val:+.2f}}}"
        if stitched_zd_sb:
            legend.AddEntry(stitched_zd_sb, sig_label, "l")
        else:
            sig_dummy = ROOT.TLine()
            sig_dummy.SetLineColor(ROOT.kMagenta + 2)
            sig_dummy.SetLineWidth(3)
            legend.AddEntry(sig_dummy, sig_label, "l")

legend.Draw()

# CMS Headings
latex_cms = ROOT.TLatex()
latex_cms.SetNDC()
latex_cms.SetTextFont(61)
latex_cms.SetTextSize(0.06)
latex_cms.DrawLatex(0.12, 0.93, "CMS")

latex_prelim = ROOT.TLatex()
latex_prelim.SetNDC()
latex_prelim.SetTextFont(52)
latex_prelim.SetTextSize(0.045)
latex_prelim.DrawLatex(0.22, 0.93, "Preliminary")

latex_era = ROOT.TLatex()
latex_era.SetNDC()
latex_era.SetTextFont(42)
latex_era.SetTextSize(0.045)
latex_era.SetTextAlign(31)
era_str = "Full Run 3" if args.era == "allYears" else args.era
latex_era.DrawLatex(0.95, 0.93, f"          {lumi:.2f} fb^{{-1}} (13.6 TeV)")

# Bottom Pad: Pulls
c.cd(2)
ROOT.gPad.SetPad(0, 0.0, 1, 0.28)
ROOT.gPad.SetBottomMargin(0.32)
ROOT.gPad.SetTopMargin(0.03)
ROOT.gPad.SetLeftMargin(0.12)
ROOT.gPad.SetRightMargin(0.05)
ROOT.gPad.SetTickx(1)
ROOT.gPad.SetTicky(1)

if args.b_only:
    pulls_b = ROOT.TGraphAsymmErrors()
    for i in range(stitched_data.GetN()):
        x = stitched_data.GetPointX(i)
        if not (m_min <= x <= m_max):
            continue
        y_data = stitched_data.GetPointY(i)
        y_err = stitched_data.GetErrorYhigh(i)
        y_b = stitched_b_total.GetBinContent(i + 1) if stitched_b_total else 0.0
        pull_b = (y_data - y_b) / y_err if y_err > 0 else 0.0

        idx = pulls_b.GetN()
        pulls_b.SetPoint(idx, x, pull_b)
        pulls_b.SetPointError(idx, 0, 0, 1, 1)

    pulls_b.SetMarkerStyle(20)
    pulls_b.SetMarkerSize(0.6)
    pulls_b.SetMarkerColor(ROOT.kAzure + 1)
    pulls_b.SetLineColor(ROOT.kAzure + 1)

    pulls_b.GetXaxis().SetLimits(m_min, m_max)
    pulls_b.GetXaxis().SetTitle("m_{ee} [GeV]")
    pulls_b.GetXaxis().SetLabelSize(0.11)
    pulls_b.GetXaxis().SetTitleSize(0.13)
    pulls_b.GetXaxis().SetTitleOffset(0.95)
    pulls_b.GetYaxis().SetTitle("Pulls")
    pulls_b.GetYaxis().SetLabelSize(0.10)
    pulls_b.GetYaxis().SetTitleSize(0.13)
    pulls_b.GetYaxis().SetTitleOffset(0.35)
    pulls_b.GetYaxis().SetRangeUser(PULL_YMIN, PULL_YMAX)
    pulls_b.GetYaxis().SetNdivisions(505)

    pulls_b.Draw("AP E1")

    line0 = ROOT.TLine(m_min, 0, m_max, 0)
    line0.SetLineColor(ROOT.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("SAME")

    for y_band in [-2.0, 2.0]:
        line_b = ROOT.TLine(m_min, y_band, m_max, y_band)
        line_b.SetLineColor(ROOT.kGray + 1)
        line_b.SetLineStyle(3)
        line_b.Draw("SAME")

    pull_bound = ROOT.TLine(BOUNDARY_X, PULL_YMIN, BOUNDARY_X, PULL_YMAX)
    pull_bound.SetLineColor(ROOT.kGray + 2)
    pull_bound.SetLineWidth(2)
    pull_bound.SetLineStyle(7)
    pull_bound.Draw("SAME")

    leg_p = ROOT.TLegend(0.15, 0.76, 0.35, 0.94)
    leg_p.SetBorderSize(0)
    leg_p.SetFillStyle(0)
    leg_p.SetTextFont(42)
    leg_p.SetTextSize(0.08)
    leg_p.AddEntry(pulls_b, "B-only", "pe")
    leg_p.Draw()
else:
    pulls_sb = ROOT.TGraphAsymmErrors()
    pulls_b  = ROOT.TGraphAsymmErrors()

    dx = bw * 0.15

    for i in range(stitched_data.GetN()):
        x = stitched_data.GetPointX(i)
        if not (m_min <= x <= m_max):
            continue
        y_data = stitched_data.GetPointY(i)
        y_err = stitched_data.GetErrorYhigh(i)
        y_sb = stitched_sb_total.GetBinContent(i + 1)
        y_b  = stitched_b_total.GetBinContent(i + 1) if stitched_b_total else y_sb

        pull_sb = (y_data - y_sb) / y_err if y_err > 0 else 0.0
        pull_b  = (y_data - y_b)  / y_err if y_err > 0 else 0.0

        idx = pulls_sb.GetN()
        pulls_sb.SetPoint(idx, x + dx, pull_sb)
        pulls_sb.SetPointError(idx, 0, 0, 1, 1)

        pulls_b.SetPoint(idx, x - dx, pull_b)
        pulls_b.SetPointError(idx, 0, 0, 1, 1)

    pulls_sb.SetMarkerStyle(20)
    pulls_sb.SetMarkerSize(0.6)
    pulls_sb.SetMarkerColor(ROOT.kRed + 1)
    pulls_sb.SetLineColor(ROOT.kRed + 1)

    pulls_b.SetMarkerStyle(24)
    pulls_b.SetMarkerSize(0.6)
    pulls_b.SetMarkerColor(ROOT.kAzure + 1)
    pulls_b.SetLineColor(ROOT.kAzure + 1)

    pulls_sb.GetXaxis().SetLimits(m_min, m_max)
    pulls_sb.GetXaxis().SetTitle("m_{ee} [GeV]")
    pulls_sb.GetXaxis().SetLabelSize(0.11)
    pulls_sb.GetXaxis().SetTitleSize(0.13)
    pulls_sb.GetXaxis().SetTitleOffset(0.95)
    pulls_sb.GetYaxis().SetTitle("Pulls")
    pulls_sb.GetYaxis().SetLabelSize(0.10)
    pulls_sb.GetYaxis().SetTitleSize(0.13)
    pulls_sb.GetYaxis().SetTitleOffset(0.35)
    pulls_sb.GetYaxis().SetRangeUser(PULL_YMIN, PULL_YMAX)
    pulls_sb.GetYaxis().SetNdivisions(505)

    pulls_sb.Draw("AP E1")
    pulls_b.Draw("P E1 SAME")

    # Reference guide lines
    line0 = ROOT.TLine(m_min, 0, m_max, 0)
    line0.SetLineColor(ROOT.kGray + 2)
    line0.SetLineStyle(2)
    line0.Draw("SAME")

    for y_band in [-2.0, 2.0]:
        line_b = ROOT.TLine(m_min, y_band, m_max, y_band)
        line_b.SetLineColor(ROOT.kGray + 1)
        line_b.SetLineStyle(3)
        line_b.Draw("SAME")

    # Boundary line in pulls pad
    pull_bound = ROOT.TLine(BOUNDARY_X, PULL_YMIN, BOUNDARY_X, PULL_YMAX)
    pull_bound.SetLineColor(ROOT.kGray + 2)
    pull_bound.SetLineWidth(2)
    pull_bound.SetLineStyle(7)
    pull_bound.Draw("SAME")

    # Pull legend
    leg_p = ROOT.TLegend(0.15, 0.76, 0.35, 0.94)
    leg_p.SetNColumns(2)
    leg_p.SetBorderSize(0)
    leg_p.SetFillStyle(0)
    leg_p.SetTextFont(42)
    leg_p.SetTextSize(0.08)
    leg_p.AddEntry(pulls_sb, "S+B", "pe")
    leg_p.AddEntry(pulls_b, "B-only", "pe")
    leg_p.Draw()

# Save
out_dir = args.output_folder
os.makedirs(out_dir, exist_ok=True)
tag_str = f"_{args.tag}" if args.tag else ""

if args.prefit:
    base_name = f"split_regions_prefit_M{mass_string}_{args.era}{tag_str}"
elif args.b_only and ("bkgonly" not in out_dir) and (not out_dir.rstrip("/").endswith("/b")):
    base_name = f"split_regions_fit_bkgonly_M{mass_string}_{args.era}{tag_str}"
else:
    base_name = f"split_regions_fit_M{mass_string}_{args.era}{tag_str}"

filenames = [base_name]

for ext in ['png', 'pdf']:
    for fname in filenames:
        out_file = os.path.join(out_dir, f"{fname}.{ext}")
        c.SaveAs(out_file)

print(f"[OK] Saved joined fit plot to {out_dir}/{base_name}.png")
os._exit(0)
