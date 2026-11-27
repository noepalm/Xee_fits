import ROOT
import numpy as np
import matplotlib.pyplot as plt
import os
import mplhep as hep
import argparse
import pickle

plt.style.use(hep.style.CMS)

def split_contiguous_segments(masses, values_dict, max_step=0.15):
    """
    Given a sorted 1D array of masses and a dict of corresponding arrays,
    splits into contiguous segments where masses[i] - masses[i-1] <= max_step.
    Returns a list of dicts with 'masses' and the sliced arrays.
    """
    if len(masses) == 0:
        return []
    segments = []
    start_idx = 0
    for i in range(1, len(masses)):
        if masses[i] - masses[i-1] > max_step:
            seg = {'masses': masses[start_idx:i]}
            for k, arr in values_dict.items():
                seg[k] = arr[start_idx:i]
            segments.append(seg)
            start_idx = i
    seg = {'masses': masses[start_idx:]}
    for k, arr in values_dict.items():
        seg[k] = arr[start_idx:]
    segments.append(seg)
    return segments

parser = argparse.ArgumentParser(description="Plot comparison of limits across different folders/configurations.")
parser.add_argument('-i', '--input_folders', type=str, nargs='+', required=True, help='Input folders containing limits_results.pkl to compare')
parser.add_argument('-f', '--fit_tags', type=str, nargs='*', default=[], help='Fit tags to identify input files')
parser.add_argument('-l', '--labels', type=str, nargs='*', default=[], help='Labels for legend (defaults to folder tag/category)')
parser.add_argument('-o', '--output_folder', type=str, default='plots', help='Output folder')
parser.add_argument('-r', '--region', type=str, nargs='+', default=['region1'], choices=["region0", "region1", "region2"], help='Mass region(s) (for labeling purposes)')
parser.add_argument('-m', '--mu', action="store_true", help="Plot limits on mu rather than model-independent ones")
parser.add_argument('-u', '--unblind', action="store_true", help="Plot observed limits in addition to expected limits")
parser.add_argument('--all_branches', action="store_true", help="Plot all available limit branches (mu, indep, eps2, indep_accept)")
parser.add_argument('--max_step', type=float, default=0.15, help='Maximum step size between mass points before splitting into separate segments (default: 0.15 GeV)')
parser.add_argument('--mass_min', type=float, default=None, help='Minimum mass to plot')
parser.add_argument('--mass_max', type=float, default=None, help='Maximum mass to plot')
parser.add_argument('--lumi', type=str, default=None, help='Luminosity for CMS label in fb^-1 (default: 58.6 if not projecting)')
parser.add_argument('--rescale_full', action='store_true', help='Rescale all limits to full luminosity (projection from 6.68 fb^-1 to 58.6 fb^-1)')
parser.add_argument('--rescale_muon_lumi', action='store_true', help='Rescale all limits to muon luminosity')
parser.add_argument('--overlap', action="store_true", help="Load combined region file (limits_results_region0_region1_...) instead of separate files")
parser.add_argument('--ratio', action='store_true', help='Add a bottom pad with the ratio of the first two limits')
parser.add_argument('--ratio_observed_only', action='store_true', help='Only plot observed limits in the ratio pad')
parser.add_argument('--ratio_ylim', type=float, nargs='+', default=None, help='Y-axis limits for ratio pad (e.g. -3 3 or 0 3)')
parser.add_argument('--ymin', type=float, nargs='+', default=None, help='Lower y-axis limit(s) for main pad (single value for all plots, or per-branch)')
parser.add_argument('--ymax', type=float, nargs='+', default=None, help='Upper y-axis limit(s) for main pad (single value for all plots, or per-branch)')
parser.add_argument('--ylim', type=float, nargs=2, default=None, metavar=('YMIN', 'YMAX'), help='Y-axis limits (ymin ymax) for main pad')
parser.add_argument('--tag', type=str, default='', help='Tag to append to output folder name / filename')

