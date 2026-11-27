import ROOT
import numpy as np
import matplotlib.pyplot as plt
import os
import sys
from pathlib import Path
import mplhep as hep
import argparse
from scipy.interpolate import PchipInterpolator
import pickle

SCRIPT_DIR = Path(__file__).resolve().parent
UTIL_DIR = SCRIPT_DIR / "utilities"
if str(UTIL_DIR) not in sys.path:
    sys.path.insert(0, str(UTIL_DIR))

try:
    from region_definitions import get_limit_bounds, get_cr_masks, is_in_cr
except ImportError:
    get_limit_bounds = None
    get_cr_masks = None
    is_in_cr = None

parser = argparse.ArgumentParser()
parser.add_argument('-o', '--output_folder', type=str, default='/eos/home-n/npalmeri/www/DiElectron/sensitivity/fitDiagnostics/mu0', help='Output folder for the plots')
parser.add_argument('-i', '--input_cards', type=str, nargs='+', default=['cards'], help='Input cards folder(s) - must match number of regions in order')
parser.add_argument('-c', '--category', type=str, default='etaHigh', help='Category to plot (default: etaHigh)')
parser.add_argument('-t', '--tag', type=str, default="", help='Optional additional tag for output files')
parser.add_argument('-r', '--region', type=str, nargs='+', default=['region1'], choices=["region0", "region1", "region2"], help='Region(s) to plot (can specify multiple)')
parser.add_argument('--rescale_full', action='store_true', help='Rescale all limits to full luminosity')
parser.add_argument('--rescale_muon_lumi', action='store_true', help='Rescale all limits to muon luminosity')
parser.add_argument('--era', type=str, default='2023', help='Era to use for file naming (e.g., 2023, allYears)')
parser.add_argument('--unblind', action='store_true', help='Overlay observed limit curve (solid black line)')
parser.add_argument('--unmask_cr', '--unmask_crs', nargs='*', default=None, help='Do not mask/skip mass points in control regions when plotting. Specify no args or "all" to unmask all CRs, or specific CR names (e.g. --unmask_cr upsilon).')
parser.add_argument('--regions_config', type=str, default=None, help='Path to custom region definitions JSON (default: scripts/utilities/region_definitions.json)')
parser.add_argument('--cr_definitions', '--cr_config', dest='cr_definitions', type=str, default=None, help='Path to custom CR definitions JSON (default: auto-detected from cards folder, or scripts/utilities/cr_definitions.json)')
parser.add_argument('--ymin', type=float, nargs='+', default=None, help='Minimum y-axis limit(s). If 1 value provided, used for all plots; otherwise order: mu, xsecBR, eps2, xsecBR_noaccept, xsecBR*A')
parser.add_argument('--ymax', type=float, nargs='+', default=None, help='Maximum y-axis limit(s). If 1 value provided, used for all plots; otherwise order: mu, xsecBR, eps2, xsecBR_noaccept, xsecBR*A')
args = parser.parse_args()

if args.rescale_muon_lumi and not args.rescale_full:
    raise ValueError("Cannot rescale to muon luminosity without also rescaling to full luminosity. Use --rescale_full with --rescale_muon_lumi.")

is_data = ["data" in folder for folder in args.input_cards]

# Validate that input_cards matches the number of regions
if len(args.input_cards) != len(args.region):
    raise ValueError(f"Number of input_cards ({len(args.input_cards)}) must match number of regions ({len(args.region)})")

# Dynamic region limit bounds loaded from region_definitions.json
if get_limit_bounds is not None:
    limit_bounds = get_limit_bounds(args.regions_config)
else:
    limit_bounds = {
        "region0": (0.3, 2.25),
        "region1": (2.25, 6.45),
        "region2": (6.45, 10.5),
    }

# Create mapping from region to input_cards folder
region_to_cards = {region: cards for region, cards in zip(args.region, args.input_cards)}

# Create region tag for output files
region_tag = "_".join(args.region)

# Auto-resolve active CR configuration: from CLI, or from cards folder, or default cr_definitions.json
active_cr_config = args.cr_definitions
if active_cr_config is None and args.input_cards:
    for ic in args.input_cards:
        cand = Path(ic).parent / "cr_definitions.json"
        if cand.exists():
            active_cr_config = str(cand)
            break

def is_in_masked_cr(mass_val):
    """Check if mass falls in a CR that should be masked/skipped when plotting."""
    if args.unmask_cr is not None:
        norm_unmask = [str(x).strip().lower() for x in args.unmask_cr]
        if len(norm_unmask) == 0 or "all" in norm_unmask or "true" in norm_unmask:
            return False, None
        if get_cr_masks is not None:
            all_masks = get_cr_masks(active_cr_config)
            for cr in all_masks:
                cname = cr.get("name", "").lower()
                if cname not in norm_unmask:
                    if float(cr["low"]) <= mass_val <= float(cr["high"]):
                        return True, cr.get("name", "")
        return False, None
    else:
        # Default: mask CR points using active CR definitions
        if is_in_cr is None:
            raise RuntimeError("region_definitions.is_in_cr could not be imported.")
        return is_in_cr(mass_val, active_cr_config)

