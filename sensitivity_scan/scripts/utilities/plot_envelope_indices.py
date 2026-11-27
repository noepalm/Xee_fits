import ROOT
import matplotlib.pyplot as plt
import argparse
from pathlib import Path
import glob
import mplhep as hep

hep.style.use("CMS")

region_ranges = {
    "region0": {"min": 0.3, "min_limit": 0.5, "max": 2.4, "max_limit": 2.2},
    # "region1": {"min": 1.6, "min_limit": 1.8, "max": 5.3, "max_limit": 4.9},
    # "region2": {"min": 4.5, "min_limit": 4.9, "max": 10.5, "max_limit": 10},
    "region1": {"min": 2.0, "min_limit": 2.2, "max": 7.0, "max_limit": 6.5},
    # "region2": {"min": 6.0, "min_limit": 5.5, "max": 15.0, "max_limit": 14.5},
    "region2": {"min": 6.0, "min_limit": 5.5, "max": 12.0, "max_limit": 11.0}, 
}

template = "cards/260327/cards_{region}_data_envelope_withScaleSyst_withMeanNuisance_IDSF_triggerSF_finerBinning_tighterCuts_biasTests_bySubera_binned/ee"
parser = argparse.ArgumentParser(description='Plot envelope indices from ROOT files.')
parser.add_argument("--input_folder_template", "-i", default=template, help='Template for input folder, e.g., output_{era}')
parser.add_argument("--output_dir", '-o', default='plots', help='Directory to save the output')
parser.add_argument("--regions", nargs='+', default=["region0", "region1", "region2"], help='Regions to plot, e.g., region0 region1 region2')
parser.add_argument("--eras", nargs='+', default=["2022", "2022EE", "2023", "2023BPix"], help='Eras to plot')
parser.add_argument("--y_offset", type=float, default=0.03, help="Small vertical offset per era to make overlapping points and lines visible (default: 0.03)")

args = parser.parse_args()

regions = args.regions
eras = args.eras

# Era styling matching CMS conventions and distinguishing overlapping points
ERA_STYLES = {
    "2022":     {"color": "#3f90da", "marker": "o", "markersize": 6,   "linestyle": "-",  "alpha": 0.85},
    "2022EE":   {"color": "#ffa90e", "marker": "s", "markersize": 5,   "linestyle": "--", "alpha": 0.85},
    "2023":     {"color": "#bd1f01", "marker": "^", "markersize": 5.5, "linestyle": "-.", "alpha": 0.85},
    "2023BPix": {"color": "#832db6", "marker": "D", "markersize": 4.5, "linestyle": ":",  "alpha": 0.85},
}
DEFAULT_MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
DEFAULT_LINESTYLES = ["-", "--", "-.", ":"]

results = {}

#1. fetch pdf_index result for each era and each region
for region in regions:
    # fetch all subfolders in input_folder
    input_folder = args.input_folder_template.format(region=region)
    subfolders = glob.glob(input_folder + "/*/")
    # extract mass value from folder (folder name already is a float)
    for subfolder in subfolders:
        # if folder name is not a float number, skip
        if not subfolder.split("/")[-2].replace(".", "", 1).isdigit():
            print("Skipping folder: ", subfolder)
            continue
        mass = float(subfolder.split("/")[-2])
        if mass < region_ranges[region]["max_limit"] and mass > region_ranges[region]["min_limit"]:
            for era in eras:
                filename = f"{subfolder}/higgsCombine_inclusive_{era}_SB.MultiDimFit.mH120.root"
                file = ROOT.TFile.Open(filename)
                if not file or file.IsZombie():
                    continue
                tree = file.Get("limit")
                if not tree:
                    file.Close()
                    continue
                tree.GetEntry(0)
                index = getattr(tree, f"CMS_EXO25020_bkgEnvelopeIdx_{era}", None)
                if index is None:
                    # try old name
                    index = getattr(tree, f"pdf_index_{era}_envelope", None)
                if era not in results:
                    results[era] = {}
                results[era][mass] = index
                file.Close()

# 2. plot all results overlapped (by era)
fig, ax = plt.subplots(figsize=(12, 6))

# Horizontal guide lines for discrete indices
ax.axhline(0, color="gray", linestyle=":", linewidth=0.8, alpha=0.4, zorder=0)
ax.axhline(1, color="gray", linestyle=":", linewidth=0.8, alpha=0.4, zorder=0)

n_eras = len(eras)
for i, era in enumerate(eras):
    if era not in results or not results[era]:
        continue

    style = ERA_STYLES.get(era, {
        "color": None,
        "marker": DEFAULT_MARKERS[i % len(DEFAULT_MARKERS)],
        "markersize": 5,
        "linestyle": DEFAULT_LINESTYLES[i % len(DEFAULT_LINESTYLES)],
        "alpha": 0.85,
    })

    # Slight vertical offset per era so overlapping points and lines don't obscure each other
    offset = (i - (n_eras - 1) / 2.0) * args.y_offset if n_eras > 1 else 0.0

    masses = sorted(results[era].keys())
    valid_masses = [m for m in masses if results[era][m] is not None]
    indices = [results[era][m] + offset for m in valid_masses]

    ax.plot(
        valid_masses,
        indices,
        label=era,
        color=style.get("color"),
        marker=style.get("marker", "o"),
        markersize=style.get("markersize", 5),
        linestyle=style.get("linestyle", "-"),
        linewidth=1.2,
        alpha=style.get("alpha", 0.85),
    )

# add vertical lines at region boundaries
for region in regions:
    ax.axvline(region_ranges[region]["min_limit"], color='gray', linestyle='--', alpha=0.5)
    ax.axvline(region_ranges[region]["max_limit"], color='gray', linestyle='--', alpha=0.5)

ax.set_xlabel(r"$m_X\ [\mathrm{GeV}]$")
ax.set_ylabel("PDF Index")

# indices are either 0 (chebyshev), 1 (bernstein) or 2 (polyexp); change y-axis labels accordingly
# ax.set_yticks([0, 1, 2])
# ax.set_yticklabels(["Chebyshev", "Bernstein", "PolyExp"])
ax.set_yticks([0, 1])
# ax.set_yticklabels(["Bern.", "Cheb."])
ax.set_yticklabels(["Cheb.", "Logpoly"])
# angle them slightly
plt.setp(ax.get_yticklabels(), rotation=45, ha="right", rotation_mode="anchor")
ax.set_ylim(-0.3, 1.3)

ax.legend()
ax.grid(True)

hep.cms.label(loc=0, data=True, label="Preliminary", lumi=58.6, com=13.6, ax=ax)

fig.tight_layout()

# save plot
output_dir = Path(args.output_dir)
output_dir.mkdir(parents=True, exist_ok=True)
fig.savefig(output_dir / "envelope_indices.png", bbox_inches="tight")
fig.savefig(output_dir / "envelope_indices.pdf", bbox_inches="tight")
print(f"Plot saved to {output_dir / 'envelope_indices.png'}")