args = parser.parse_args()
tag = f"_{args.tag}" if args.tag else ""
fit_tags = args.fit_tags
labels = args.labels
regions = args.region if isinstance(args.region, list) else [args.region]
base_folder = "/eos/home-n/npalmeri/www/DiElectron/sensitivity"

def resolve_pkl_path(folder, region_name, fit_tag=""):
    tag_clean = "" if (fit_tag is None or str(fit_tag).strip().lower() in ["none", "nominal", "null", ""]) else str(fit_tag).strip()
    tag_label = "" if tag_clean == "" else f"_{tag_clean}"
    base_dir = folder if os.path.isabs(folder) else os.path.join(base_folder, folder)
    
    # Check both naming conventions:
    # 1. limits_results{tag}_{region}.pkl (plot_limits_result.py format)
    # 2. limits_results_{region}{tag}.pkl (legacy format)
    cand1 = os.path.join(base_dir, f"limits_results{tag_label}_{region_name}.pkl")
    cand2 = os.path.join(base_dir, f"limits_results_{region_name}{tag_label}.pkl")
    if os.path.exists(cand1):
        return cand1
    if os.path.exists(cand2):
        return cand2
    return cand1

# PROCESSING INPUT FILE TAGS
if len(fit_tags) > 0 and len(fit_tags) != len(args.input_folders):
    raise ValueError("If fit_tags are provided, their number must match the number of input_folders (use '' for no tag)")

if len(fit_tags) == 0:
    fit_tags = [''] * len(args.input_folders)
else:
    fit_tags = ["" if str(t).strip().lower() in ["none", "nominal", "null", ""] else str(t).strip() for t in fit_tags]

# PROCESSING LEGEND LABELS
label_map = {
    "inclusive": "Inclusive",
    "etaCombination": "$\eta$ combination",
    "dRCombination": "$\Delta R$ combination",
}

if len(labels) > 0 and len(labels) != len(args.input_folders):
    raise ValueError("If labels are provided, their number must match the number of input_folders")

if len(labels) == 0:
    basenames = [os.path.basename(os.path.normpath(folder)) for folder in args.input_folders]
    if len(set(basenames)) == len(basenames):
        labels = basenames
    else:
        # Fall back to first differentiating path component (e.g. folder tag)
        labels = [folder.strip('/').split('/')[0] for folder in args.input_folders]

labels = [label_map.get(label, label) for label in labels]

# If multiple regions are requested, first try to use the combined file for all inputs.
if len(regions) > 1:
    combined_region = "_".join(regions)
    combined_exists_for_all = True
    for folder, fit_tag in zip(args.input_folders, fit_tags):
        combined_path = resolve_pkl_path(folder, combined_region, fit_tag)
        if not os.path.exists(combined_path):
            combined_exists_for_all = False
            break

    use_combined = args.overlap or combined_exists_for_all

    if use_combined:
        input_folders = args.input_folders
        regions_expanded = [combined_region] * len(input_folders)
        if args.overlap and not combined_exists_for_all:
            print("WARNING: --overlap requested but at least one combined file is missing.")
            print("Falling back to per-region files.")
            use_combined = False

    if not use_combined:
        # Fallback behavior: plot each region separately on the same canvas.
        labels = [f"{label} ({region})" for label in labels for region in regions]
        input_folders = [folder for folder in args.input_folders for _ in regions]
        fit_tags = [fit_tag for fit_tag in fit_tags for _ in regions]
        regions_expanded = [region for _ in args.input_folders for region in regions]
else:
    input_folders = args.input_folders
    regions_expanded = regions * len(input_folders)

if args.ratio and len(input_folders) != 2:
    raise ValueError('--ratio requires exactly two input curves after region expansion')

outfolder = args.output_folder
if not os.path.isabs(outfolder):
    outfolder = os.path.join(base_folder, outfolder)
os.makedirs(outfolder, exist_ok=True)

# Create output filename based on regions
region_suffix = "_".join(args.region) if len(args.region) > 1 else args.region[0]
overlap_suffix = "_overlap" if args.overlap else ""