# Helper function to check if mass is in any of the specified regions
def is_mass_in_regions(mass_value, regions):
    """Check if mass falls within any of the specified regions and not in masked CRs."""
    in_cr, cr_name = is_in_masked_cr(mass_value)
    if in_cr:
        return False

    for region in regions:
        lower, upper = limit_bounds[region]
        if lower <= mass_value <= upper:
            return True
    return False

# print all arguments
print("Arguments:")
print(f"  Output folder: {args.output_folder}")
print(f"  Category: {args.category}")
print(f"  Era: {args.era}")
print(f"  Tag: {args.tag}")
print(f"  Unblind: {args.unblind}")
print(f"  Region(s) and input cards:")
for region, cards in region_to_cards.items():
    print(f"    {region}: {limit_bounds[region][0]} - {limit_bounds[region][1]} GeV → {cards}")

outfolder = args.output_folder
os.makedirs(outfolder, exist_ok=True)
infolder = args.input_cards
tag = f"_{args.tag}" if args.tag != "" else args.tag

plt.style.use(hep.style.CMS)

r_values = {}

category_map = {
    "etaHigh" : 0,
    "etaLow" : 1,
    "dRHigh" : 2,
    "dRLow" : 3,
    "inclusive" : 4,
    "etaCombination" : 4,
    "dRCombination" : 4,
}

category_label_map = {
    "etaHigh" : "etap0p6",
    "etaLow" : "etam0p6",
    "dRHigh" : "dRp0p3",
    "dRLow" : "dRm0p3",
}

list_failed_mass_points = []

# Construct full category name with era for file matching
category_with_era = f"{args.category}_{args.era}"

# iterate over subfolders -- only consider the ones of the type M{X}.{Y}
for region, cards_folder in zip(args.region, infolder):
    print(f"### PROCESSING {region.upper()}")
    for folder in os.listdir(f"{cards_folder}/ee"):
        if not folder.replace(".", "").isdigit():
            print(f"  Skipping {folder}, not a mass folder")
            continue

        mass_value = float(folder)
        if not is_mass_in_regions(mass_value, [region]):
            continue
        print("    # processing mass value:", mass_value)

        folder_path = os.path.join(cards_folder, "ee", folder)
        if not os.path.isdir(folder_path):
            continue

        cand_hybrid = os.path.join(folder_path, f"higgsCombine_{category_with_era}{tag}.HybridNew.mH120.root")
        cand_asymp = os.path.join(folder_path, f"higgsCombine_{category_with_era}{tag}.AsymptoticLimits.mH120.root")
        target_path = None
        if os.path.isfile(cand_hybrid) and os.path.getsize(cand_hybrid) > 500:
            target_path = cand_hybrid
        elif os.path.isfile(cand_asymp) and os.path.getsize(cand_asymp) > 500:
            target_path = cand_asymp

        if target_path is not None:
            f = ROOT.TFile.Open(target_path)
            t = f.Get("limit")
            limit = {}
            
            for entry in t:
                quantile = entry.quantileExpected
                limit_value = entry.limit

                if quantile == -1:
                    limit["observed"] = str(limit_value)
                elif abs(quantile - 0.025) < 1e-3:
                    limit["expected_2p5"] = str(limit_value)
                elif abs(quantile - 0.16) < 1e-3:
                    limit["expected_16"] = str(limit_value)
                elif abs(quantile - 0.5) < 1e-3:
                    limit["expected_50"] = str(limit_value)
                elif abs(quantile - 0.84) < 1e-3:
                    limit["expected_84"] = str(limit_value)
                elif abs(quantile - 0.975) < 1e-3:
                    limit["expected_97p5"] = str(limit_value)
            
            f.Close()

            if "expected_50" not in limit:
                print("    WARNING: no expected limits produced for mass", folder, "; will use median and sigma.")
                list_failed_mass_points.append(folder)
                continue

            if args.unblind and "observed" not in limit:
                print(f"    WARNING: unblind requested but no observed limit found in file for mass {folder}")

            limit["region"] = region
            limit["cards_folder"] = cards_folder

            mass = folder

            if mass in r_values:
                # Decide which region to keep based STRICTLY on the best (minimum) expected limit
                if float(r_values[mass]["expected_50"]) <= float(limit["expected_50"]):
                    continue
                else:
                    print(f"    UPDATED limit for mass {mass} to region {region}: prev median expected limit = {r_values[mass]['expected_50']} => new = {limit['expected_50']} (observed follows expected)")

            r_values[mass] = limit


# Extract base arrays
masses = [float(mass) for mass in sorted(r_values.keys(), key=float)]
if len(masses) == 0:
    print(f"ERROR: No valid limit points found for era '{args.era}', category '{args.category}'. Check input cards or limit files.")
    sys.exit(1)

observed = np.array([float(r_values[mass].get("observed", 0.0)) for mass in sorted(r_values.keys(), key=float)])
expected_50 = np.array([float(r_values[mass]["expected_50"]) for mass in sorted(r_values.keys(), key=float)])
expected_16 = np.array([float(r_values[mass]["expected_16"]) for mass in sorted(r_values.keys(), key=float)])
expected_84 = np.array([float(r_values[mass]["expected_84"]) for mass in sorted(r_values.keys(), key=float)])
expected_2p5 = np.array([float(r_values[mass]["expected_2p5"]) for mass in sorted(r_values.keys(), key=float)])
expected_97p5 = np.array([float(r_values[mass]["expected_97p5"]) for mass in sorted(r_values.keys(), key=float)])

PLOT_KEYS = ['mu', 'xsecBR', 'eps2', 'xsecBR_noaccept', 'xsecBR_accept']

def get_y_limits(vals):
    if vals is None or len(vals) == 0:
        return {k: None for k in PLOT_KEYS}
    if len(vals) == 1:
        return {k: vals[0] for k in PLOT_KEYS}
    res = {}
    for i, k in enumerate(PLOT_KEYS):
        res[k] = vals[i] if i < len(vals) else None
    return res

ymin_dict = get_y_limits(args.ymin)
ymax_dict = get_y_limits(args.ymax)

total_luminosity = 58.6
luminosity = 6.68
lumi_computed = False

for mass in masses:
    mass_string = f"{mass:.2f}" if round(mass, 2) != round(mass, 1) else f"{mass:.1f}"

    # Use the region that produced the best expected limit for this mass point
    mass_region = r_values.get(mass_string, {}).get("region", None)
    if mass_region is None:
        for region in args.region:
            lower, upper = limit_bounds[region]
            if lower <= mass <= upper:
                mass_region = region
                break
    
    if mass_region is None:
        print(f"WARNING: mass {mass} does not fall in any specified region, skipping efficiency/xsec retrieval")
        continue
    
    input_cards_folder = r_values.get(mass_string, {}).get("cards_folder", region_to_cards[mass_region])

    effs = []
    xsecs = []
    acceptances = []
    ns_expected = []
    ns_data = []
    lumis = []

    eras_to_check = [args.era] if args.era != "allYears" else ["2022", "2022EE", "2023", "2023BPix"]

    for era in eras_to_check:
        input_file_path = f"{input_cards_folder}/ee/common/Xee_ee_{era}.input.root"
        f = ROOT.TFile.Open(input_file_path)
        w = f.Get("w")
        
        category_label = "" if (args.category == "inclusive" or "combination" in args.category.lower()) else f"_cat_{category_label_map[args.category]}"
        eff = w.var(f"Zd_M{mass_string}_efficiency_{era}").getValV() * w.var(f"Zd{category_label}_M{mass_string}_fraction_{era}").getValV()
        xsec = w.var(f"Zd_M{mass_string}_xsec_{era}").getValV()
        acceptance = w.var(f"Zd_M{mass_string}_acceptance_{era}").getValV()
        
        if not lumi_computed:
            lumi = w.var(f"luminosity_{era}").getValV()

        datacard_file_path = f"{input_cards_folder}/ee/{mass_string}/Xee_ee_{category_map[args.category]}_{era}.root"
        f_datacard = ROOT.TFile.Open(datacard_file_path)
        w_datacard = f_datacard.Get("w")
        n_exp_fn = w_datacard.function(f"n_exp_binXee_ee_{category_map[args.category]}_{era}_proc_Zd")
        if n_exp_fn:
            n_expected = n_exp_fn.getValV()
        else:
            sr1 = w_datacard.function(f"n_exp_binch_SR1_{era}_proc_Zd")
            sr  = w_datacard.function(f"n_exp_binch_SR_{era}_proc_Zd")
            cr  = w_datacard.function(f"n_exp_binch_CR_{era}_proc_Zd")
            sr2 = w_datacard.function(f"n_exp_binch_SR2_{era}_proc_Zd")
            n_expected = (sr1.getValV() if sr1 else 0.0) + (sr.getValV() if sr else 0.0) + (cr.getValV() if cr else 0.0) + (sr2.getValV() if sr2 else 0.0)
            if n_expected == 0.0:
                it_fn = w_datacard.allFunctions().createIterator()
                f_obj = it_fn.Next()
                while f_obj:
                    if f_obj.GetName().startswith("n_exp_bin") and f_obj.GetName().endswith("_proc_Zd"):
                        n_expected += f_obj.getValV()
                    f_obj = it_fn.Next()
        n_data = w_datacard.data("data_obs").sumEntries()

        effs.append(eff)
        xsecs.append(xsec)
        acceptances.append(acceptance)
        lumis.append(lumi)
        ns_expected.append(n_expected)
        ns_data.append(n_data)

    r_values[mass_string]["efficiency"] = np.average(effs, weights=ns_data)
    r_values[mass_string]["xsec"] = np.average(xsecs, weights=ns_data)
    r_values[mass_string]["acceptance"] = np.average(acceptances, weights=ns_data)
    r_values[mass_string]["Nexpected"] = np.sum(ns_expected)

    if not lumi_computed:
        luminosity = np.sum(lumis)
        lumi_computed = True
    
    f.Close()
    f_datacard.Close()