# Configure branch specifications
if args.all_branches:
    branch_specs = [
        (
            "expected_50",
            r"$\mu$",
            "mu",
        ),
        (
            "expected_50_indep",
            r"$\sigma(pp \to X)\ \mathcal{B}(X \to ee)\ \mathcal{A}$ [pb]",
            "indep",
        ),
        (
            "expected_50_eps2",
            r"$\epsilon^2$",
            "eps2",
        ),
        (
            "expected_50_indep_accept",
            r"$\sigma(pp \to X) \cdot \mathrm{BR}(X \to ee) \cdot A \cdot \epsilon$ [pb]",
            "indep_accept",
        ),
    ]
elif args.mu:
    branch_specs = [
        (
            "expected_50",
            r"$\mu$",
            "mu",
        ),
    ]
else:
    branch_specs = [
        (
            "expected_50_indep",
            r"$\sigma(pp \to X)\ \mathcal{B}(X \to ee)\ \mathcal{A}$ [pb]",
            "indep",
        ),
    ]

for branch_idx, (branch, y_label, branch_suffix) in enumerate(branch_specs):
    fig_width = 15 if len(regions) > 1 else 10
    fig_height = 13.5 if args.ratio else 10
    if args.ratio:
        fig, (ax, ratio_ax) = plt.subplots(
            2,
            1,
            figsize=(fig_width, fig_height),
            sharex=True,
            gridspec_kw={'height_ratios': [3, 1], 'hspace': 0.05},
        )
    else:
        fig, ax = plt.subplots(figsize=(fig_width, fig_height))

    # Build keys matching the current branch variant
    branch_low = branch.replace("expected_50", "expected_16", 1)
    branch_high = branch.replace("expected_50", "expected_84", 1)
    branch_obs = branch.replace("expected_50", "observed", 1)

    curve_data = []

    for fit_tag, folder, label, region in zip(fit_tags, input_folders, labels, regions_expanded):
        pkl_path = resolve_pkl_path(folder, region, fit_tag)
        if not os.path.exists(pkl_path):
            raise FileNotFoundError(f"Input file not found: {pkl_path}")

        with open(pkl_path, 'rb') as f:
            r_values = pickle.load(f)

        sorted_keys = []
        for k in r_values.keys():
            try:
                val_k = float(k)
                if args.mass_min is not None and val_k < args.mass_min:
                    continue
                if args.mass_max is not None and val_k > args.mass_max:
                    continue
                sorted_keys.append(k)
            except (ValueError, TypeError):
                continue
        sorted_keys = sorted(sorted_keys, key=float)

        masses_list = []
        expected_50_list = []
        expected_16_list = []
        expected_84_list = []
        observed_list = []

        for mass in sorted_keys:
            pt = r_values[mass]
            if branch not in pt or branch_low not in pt or branch_high not in pt:
                continue
            try:
                v50 = float(pt[branch])
                v16 = float(pt[branch_low])
                v84 = float(pt[branch_high])
            except (ValueError, TypeError):
                continue

            v_obs = np.nan
            if branch_obs in pt and pt[branch_obs] is not None:
                try:
                    temp_obs = float(pt[branch_obs])
                    if temp_obs > 0:
                        v_obs = temp_obs
                except (ValueError, TypeError):
                    pass

            masses_list.append(float(mass))
            expected_50_list.append(v50)
            expected_16_list.append(v16)
            expected_84_list.append(v84)
            observed_list.append(v_obs)

        masses = np.array(masses_list)
        expected_50 = np.array(expected_50_list)
        expected_16 = np.array(expected_16_list)
        expected_84 = np.array(expected_84_list)
        observed = np.array(observed_list)

        if args.rescale_full:
            lumi_rescale_factor = np.sqrt(58.6 / 6.68)
            expected_50 /= lumi_rescale_factor
            expected_16 /= lumi_rescale_factor
            expected_84 /= lumi_rescale_factor
            observed /= lumi_rescale_factor
        if args.rescale_muon_lumi:
            muon_scale = np.sqrt(175 / 58.6)
            expected_50 /= muon_scale
            expected_16 /= muon_scale
            expected_84 /= muon_scale
            observed /= muon_scale

        curve_data.append(
            {
                'label': label,
                'masses': masses,
                'expected_50': expected_50,
                'expected_16': expected_16,
                'expected_84': expected_84,
                'observed': observed,
            }
        )

    # Determine widest x-axis range across all valid curves
    all_masses_combined = np.concatenate([c['masses'] for c in curve_data if len(c['masses']) > 0])
    if len(all_masses_combined) > 0:
        min_mass = np.min(all_masses_combined)
        max_mass = np.max(all_masses_combined)
        pad = 0.02 * (max_mass - min_mass) if max_mass > min_mass else 0.1
        ax.set_xlim(min_mass - pad, max_mass + pad)

    colors = plt.rcParams['axes.prop_cycle'].by_key()['color']

    for curve_idx, curve in enumerate(curve_data):
        color = colors[curve_idx % len(colors)]
        masses = curve['masses']
        if len(masses) == 0:
            continue

        vals = {
            'expected_50': curve['expected_50'],
            'expected_16': curve['expected_16'],
            'expected_84': curve['expected_84'],
            'observed': curve['observed'],
        }
        segments = split_contiguous_segments(masses, vals, max_step=args.max_step)

        label = curve['label']
        obs_label = f"{label} observed" if args.unblind else None
        exp_label = f"{label} expected (1$\sigma$)" if args.unblind else label

        for seg_idx, seg in enumerate(segments):
            m_seg = seg['masses']
            e50_seg = seg['expected_50']
            e16_seg = seg['expected_16']
            e84_seg = seg['expected_84']
            obs_seg = seg['observed']

            # 68% expected band (only if segment has at least 2 points to form a polygon)
            if len(m_seg) > 1:
                ax.fill_between(
                    m_seg,
                    e16_seg,
                    e84_seg,
                    alpha=0.22,
                    color=color,
                    linewidth=0,
                    zorder=3,
                )

            # Expected median curve
            if args.unblind:
                ax.plot(
                    m_seg,
                    e50_seg,
                    linestyle='--',
                    color=color,
                    label=exp_label if seg_idx == 0 else None,
                    zorder=5,
                )
            else:
                ax.plot(
                    m_seg,
                    e50_seg,
                    linestyle='-',
                    marker='o',
                    markersize=4,
                    color=color,
                    label=exp_label if seg_idx == 0 else None,
                    zorder=5,
                )

            # Observed limits (solid markers and line, consistent with plot_limits_result.py)
            if args.unblind:
                valid_obs = ~np.isnan(obs_seg) & (obs_seg > 0)
                if np.any(valid_obs):
                    ax.plot(
                        m_seg,
                        obs_seg,
                        linestyle='-',
                        marker='o',
                        markersize=5,
                        color=color,
                        label=obs_label if seg_idx == 0 else None,
                        zorder=10,
                    )

    if args.rescale_full:
        ax.set_title("(rescaled to full luminosity)", pad=40)

    if args.ratio:
        first_curve = curve_data[0]
        second_curve = curve_data[1]

        first_map = {round(float(mass), 4): idx for idx, mass in enumerate(first_curve['masses'])}
        second_map = {round(float(mass), 4): idx for idx, mass in enumerate(second_curve['masses'])}
        common_masses = sorted(set(first_map) & set(second_map))

        if len(common_masses) == 0:
            raise ValueError('No common mass points found for ratio plot')

        common_masses = np.array(common_masses)

        # Plot expected ratio only if not requested to plot observed only
        if not args.ratio_observed_only:
            ratio_50 = np.array([
                first_curve['expected_50'][first_map[mass]] / second_curve['expected_50'][second_map[mass]]
                for mass in common_masses
            ])

            ratio_vals = {'ratio_50': ratio_50}
            ratio_segs = split_contiguous_segments(common_masses, ratio_vals, max_step=args.max_step)
            for s_idx, r_seg in enumerate(ratio_segs):
                ratio_ax.plot(
                    r_seg['masses'],
                    r_seg['ratio_50'],
                    color='black',
                    marker='o',
                    markersize=4,
                    linestyle='--',
                    label=f"{first_curve['label']} / {second_curve['label']} (Exp)" if (s_idx == 0 and args.unblind) else (f"{first_curve['label']} / {second_curve['label']}" if s_idx == 0 else None),
                )

        if args.unblind:
            obs_common = []
            ratio_obs_list = []
            for m in common_masses:
                o1 = first_curve['observed'][first_map[m]]
                o2 = second_curve['observed'][second_map[m]]
                if not np.isnan(o1) and not np.isnan(o2) and o1 > 0 and o2 > 0:
                    obs_common.append(m)
                    ratio_obs_list.append(o1 / o2)

            if len(obs_common) > 0:
                obs_common = np.array(obs_common)
                obs_ratio_segs = split_contiguous_segments(obs_common, {'ratio_obs': np.array(ratio_obs_list)}, max_step=args.max_step)
                for s_idx, r_seg in enumerate(obs_ratio_segs):
                    ratio_ax.plot(
                        r_seg['masses'],
                        r_seg['ratio_obs'],
                        color='black',
                        marker='o',
                        markersize=5,
                        linestyle='-',
                        label=f"{first_curve['label']} / {second_curve['label']} (Obs)" if (s_idx == 0 and not args.ratio_observed_only) else (f"{first_curve['label']} / {second_curve['label']}" if s_idx == 0 else None),
                    )

        ratio_ax.axhline(1.0, color='gray', linestyle='--', linewidth=1)
        ratio_ax.set_ylabel('Ratio')
        ratio_ax.legend(loc='best')
        ratio_ax.set_xlabel(r"$m_X$ [GeV]")
        ratio_ax.set_xlim(ax.get_xlim())

        if args.ratio_ylim is not None:
            if len(args.ratio_ylim) == 1:
                val = abs(args.ratio_ylim[0])
                ratio_ax.set_ylim(-val, val)
            elif len(args.ratio_ylim) >= 2:
                ratio_ax.set_ylim(args.ratio_ylim[0], args.ratio_ylim[1])

    ax.set_yscale('log')
    ax.set_ylabel(y_label)

    # Apply optional main-pad y-axis limits
    y_lo = None
    y_hi = None
    if args.ylim is not None:
        y_lo, y_hi = args.ylim[0], args.ylim[1]
    if args.ymin is not None:
        y_lo = args.ymin[0] if len(args.ymin) == 1 else (args.ymin[branch_idx] if branch_idx < len(args.ymin) else None)
    if args.ymax is not None:
        y_hi = args.ymax[0] if len(args.ymax) == 1 else (args.ymax[branch_idx] if branch_idx < len(args.ymax) else None)
    if y_lo is not None or y_hi is not None:
        ax.set_ylim(bottom=y_lo, top=y_hi)

    lumi_val = args.lumi
    if lumi_val is None:
        if args.rescale_full:
            lumi_val = 6.68
        else:
            lumi_val = 58.6
    else:
        try:
            lumi_val = float(lumi_val)
        except ValueError:
            pass

    label_kwargs = {
        "loc": 0,
        "ax": ax,
        "com": 13.6,
        "data": args.unblind or np.any(["data" in folder for folder in input_folders]),
        "lumi": lumi_val,
    }
    if any("allYears" in folder for folder in input_folders):
        label_kwargs["year"] = "2022+2023"

    hep.cms.label("Preliminary", **label_kwargs)
    ax.legend(loc='best')

    if not args.ratio:
        ax.set_xlabel(r"$m_X$ [GeV]")

    for ext in ['png', 'pdf']:
        out_filepath = os.path.join(outfolder, f'limits_comparison_{branch_suffix}_{region_suffix}{overlap_suffix}{tag}.{ext}')
        fig.savefig(out_filepath)
        print(f"Saved: {out_filepath}")
    plt.close(fig)