luminosity = luminosity * 1e3  # convert to pb^-1
print("DEBUG: Using luminosity =", luminosity, "pb^-1 for era ", args.era)

# Model-independent limits computation
expected_50_indep = np.array([float(r_values[mass]["expected_50"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_16_indep = np.array([float(r_values[mass]["expected_16"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_84_indep = np.array([float(r_values[mass]["expected_84"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_2p5_indep = np.array([float(r_values[mass]["expected_2p5"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_97p5_indep = np.array([float(r_values[mass]["expected_97p5"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
observed_indep = np.array([float(r_values[mass].get("observed", 0.0)) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * luminosity) for mass in sorted(r_values.keys(), key=float)])

expected_50_indep_noaccept = np.array([float(r_values[mass]["expected_50"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_16_indep_noaccept = np.array([float(r_values[mass]["expected_16"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_84_indep_noaccept = np.array([float(r_values[mass]["expected_84"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_2p5_indep_noaccept = np.array([float(r_values[mass]["expected_2p5"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_97p5_indep_noaccept = np.array([float(r_values[mass]["expected_97p5"]) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])
observed_indep_noaccept = np.array([float(r_values[mass].get("observed", 0.0)) * r_values[mass]["Nexpected"] / (r_values[mass]["efficiency"] * r_values[mass]["acceptance"] * luminosity) for mass in sorted(r_values.keys(), key=float)])

expected_50_indep_accept = np.array([float(r_values[mass]["expected_50"]) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_16_indep_accept = np.array([float(r_values[mass]["expected_16"]) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_84_indep_accept = np.array([float(r_values[mass]["expected_84"]) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_2p5_indep_accept = np.array([float(r_values[mass]["expected_2p5"]) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])
expected_97p5_indep_accept = np.array([float(r_values[mass]["expected_97p5"]) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])
observed_indep_accept = np.array([float(r_values[mass].get("observed", 0.0)) * r_values[mass]["Nexpected"] / (luminosity) for mass in sorted(r_values.keys(), key=float)])

expected_50_eps2 = np.array([
    float(r_values[mass]["expected_50"]) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])
expected_16_eps2 = np.array([
    float(r_values[mass]["expected_16"]) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])
expected_84_eps2 = np.array([
    float(r_values[mass]["expected_84"]) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])
expected_2p5_eps2 = np.array([
    float(r_values[mass]["expected_2p5"]) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])
expected_97p5_eps2 = np.array([
    float(r_values[mass]["expected_97p5"]) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])
observed_eps2 = np.array([
    float(r_values[mass].get("observed", 0.0)) * r_values[mass]["Nexpected"] * (2e-2)**2 /
    (r_values[mass]["xsec"] * r_values[mass]["efficiency"] * luminosity)
    for mass in sorted(r_values.keys(), key=float)
])

# Add dictionary entries
for idx, mass in enumerate(sorted(r_values.keys(), key=float)):
    r_values[mass]["expected_50_indep"] = expected_50_indep[idx]
    r_values[mass]["expected_16_indep"] = expected_16_indep[idx]
    r_values[mass]["expected_84_indep"] = expected_84_indep[idx]
    r_values[mass]["expected_2p5_indep"] = expected_2p5_indep[idx]
    r_values[mass]["expected_97p5_indep"] = expected_97p5_indep[idx]
    r_values[mass]["observed_indep"] = observed_indep[idx]

    r_values[mass]["expected_50_indep_noaccept"] = expected_50_indep_noaccept[idx]
    r_values[mass]["expected_16_indep_noaccept"] = expected_16_indep_noaccept[idx]
    r_values[mass]["expected_84_indep_noaccept"] = expected_84_indep_noaccept[idx]
    r_values[mass]["expected_2p5_indep_noaccept"] = expected_2p5_indep_noaccept[idx]
    r_values[mass]["expected_97p5_indep_noaccept"] = expected_97p5_indep_noaccept[idx]
    r_values[mass]["observed_indep_noaccept"] = observed_indep_noaccept[idx]

    r_values[mass]["expected_50_indep_accept"] = expected_50_indep_accept[idx]
    r_values[mass]["expected_16_indep_accept"] = expected_16_indep_accept[idx]
    r_values[mass]["expected_84_indep_accept"] = expected_84_indep_accept[idx]
    r_values[mass]["expected_2p5_indep_accept"] = expected_2p5_indep_accept[idx]
    r_values[mass]["expected_97p5_indep_accept"] = expected_97p5_indep_accept[idx]
    r_values[mass]["observed_indep_accept"] = observed_indep_accept[idx]

    r_values[mass]["expected_50_eps2"] = expected_50_eps2[idx]
    r_values[mass]["expected_16_eps2"] = expected_16_eps2[idx]
    r_values[mass]["expected_84_eps2"] = expected_84_eps2[idx]
    r_values[mass]["expected_2p5_eps2"] = expected_2p5_eps2[idx]
    r_values[mass]["expected_97p5_eps2"] = expected_97p5_eps2[idx]
    r_values[mass]["observed_eps2"] = observed_eps2[idx]


### -------------------------------
### ---------- RESCALING ----------
### -------------------------------

lumi_rescale_factor = np.sqrt(total_luminosity * 1e3 / luminosity)

if args.rescale_full and args.era == "allYears":
    print("DEBUG: Rescaling limits by factor", lumi_rescale_factor, "to account for luminosity difference between", luminosity * 1e-3, "fb^-1 and target full luminosity of", total_luminosity, "fb^-1")

    expected_50 /= lumi_rescale_factor
    expected_16 /= lumi_rescale_factor
    expected_84 /= lumi_rescale_factor
    expected_2p5 /= lumi_rescale_factor
    expected_97p5 /= lumi_rescale_factor
    observed /= lumi_rescale_factor

    expected_50_indep /= lumi_rescale_factor
    expected_16_indep /= lumi_rescale_factor
    expected_84_indep /= lumi_rescale_factor
    expected_2p5_indep /= lumi_rescale_factor
    expected_97p5_indep /= lumi_rescale_factor
    observed_indep /= lumi_rescale_factor

    expected_50_indep_noaccept /= lumi_rescale_factor
    expected_16_indep_noaccept /= lumi_rescale_factor
    expected_84_indep_noaccept /= lumi_rescale_factor
    expected_2p5_indep_noaccept /= lumi_rescale_factor
    expected_97p5_indep_noaccept /= lumi_rescale_factor
    observed_indep_noaccept /= lumi_rescale_factor

    expected_50_indep_accept /= lumi_rescale_factor
    expected_16_indep_accept /= lumi_rescale_factor
    expected_84_indep_accept /= lumi_rescale_factor
    expected_2p5_indep_accept /= lumi_rescale_factor
    expected_97p5_indep_accept /= lumi_rescale_factor
    observed_indep_accept /= lumi_rescale_factor

    expected_50_eps2 /= lumi_rescale_factor
    expected_16_eps2 /= lumi_rescale_factor
    expected_84_eps2 /= lumi_rescale_factor
    expected_2p5_eps2 /= lumi_rescale_factor
    expected_97p5_eps2 /= lumi_rescale_factor
    observed_eps2 /= lumi_rescale_factor

if args.rescale_muon_lumi and args.era == "allYears":
    muon_scale = np.sqrt(175 / 58.6)
    expected_50 /= muon_scale
    expected_16 /= muon_scale
    expected_84 /= muon_scale
    expected_2p5 /= muon_scale
    expected_97p5 /= muon_scale
    observed /= muon_scale

    expected_50_indep /= muon_scale
    expected_16_indep /= muon_scale
    expected_84_indep /= muon_scale
    expected_2p5_indep /= muon_scale
    expected_97p5_indep /= muon_scale
    observed_indep /= muon_scale

    expected_50_indep_noaccept /= muon_scale
    expected_16_indep_noaccept /= muon_scale
    expected_84_indep_noaccept /= muon_scale
    expected_2p5_indep_noaccept /= muon_scale
    expected_97p5_indep_noaccept /= muon_scale
    observed_indep_noaccept /= muon_scale

    expected_50_indep_accept /= muon_scale
    expected_16_indep_accept /= muon_scale
    expected_84_indep_accept /= muon_scale
    expected_2p5_indep_accept /= muon_scale
    expected_97p5_indep_accept /= muon_scale
    observed_indep_accept /= muon_scale

    expected_50_eps2 /= muon_scale
    expected_16_eps2 /= muon_scale
    expected_84_eps2 /= muon_scale
    expected_2p5_eps2 /= muon_scale
    expected_97p5_eps2 /= muon_scale
    observed_eps2 /= muon_scale

label_kwargs = {
    "loc" : 0,
    "com" : 13.6, 
    "data" : True if args.unblind else is_data,
    "year" : "2022+2023" if args.era == "allYears" else args.era,
    "lumi" : float(f"{luminosity * 1e-3:.2f}"),
}

fig_width = 15 if len(args.region) > 1 else 10

# Patch Legend automatic placement so that it avoids overlapping CR mask bands
import matplotlib.legend as mlegend
from matplotlib.transforms import Bbox

_orig_find_best_position = mlegend.Legend._find_best_position

def _custom_find_best_position(self, width, height, renderer, consider=None):
    assert self.isaxes
    bboxes, lines, offsets = self._auto_legend_data()
    bbox = Bbox.from_bounds(0, 0, width, height)
    if consider is None:
        consider = [self._get_anchored_bbox(x, bbox, self.get_bbox_to_anchor(), renderer)
                    for x in range(1, len(self.codes))]

    # Collect bounding boxes of all mask patches (gray bands, failed points)
    mask_bboxes = []
    for patch in self.parent.patches:
        if getattr(patch, '_is_cr_mask', False) or patch.get_zorder() >= 900:
            mask_bboxes.append(patch.get_path().get_extents(patch.get_transform()))

    candidates = []
    for idx, (l, b) in enumerate(consider):
        legendBox = Bbox.from_bounds(l, b, width, height)
        badness = (sum(legendBox.count_contains(line.vertices) for line in lines)
                   + legendBox.count_contains(offsets)
                   + legendBox.count_overlaps(bboxes)
                   + sum(line.intersects_bbox(legendBox, filled=False) for line in lines))
        # Heavy penalty if overlapping any mask band so automatic placement moves elsewhere
        if any(legendBox.overlaps(mb) for mb in mask_bboxes):
            badness += 1000000
        candidates.append((badness, idx, (l, b)))

    min_badness, _, (l, b) = min(candidates)
    return l, b

mlegend.Legend._find_best_position = _custom_find_best_position

def draw_decorations(ax):
    for mass_failed in list_failed_mass_points:
        p = ax.axvspan(float(mass_failed)-0.05, float(mass_failed)+0.05, color='red', alpha=0.8, zorder=999)
        p._is_cr_mask = True

    if len(args.region) > 1:
        all_bounds = [limit_bounds[reg] for reg in args.region]
        all_bounds.sort()
        missing_regions = []
        for i in range(len(all_bounds)-1):
            upper_current = all_bounds[i][1]
            lower_next = all_bounds[i+1][0]
            if lower_next > upper_current:
                missing_regions.append((upper_current, lower_next))
        
        for lower, upper in missing_regions:
            p = ax.axvspan(lower - 0.08, upper + 0.07, color='lightgray', alpha=1, zorder=999)
            p._is_cr_mask = True

    # if gaps between mass points (larger than 0.1), fill with gray
    missing_mass_points = []
    for mass in masses:
        if mass == masses[0]:
            continue
        prev_mass = masses[masses.index(mass)-1]
        if mass - prev_mass > 0.11:
            missing_mass_points.append((prev_mass, mass))
    
    for lower, upper in missing_mass_points:
        p = ax.axvspan(lower + 0.05, upper - 0.05, color='lightgray', alpha=1, zorder=999)
        p._is_cr_mask = True

    ax.set_axisbelow(False)
    ax.spines['bottom'].set_zorder(999)
    ax.spines['left'].set_zorder(999)
    ax.spines['top'].set_zorder(999)
    ax.spines['right'].set_zorder(999)


### 1. LIMITS ON MU
fig, ax = plt.subplots(figsize=(fig_width, 10))

if args.unblind:
    plt.plot(masses, observed, color="k", marker='o', label="Observed", zorder=10, linestyle='-')
plt.plot(masses, expected_50, color="k", label="Median expected", zorder=5, linestyle='--', alpha=0.3)
plt.fill_between(masses, expected_16, expected_84, color='#FFDF7Fff', label=r"68% expected", zorder=3)
plt.fill_between(masses, expected_2p5, expected_97p5, color='#85D1FBff', label=r"95% expected", zorder=2)

draw_decorations(ax)
hep.cms.label("Preliminary", ax=ax, **label_kwargs)
plt.xlabel("$m_X$ [GeV]")
plt.ylabel(r"$\mu$")
plt.yscale("log")
if ymin_dict['mu'] is not None or ymax_dict['mu'] is not None:
    plt.ylim(bottom=ymin_dict['mu'], top=ymax_dict['mu'])
plt.legend()
if args.rescale_full:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$)", fontsize=18, pad=40)
if args.rescale_muon_lumi:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$ to 175/fb muon luminosity)", fontsize=18, pad=40)

for ext in ['png', 'pdf']:
    plt.savefig(os.path.join(outfolder, f"mu_limit_results{tag}_{region_tag}.{ext}"))
    print(f"Saved plot: {os.path.join(outfolder, f'mu_limit_results{tag}_{region_tag}.{ext}')}")

### 2. MODEL-INDEPENDENT (sigma * BR * A)
fig, ax = plt.subplots(figsize=(fig_width, 10))

if args.unblind:
    plt.plot(masses, observed_indep, color="k", marker='o', label="Observed", zorder=10, linestyle='-')
plt.plot(masses, expected_50_indep, color="k", label="Median expected", zorder=5, linestyle='--', alpha=0.3)
plt.fill_between(masses, expected_16_indep, expected_84_indep, color='#FFDF7Fff', label=r"68% expected", zorder=3)
plt.fill_between(masses, expected_2p5_indep, expected_97p5_indep, color='#85D1FBff', label=r"95% expected", zorder=2)

draw_decorations(ax)
hep.cms.label("Preliminary", ax=ax, **label_kwargs)
plt.xlabel("$m_X$ [GeV]")
plt.ylabel(r"$\sigma(pp \to X)\ \mathcal{B}(X \to ee)\ \mathcal{A}$ [pb]")
plt.yscale("log")
if ymin_dict['xsecBR'] is not None or ymax_dict['xsecBR'] is not None:
    plt.ylim(bottom=ymin_dict['xsecBR'], top=ymax_dict['xsecBR'])
plt.legend()
if args.rescale_full:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$)", fontsize=18, pad=40)
if args.rescale_muon_lumi:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$ to 175/fb muon luminosity)", fontsize=18, pad=40)

for ext in ['png', 'pdf']:
    plt.savefig(os.path.join(outfolder, f"mu_limit_results_indep_xsecBR{tag}_{region_tag}.{ext}"))
    print(f"Saved plot: {os.path.join(outfolder, f'mu_limit_results_indep_xsecBR{tag}_{region_tag}.{ext}')}")


### 3. EPSILON^2 LIMITS
fig, ax = plt.subplots(figsize=(fig_width, 10))

if args.unblind:
    plt.plot(masses, observed_eps2, color="k", marker='o', label="Observed", zorder=10, linestyle='-')
plt.plot(masses, expected_50_eps2, color="k", label="Median expected", zorder=5, linestyle='--', alpha=0.3)
plt.fill_between(masses, expected_16_eps2, expected_84_eps2, color='#FFDF7Fff', label=r"68% expected", zorder=3)
plt.fill_between(masses, expected_2p5_eps2, expected_97p5_eps2, color='#85D1FBff', label=r"95% expected", zorder=2)

draw_decorations(ax)
hep.cms.label("Preliminary", ax=ax, **label_kwargs)
plt.xlabel("$m_X$ [GeV]")
plt.ylabel(r"$\epsilon^2$")
plt.yscale("log")
if ymin_dict['eps2'] is not None or ymax_dict['eps2'] is not None:
    plt.ylim(bottom=ymin_dict['eps2'], top=ymax_dict['eps2'])
plt.legend()
if args.rescale_full:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$)", fontsize=18, pad=40)
if args.rescale_muon_lumi:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$ to 175/fb muon luminosity)", fontsize=18, pad=40)

for ext in ['png', 'pdf']:
    plt.savefig(os.path.join(outfolder, f"mu_limit_results_eps2{tag}_{region_tag}.{ext}"))
    print(f"Saved plot: {os.path.join(outfolder, f'mu_limit_results_eps2{tag}_{region_tag}.{ext}')}")


### 4. MODEL-INDEPENDENT DIVIDED BY ACCEPTANCE (sigma * BR)
fig, ax = plt.subplots(figsize=(fig_width, 10))

if args.unblind:
    plt.plot(masses, observed_indep_noaccept, color="k", marker='o', label="Observed", zorder=10, linestyle='-')
plt.plot(masses, expected_50_indep_noaccept, color="k", label="Median expected", zorder=5, linestyle='--', alpha=0.3)
plt.fill_between(masses, expected_16_indep_noaccept, expected_84_indep_noaccept, color='#FFDF7Fff', label=r"68% expected", zorder=3)
plt.fill_between(masses, expected_2p5_indep_noaccept, expected_97p5_indep_noaccept, color='#85D1FBff', label=r"95% expected", zorder=2)

draw_decorations(ax)
hep.cms.label("Preliminary", ax=ax, **label_kwargs)
plt.xlabel("$m_X$ [GeV]")
plt.ylabel(r"$\sigma(pp \to X)\ \mathcal{B}(X \to ee)$ [pb]")
plt.yscale("log")
if ymin_dict['xsecBR_noaccept'] is not None or ymax_dict['xsecBR_noaccept'] is not None:
    plt.ylim(bottom=ymin_dict['xsecBR_noaccept'], top=ymax_dict['xsecBR_noaccept'])
plt.legend()
if args.rescale_full:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$)", fontsize=18, pad=40)
if args.rescale_muon_lumi:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$ to 175/fb muon luminosity)", fontsize=18, pad=40)

for ext in ['png', 'pdf']:
    plt.savefig(os.path.join(outfolder, f"mu_limit_results_indep_xsecBR_noaccept{tag}_{region_tag}.{ext}"))
    print(f"Saved plot: {os.path.join(outfolder, f'mu_limit_results_indep_xsecBR_noaccept{tag}_{region_tag}.{ext}')}")


### 5. MODEL-INDEPENDENT WITH ACCEPTANCE & EFFICIENCY (sigma * BR * A * eps)
fig, ax = plt.subplots(figsize=(fig_width, 10))

if args.unblind:
    plt.plot(masses, observed_indep_accept, color="k", marker='o', label="Observed", zorder=10, linestyle='-')
plt.plot(masses, expected_50_indep_accept, color="k", label="Median expected", zorder=5, linestyle='--', alpha=0.3)
plt.fill_between(masses, expected_16_indep_accept, expected_84_indep_accept, color='#FFDF7Fff', label=r"68% expected", zorder=3)
plt.fill_between(masses, expected_2p5_indep_accept, expected_97p5_indep_accept, color='#85D1FBff', label=r"95% expected", zorder=2)

draw_decorations(ax)
hep.cms.label("Preliminary", ax=ax, **label_kwargs)
plt.xlabel("$m_X$ [GeV]")
plt.ylabel(r"$\sigma(pp \to X)\ \mathcal{B}(X \to ee)\ \mathcal{A}\ \epsilon$ [pb]")
plt.yscale("log")
if ymin_dict['xsecBR_accept'] is not None or ymax_dict['xsecBR_accept'] is not None:
    plt.ylim(bottom=ymin_dict['xsecBR_accept'], top=ymax_dict['xsecBR_accept'])
plt.legend()
if args.rescale_full:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$)", fontsize=18, pad=40)
if args.rescale_muon_lumi:
    plt.title(f"(rescaled from {luminosity/1e3:.2f} $fb^{{-1}}$ to 175/fb muon luminosity)", fontsize=18, pad=40)

for ext in ['png', 'pdf']:
    plt.savefig(os.path.join(outfolder, f"mu_limit_results_indep_xsecBRAcceptance{tag}_{region_tag}.{ext}"))
    print(f"Saved plot: {os.path.join(outfolder, f'mu_limit_results_indep_xsecBRAcceptance{tag}_{region_tag}.{ext}')}")


### SUMMARY PRINT
print("\nModel-independent limits:")
for idx, mass in enumerate(sorted(r_values.keys(), key=float)):
    limit = r_values[mass]
    print(f"Mass: {mass} GeV")
    print(f"  N_expected: {limit['Nexpected']:.2f}")
    print(f"  xsec: {limit['xsec']:.2f} pb")
    print(f"  efficiency: {limit['efficiency'] * 100:.3g} %")
    print(f"  acceptance: {limit['acceptance'] * 100:.3g} %")
    print(f"  mu_50: {limit['expected_50']}")
    print(f"  mu_16: {limit['expected_16']}")
    print(f"  mu_84: {limit['expected_84']}")
    print(f"  mu_2p5: {limit['expected_2p5']}")
    print(f"  mu_97p5: {limit['expected_97p5']}")
    if args.unblind:
        print(f"  mu_obs: {limit.get('observed', 'N/A')}")
    print()

    if args.rescale_full:
        print(f"FOLLOWING RESCALED TO FULL LUMI: {total_luminosity} fb^-1 (rescale factor = {lumi_rescale_factor:.2f})")
    if args.rescale_muon_lumi:
        print(f"FOLLOWING FURTHER RESCALED TO MUON LUMI: 175 fb^-1 (rescale factor = {np.sqrt(175 / 58.6):.2f})")
    print(f"  Model-independent mu_50: {expected_50_indep[idx]:.4f}")
    print(f"  Model-independent mu_16: {expected_16_indep[idx]:.4f}")
    print(f"  Model-independent mu_84: {expected_84_indep[idx]:.4f}")
    print(f"  Model-independent mu_2p5: {expected_2p5_indep[idx]:.4f}")
    print(f"  Model-independent mu_97p5: {expected_97p5_indep[idx]:.4f}")
    if args.unblind:
        print(f"  Model-independent mu_obs: {observed_indep[idx]:.4f}")

    print(f"  Model-independent mu_50 no acceptance: {expected_50_indep_noaccept[idx]:.4f}")
    print(f"  Model-independent mu_16 no acceptance: {expected_16_indep_noaccept[idx]:.4f}")
    print(f"  Model-independent mu_84 no acceptance: {expected_84_indep_noaccept[idx]:.4f}")
    print(f"  Model-independent mu_2p5 no acceptance: {expected_2p5_indep_noaccept[idx]:.4f}")
    print(f"  Model-independent mu_97p5 no acceptance: {expected_97p5_indep_noaccept[idx]:.4f}")
    if args.unblind:
        print(f"  Model-independent mu_obs no acceptance: {observed_indep_noaccept[idx]:.4f}")

    print(f"  Model-independent mu_50 with acceptance: {expected_50_indep_accept[idx]:.4f}")
    print(f"  Model-independent mu_16 with acceptance: {expected_16_indep_accept[idx]:.4f}")
    print(f"  Model-independent mu_84 with acceptance: {expected_84_indep_accept[idx]:.4f}")
    print(f"  Model-independent mu_2p5 with acceptance: {expected_2p5_indep_accept[idx]:.4f}")
    print(f"  Model-independent mu_97p5 with acceptance: {expected_97p5_indep_accept[idx]:.4f}")
    if args.unblind:
        print(f"  Model-independent mu_obs with acceptance: {observed_indep_accept[idx]:.4f}")

# Dump results to pickle
with open(os.path.join(outfolder, f"limits_results{tag}_{region_tag}.pkl"), 'wb') as f:
    print(f"\nDumping results to {os.path.join(outfolder, f'limits_results{tag}_{region_tag}.pkl')}")
    pickle.dump(r_values, f, protocol=pickle.HIGHEST_PROTOCOL)