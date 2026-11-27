import ROOT
import os
import numpy as np
import random
from scipy.optimize import curve_fit
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
import argparse

# Import the utilities
import sys
sys.path.append('utilities')
# from utilities.get_signal_effs_xsecs import effs, effs_err, xsecs, xsecs_err
# from utilities.get_signal_effs_xsecs import get_efficiency_function, get_xsec_function

# Import shared configuration
from shared_config import CategoryConfig, get_default_categories
from background_config import FitRegion


class DatasetCreator:
    """This module handles the creation of RooDatasets from root files,
    importing resonant background templates, and interpolating cross-sections and efficiencies."""

    def __init__(self, use_data: bool = False, use_jpsi: bool = False, 
                 use_reduced_mass: bool = False,
                 with_systematics: bool = False,
                 corrected: bool = False,
                 categories: Dict[str, CategoryConfig] = None,
                 fit_region: FitRegion = None,
                 output_workspace: "ROOT.RooWorkspace" = None, use_reweighting: bool = True,
                 use_binned: bool = False, weight_multiplier: float = 1.0,
                 tag: str = "", cached_datasets: Dict[str, Any] = None, no_res: bool = False,
                 era: str = "2023", folder_tag: str = "", signal_folder_tag: str = ""):

        self.use_data = use_data
        self.use_jpsi = use_jpsi
        self.use_reduced_mass = use_reduced_mass
        self.use_reweighting = use_reweighting
        self.with_systematics = with_systematics
        self.corrected = corrected
        self.use_binned = use_binned
        self.fit_region = fit_region
        self.no_res = no_res  # Exclude resonant regions
        self.tag = tag
        self.era = era
        self.signal_folder_tag = signal_folder_tag  # Store for efficiency/xsec retrieval
        self.cached_datasets = cached_datasets  # Pre-loaded datasets to use instead of creating from files
        
        # Category definitions (use shared configuration)
        if categories is None:
            self.categories = get_default_categories()
        else:
            self.categories = categories
        
        # Extract category names for convenience
        self.category_names = list(self.categories.keys())
            
        print(f"Categories: {self.category_names}")
        for name, cat_config in self.categories.items():
            print(f"  {name}: {cat_config.cuts}")
        
        # Use shared workspace or create new one
        if output_workspace is not None:
            self.workspace = output_workspace
            self._using_shared_workspace = True
            print("Using shared output workspace from main analysis")
        else:
            # Create single workspace (like signal modeling) - fallback for standalone usage
            self.workspace = ROOT.RooWorkspace('w')
            self._using_shared_workspace = False
            print("Creating new workspace for standalone usage")

        # Set file paths based on sample type
        if use_jpsi:
            # J/psi paths are fully defined in the config (can be string or dict)
            self.filepath = fit_region.background_resonant_data
        else:
            # self.filepath = f'/eos/home-n/npalmeri/www/DiElectron/PS_reweighting/nanov15/per_subera/260717/data_minbias_allCorrections/zsnap/era{era}/base_7_full'
            # self.filepath = f'/eos/home-n/npalmeri/www/DiElectron/PS_reweighting/nanov15/per_subera/260728/data_minbias_allCorrections/zsnap/era{era}/base_7_full'
            self.filepath = f'/eos/home-n/npalmeri/www/DiElectron/PS_reweighting/nanov15/per_subera/261021/data_minbias_allCorrections/zsnap/era{era}/base_7_full'
            # suffix = "base_7_full/"
            # self.filepath = os.path.join(self.filepath, suffix)

        self.weight_multiplier = weight_multiplier
            
        # Output settings - use folder_tag if provided (already contains era), otherwise use era
        if folder_tag:
            self.output_dir = Path("datasets") / folder_tag
        else:
            self.output_dir = Path("datasets") / era
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Resonant background workspace settings
        suffix = "" if not use_reduced_mass else "_reducedMass"
        # TODO FIXME: all file names are hardcoded. Write them in common config file.
        if signal_folder_tag:
            # Use new folder structure with signal_folder_tag and era
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_tighterCuts_newSignal.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_tighterCuts_6p5triggerOnly_newSignal.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_6p5triggerOnly.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_isoCut.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_tighterCuts_newSignal_PUreweight.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_tighterCuts_newSignal_noWeights.root'
            # self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_nanov15_withScaleSyst_IDSF_triggerSF_tighterCuts_newSignal_PUreweight_envelope.root'
            self.signal_ws_file = f'../signal_modelling/workspaces/{signal_folder_tag}/era{era}/signal_model_allCorrections.root'
            print(f"DEBUG: Using signal workspace with folder tag: {self.signal_ws_file}", flush=True)
        elif self.with_systematics:
            print(f"DEBUG: Using signal workspace with systematics (legacy path)", flush=True)
            # self.signal_ws_file = f'../signal_modelling/workspaces/signal_model_nanov15_withSyst_scaleOnly_elenaSyst.root'
            self.signal_ws_file = f'../signal_modelling/workspaces/signal_model_nanov15_withScaleSyst_IDSF.root'
        elif self.use_reweighting:
            self.signal_ws_file = f'../signal_modelling/workspaces/signal_model_withReweight_Categories{suffix}_nanov15.root'
        else:
            self.signal_ws_file = f'../signal_modelling/workspaces/signal_model_no_reweight{suffix}.root'
        
        # Luminosity and cross-section data
        # self.luminosity = 7.98 * 1e3  # pb-1
        # UPDATE BASED ON ERA

        # # 10%
        # lumi_by_era = {
        #     "2022" : 0.83,
        #     "2022EE" : 1.93,
        #     "2023" : 2.65,
        #     "2023BPix" : 1.27
        # }

        # 100%
        lumi_by_era = {
            "2022" : 7.73,
            "2022EE" : 26.62,
            "2023" : 14.54,
            "2023BPix" : 9.68,
        }

        self.luminosity = lumi_by_era[era] * 1e3  # pb-1
        # self.lumi_rescale = 58.9/7.98  # 22+23 lumi rescale wrt processed
        self.lumi_rescale = 1 #NOW PROCESSING 100% DATA
        
        print(f"Dataset creator initialized:")
        print(f"  Sample type: {'J/psi' if use_jpsi else 'MinBias'}")
        print(f"  Mass type: {'Reduced' if use_reduced_mass else 'Fitted'}")
        print(f"  Use reweighting: {use_reweighting}")
        print(f"  Use binned: {use_binned}")
        print(f"  Tag: {tag if tag else '(none)'}")
        print(f"  Input path: {self.filepath}")
        print(f"  Signal workspace: {self.signal_ws_file}")
        
    def set_reweighting(self, use_reweighting: bool):
        """Update the reweighting flag"""
        self.use_reweighting = use_reweighting
        print(f"Updated reweighting setting: {use_reweighting}")
        
    def setup_mass_variable(self) -> ROOT.RooRealVar:
        """Setup the shared mass variable from signal workspace"""
        print("Setting up shared mass variable...")
        
        # Check if mass variable already exists in workspace (from main analysis)
        existing_mass_var = self.workspace.var("mass")
        if existing_mass_var:
            print("  Using existing mass variable from shared workspace")
            return existing_mass_var
        
        # Open signal workspace to get mass variable definition
        if not os.path.exists(self.signal_ws_file):
            raise FileNotFoundError(f"Signal workspace not found: {self.signal_ws_file}")
            
        signal_file = ROOT.TFile.Open(self.signal_ws_file)
        signal_ws = signal_file.Get('w')
        
        if not signal_ws:
            raise ValueError(f"Workspace 'w' not found in {self.signal_ws_file}")
        
        # Get mass variable and setup for background analysis (following create_dataset.py pattern)
        m = signal_ws.var("mass_test")
        if not m:
            signal_file.Close()
            raise ValueError("Variable 'mass_test' not found in resonant background workspace")
            
        # Set up mass variable like in create_dataset.py
        m.SetName("mass")
        if self.fit_region:
            # If no_res flag is set, use only sideband range
            if self.no_res and self.fit_region.sidebands:
                all_sideband_mins = [sb[0] for sb in self.fit_region.sidebands]
                all_sideband_maxs = [sb[1] for sb in self.fit_region.sidebands]
                m.setMin(min(all_sideband_mins))
                m.setMax(max(all_sideband_maxs))
                
                # Set individual sideband ranges on the mass variable
                for i, (sb_min, sb_max) in enumerate(self.fit_region.sidebands):
                    m.setRange(f"sideband_{i}", sb_min, sb_max)
                    print(f"  Set sideband_{i} range: [{sb_min}, {sb_max}] GeV")
                
                print(f"  Mass range set to sideband coverage: [{min(all_sideband_mins)}, {max(all_sideband_maxs)}] GeV (--no_res)")
            else:
                m.setMin(self.fit_region.range[0])
                m.setMax(self.fit_region.range[1])
        else:
            print(f"  No fit region specified, using full range from signal workspace")
        
        nbins = getattr(self.fit_region, 'nbins', 450) if self.fit_region else 450
        m.setBins(nbins)

        # Import to workspace (single shared variable)
        self.workspace.Import(m, ROOT.RooCmdArg())
        mass_var_final = self.workspace.var("mass")
        
        signal_file.Close()
        print(f"  Mass variable setup: range [{mass_var_final.getMin()}, {mass_var_final.getMax()}] GeV")
        
        return mass_var_final
    
    def _check_category_conditions(self, category: CategoryConfig, cat_vars: Dict, j: int) -> bool:
        """Check if event passes category selection"""
        for var, ranges in category.cuts.items():
            if var in cat_vars:
                cat_var_value = cat_vars[var][j] if hasattr(cat_vars[var], '__len__') else cat_vars[var]
                range_check = any(
                    r[0] <= cat_var_value <= r[1] for r in ranges
                )
                if not range_check:
                    return False
        return True
        
    def create_dataset_from_files(self, mass_var: ROOT.RooRealVar) -> Dict[str, Any]:
        """Create RooDataSet from root files for each category using shared mass variable
        
        When use_data=True, creates both data and MinBias datasets:
        - data_obs{label} for actual data (used for combine)
        - data_obs{label}_minbias for MinBias (used for background modeling)
        """
        print("Creating datasets from files for all categories...")
        
        bin_width = mass_var.getBinning().averageBinWidth()

        # 1. Map dataset suffixes to target directory paths
        if self.use_jpsi:
            if isinstance(self.filepath, dict):
                # Maps e.g. _phi -> path/to/phi, _omega -> path/to/omega
                path_mapping = {f"_{bkg}": path for bkg, path in self.filepath.items()}
            else:
                path_mapping = {"_resonant": self.filepath}
        else:
            path_mapping = {"": self.filepath}

        datasets = {}
        minbias_datasets = {}
        
        n_files_data = 0
        n_files_minbias = 0
        category_events = {cat: 0 for cat in self.category_names}
        category_events_minbias = {cat: 0 for cat in self.category_names} if self.use_data else None

        # FIX: event duplication issue in early CMGRDF runs. Now fixed, but disambiguation kept for retrocompatibility.
        seen_events = set()
        seen_mass_values = set()

        # 2. Loop over the mapped paths
        for suffix, current_filepath in path_mapping.items():
            
            # Setup datasets for this specific path/suffix
            for category_name, category_config in self.categories.items():
                # Dataset name with category label (like signal modeling)
                dataset_name = f'data_obs{category_config.label}{suffix}'
                
                # Setup dataset arguments using shared mass variable
                dataset_args = [ROOT.RooArgSet(mass_var)]
                
                # Add weight variable if dataset not binned
                # When use_data=True, MinBias still needs weights for background modeling
                if not self.use_binned and self.use_reweighting:
                    weight_var_name = f"weight{category_config.label}"
                    if not self.workspace.var(weight_var_name): 
                        weight_var = ROOT.RooRealVar(weight_var_name, weight_var_name, 1)
                        self.workspace.Import(weight_var, ROOT.RooCmdArg())
                    dataset_args.append(ROOT.RooFit.WeightVar(self.workspace.var(weight_var_name)))
                    
                ds_key = f"{category_name}{suffix}"
                
                # Create main dataset (data if use_data=True, else MinBias)
                if self.use_binned:
                    datasets[ds_key] = ROOT.RooDataHist(dataset_name, dataset_name, *dataset_args)
                else:
                    datasets[ds_key] = ROOT.RooDataSet(dataset_name, dataset_name, *dataset_args)
                
                # If using data, also create MinBias dataset for background modeling
                if self.use_data:
                    minbias_name = f'data_obs{category_config.label}_minbias{suffix}'
                    if self.use_binned:
                        minbias_datasets[ds_key] = ROOT.RooDataHist(minbias_name, minbias_name, *dataset_args)
                    else:
                        minbias_datasets[ds_key] = ROOT.RooDataSet(minbias_name, minbias_name, *dataset_args)

            print(f"DEBUG: Starting to loop over files in directory: {current_filepath}")
            for filename in os.listdir(current_filepath):
                if not filename.endswith('.root'):
                    continue
                
                # skip temporary files
                if filename.startswith('.'):
                    print(f"  Skipping temporary file: {filename}")
                    continue

                # Determine file type
                is_data_file = "ParkingDoubleElectronLowMass" in filename
                
                # Skip logic:
                # - If NOT using data: skip data files (only process MinBias)
                # - If using data: process BOTH data and MinBias files
                if not self.use_data and is_data_file:
                    continue
                    
                print(f"  Processing: {filename} ({'DATA' if is_data_file else 'MinBias'})")
                file_path = os.path.join(current_filepath, filename)
                
                try:
                    root_file = ROOT.TFile.Open(file_path)
                    if not root_file or root_file.IsZombie():
                        print(f"    Warning: Cannot open {filename}")
                        continue
                        
                    tree = root_file.Get('Events')
                    if not tree:
                        print(f"    Warning: No 'Events' tree in {filename}")
                        root_file.Close()
                        continue
        
                    for branch in tree.GetListOfBranches():
                        print(f"  {branch.GetName()}", flush=True)

                    has_event_info = bool(tree.GetBranch("run")) and bool(tree.GetBranch("luminosityBlock")) and bool(tree.GetBranch("event"))

                    # Process entries
                    file_events = {cat: 0 for cat in self.category_names}
                    mass_branch = "DiElectron_fitted_mass_corrected" if self.corrected else "DiElectron_fitted_mass"

                    for i in range(tree.GetEntries()):
                        tree.GetEntry(i)

                        # Deduplicate only collision data events (MC cannot have duplicate events)
                        if is_data_file and has_event_info:
                            event_key = (int(tree.run), int(tree.luminosityBlock), int(tree.event))
                            if event_key in seen_events:
                                continue
                            seen_events.add(event_key)

                        # Calculate weight
                        weight = tree.weight * self.lumi_rescale * self.weight_multiplier
                        # weight = 1
                        
                        # Get category variables for this event
                        cat_vars = {}
                        for category_name, category_config in self.categories.items():
                            for var_name in category_config.cuts.keys():
                                if not hasattr(tree, var_name):
                                    raise ValueError(f"Variable '{var_name}' not found in tree. Rerun flow and save it.")
                                if var_name not in cat_vars:
                                    cat_vars[var_name] = getattr(tree, var_name)

                        for j, mass_val in enumerate(getattr(tree, mass_branch)):
                            # Determine which categories this event belongs to
                            event_categories = []
                            for category_name, category_config in self.categories.items():
                                if self._check_category_conditions(category_config, cat_vars, j):
                                    event_categories.append(category_name)
                            
                            # Add to appropriate datasets using shared mass variable
                            for category_name in event_categories:
                                if is_data_file and not has_event_info:
                                    mass_key = mass_val
                                    if mass_key in seen_mass_values:
                                        continue
                                    seen_mass_values.add(mass_key)
                                mass_var.setVal(mass_val)
                                if self.fit_region:
                                    if mass_val < self.fit_region.range[0] or mass_val > self.fit_region.range[1]:
                                        continue
                                    # If no_res is set, only include events in sideband regions
                                    if self.no_res and self.fit_region.sidebands:
                                        in_sideband = False
                                        for sb_min, sb_max in self.fit_region.sidebands:
                                            if sb_min <= mass_val <= sb_max:
                                                in_sideband = True
                                                break
                                        if not in_sideband:
                                            continue  # Skip events not in sidebands
                                
                                ds_key = f"{category_name}{suffix}"
                                
                                # Determine which dataset to fill based on file type
                                if self.use_data:
                                    if is_data_file:
                                        # Real data goes to main dataset (no weights for data)
                                        datasets[ds_key].add(ROOT.RooArgSet(mass_var))
                                    else:
                                        # MinBias goes to separate dataset for background modeling (with weights)
                                        args = [weight] if self.use_reweighting else []
                                        minbias_datasets[ds_key].add(ROOT.RooArgSet(mass_var), *args)
                                else:
                                    # When not using data, only MinBias is loaded -> goes to main dataset
                                    args = [weight] if self.use_reweighting else []
                                    datasets[ds_key].add(ROOT.RooArgSet(mass_var), *args)
                                
                                file_events[category_name] += 1
                            
                    for cat in self.category_names:
                        category_events[cat] += file_events[cat]
                        if self.use_data and not is_data_file:
                            category_events_minbias[cat] += file_events[cat]
                        
                    if is_data_file:
                        n_files_data += 1
                    else:
                        n_files_minbias += 1
                        
                    print(f"    Added events: {', '.join([f'{cat}={file_events[cat]}' for cat in self.category_names])}")
                    if self.use_data:
                        if is_data_file:
                            print(f"    Total DATA entries: {', '.join([f'{cat}={datasets[cat + suffix].numEntries()}' for cat in self.category_names])}")
                            print(f"      sum of entries: {', '.join([f'{cat}={datasets[cat + suffix].sumEntries()}' for cat in self.category_names])}")
                        else:
                            print(f"    Total MinBias entries: {', '.join([f'{cat}={minbias_datasets[cat + suffix].numEntries()}' for cat in self.category_names])}")
                            print(f"      sum of entries: {', '.join([f'{cat}={minbias_datasets[cat + suffix].sumEntries()}' for cat in self.category_names])}")
                    else:
                        print(f"    Total dataset entries: {', '.join([f'{cat}={datasets[cat + suffix].numEntries()}' for cat in self.category_names])}")
                        print(f"      sum of entries: {', '.join([f'{cat}={datasets[cat + suffix].sumEntries()}' for cat in self.category_names])}")

                    root_file.Close()
                    
                except Exception as e:
                    print(f"    Error processing {filename}: {e}")
                    continue
                    
        print(f"Dataset creation complete:")
        if self.use_data:
            print(f"  Data files processed: {n_files_data}")
            print(f"  MinBias files processed: {n_files_minbias}")
            print(f"\n  DATA (for combine):")
            for ds_key, ds in datasets.items():
                print(f"    {ds_key}: {ds.numEntries()} entries")
            print(f"\n  MinBias (for background modeling):")
            for ds_key, ds in minbias_datasets.items():
                print(f"    {ds_key}: {ds.numEntries()} dataset entries")
        else:
            print(f"  MinBias files processed: {n_files_minbias}")
            for ds_key, ds in datasets.items():
                print(f"  {ds_key}: {ds.numEntries()} dataset entries")
        
        # Import MinBias datasets to workspace when using data
        if self.use_data:
            for ds_key, ds in minbias_datasets.items():
                self.workspace.Import(ds, ROOT.RooCmdArg())
                print(f"  Imported {ds.GetName()} to workspace for background modeling")
        
        return datasets
        
    def import_resonant_background_templates(self) -> Dict[str, List[str]]:
        """Import all resonant background templates from workspace for each category"""
        print("Importing resonant background templates for all categories...")
        
        # Open resonant background workspace
        signal_file = ROOT.TFile.Open(self.signal_ws_file)
        print("DEBUG: signal file = ", signal_file)
        signal_ws = signal_file.Get('w')
        
        imported_models = {cat: [] for cat in self.category_names}
        
        # Import models for each category
        for category_name, category_config in self.categories.items():
            print(f"  Importing for category: {category_name}")
            
            # Find all models for this category (using category.label)

            ### pdfs were correctly saved starting from corrected datasets onwards
            ### before, they were saved in the workspace as objects: allGenericObjects have to be used
            pdf_list_function = "allPdfs" if self.corrected else "allGenericObjects"
            for model in getattr(signal_ws, pdf_list_function)():
                model_name = model.GetName()
                if model_name.startswith(f'model_test_M') and category_config.is_object_in_category(model_name):
                    # Parse model name to extract mass and variation
                    # Examples: model_test_cat_central_M3p1 -> Zd_M3.1_cat_central
                    #           model_test_cat_central_M3p1_scale_up -> Zd_M3.1_cat_central_scale_up
                    after_M = model_name.split("_M")[1]
                    parts = after_M.split("_")
                    mass_part = parts[0].replace("p", ".")
                    
                    # Check for systematic variation (last two parts are <variation>_up/down)
                    variation_suffix = ""
                    if len(parts) >= 3 and parts[-1] in ["up", "down"]:
                        # Has variation: take everything after mass as variation suffix
                        variation_suffix = "_" + "_".join(parts[1:])
                    
                    # Add era suffix at the very end (after category and variation)
                    new_name = f'Zd_M{mass_part}{category_config.label}{variation_suffix}_{self.era}'
                    
                    # Import with new name to single workspace
                    self.workspace.Import(model, ROOT.RooFit.RenameVariable(model_name, new_name))
                    imported_models[category_name].append(mass_part)
                    print(f"    Imported: {model_name} -> {new_name}")
                    
        signal_file.Close()
        
        # Remove duplicates and sort
        for category_name in self.category_names:
            imported_models[category_name] = sorted(list(set(imported_models[category_name])), key=float)
            print(f"  {category_name}: {len(imported_models[category_name])} templates")
        
        return imported_models
        
    def interpolate_efficiencies_xsecs(self, imported_models: Dict[str, List[str]], datasets: Dict[str, ROOT.RooDataSet]):
        """Interpolate and store efficiencies and cross-sections for each category"""
        print("Interpolating efficiencies and cross-sections for all categories...")

        print(f"DEBUG: interpolating xsec, effs for fit region {self.fit_region} (name: {self.fit_region.name if self.fit_region else 'none'})")
        
        # Use signal_folder_tag if available, otherwise use default
        signal_folder_tag = self.signal_folder_tag if self.signal_folder_tag else "260226"
        print(f"DEBUG: Using signal_folder_tag = {signal_folder_tag} for efficiency/xsec retrieval", flush=True)
        
        # Get efficiency functions (nominal + all available variations) for this era
        from utilities.get_signal_effs_xsecs import get_all_efficiency_functions, get_xsec_function, get_acceptance_function
        eff_results = get_all_efficiency_functions(use_old=False, era=self.era, folder_tag=signal_folder_tag)
        xsec_result = get_xsec_function(use_old=False, era=self.era, folder_tag=signal_folder_tag)
        acceptance_result = get_acceptance_function(era=self.era, folder_tag=signal_folder_tag)

        # eff_results = get_all_efficiency_functions(use_old=False, era=self.era, folder_tag="260807")
        # xsec_result = get_xsec_function(use_old=False, era=self.era, folder_tag="260807")
        # acceptance_result = get_acceptance_function(era=self.era, folder_tag="260807")

        # Dynamically determine available variations and create mapping
        # Map: variation_key -> (workspace_suffix, descriptive_name)
        available_keys = list(eff_results.keys())
        print(f"Available efficiency variations: {available_keys}")
        
        variation_mapping = {'nominal': ('', 'nominal')}  # Always have nominal
        
        # Check if using old naming (up/down) or new naming (electronID_*, trigger_*)
        if 'up' in available_keys and 'down' in available_keys:
            # Old naming: assume up/down are ID variations
            variation_mapping['up'] = ('_electronID_up', 'ID up')
            variation_mapping['down'] = ('_electronID_down', 'ID down')
            print("Using backward-compatible naming: 'up'/'down' → electronID variations")
        else:
            # New naming: use explicit variation names
            if 'electronID_up' in available_keys:
                variation_mapping['electronID_up'] = ('_electronID_up', 'electronID up')
            if 'electronID_down' in available_keys:
                variation_mapping['electronID_down'] = ('_electronID_down', 'electronID down')
            if 'trigger_up' in available_keys:
                variation_mapping['trigger_up'] = ('_trigger_up', 'trigger up')
            if 'trigger_down' in available_keys:
                variation_mapping['trigger_down'] = ('_trigger_down', 'trigger down')
            if 'reco_up' in available_keys:
                variation_mapping['reco_up'] = ('_reco_up', 'reco up')
            if 'reco_down' in available_keys:
                variation_mapping['reco_down'] = ('_reco_down', 'reco down')

            print(f"Using explicit naming: {list(variation_mapping.keys())}")
        
        # Extract functions and parameters for each available variation
        eff_funcs = {}
        eff_params = {}
        for var_key in variation_mapping.keys():
            eff_funcs[var_key] = eff_results[var_key]["fit_function"]
            eff_params[var_key] = eff_results[var_key]["fit_parameters"]
        
        xsec_func = xsec_result["fit_function"]
        xsec_params = xsec_result["fit_parameters"]
        acceptance_func = acceptance_result["fit_function"]
        acceptance_params = acceptance_result["fit_parameters"]
            
        # Calculate category fractions from inclusive dataset
        inclusive_events = datasets["inclusive"].sumEntries() if "inclusive" in datasets else 1.0
        print("      DEBUG: inclusive dataset =", datasets["inclusive"], flush=True)
        print("      DEBUG: inclusive events =", inclusive_events, flush=True)
        print("      DEBUG: sum of entries, num of entries in inclusive dataset =", datasets["inclusive"].sumEntries(), datasets["inclusive"].numEntries(), flush=True)
        category_fractions = {}
        for category_name in self.category_names:
            if category_name == "inclusive":
                category_fractions[category_name] = 1.0
            else:
                category_fractions[category_name] = datasets[category_name].sumEntries() / inclusive_events
        
        print("Category fractions:")
        for cat, frac in category_fractions.items():
            print(f"  {cat}: {frac:.4f}")
            
        # Create variables for each mass point and category
        for category_name, category_config in self.categories.items():
            masses = imported_models.get(category_name, [])
            print(f"DEBUG: interpolating for {category_name} masses: {masses}")
            
            for mass_str in masses:
                mass_val = float(mass_str)
                
                # Calculate cross-section (same for all variations)
                ### NOTE: ALREADY INCLUDES ACCEPTANCE!
                if len(xsec_params) > 0:
                    cross_section = xsec_func(mass_val, *xsec_params)
                else:
                    cross_section = xsec_func(mass_val)

                # Calculate acceptance (same for all variations)
                ### NOT APPLIED, only stored for limits later
                if len(acceptance_params) > 0:
                    acceptance = acceptance_func(mass_val, *acceptance_params)
                else:
                    acceptance = acceptance_func(mass_val)
                
                # Calculate efficiencies and expected events for all variations
                efficiencies = {}
                n_expected_values = {}
                
                for var_key in variation_mapping.keys():
                    # Calculate efficiency for this variation
                    if len(eff_params[var_key]) > 0:
                        efficiencies[var_key] = eff_funcs[var_key](mass_val, *eff_params[var_key])
                    else:
                        efficiencies[var_key] = eff_funcs[var_key](mass_val)
                    
                    # # clip efficiency to 1e-8 to avoid zero efficiency points
                    # efficiencies[var_key] = max(efficiencies[var_key], 1e-8)
                    
                    # Calculate expected events
                    n_expected_total = self.luminosity * efficiencies[var_key] * cross_section
                    n_expected_values[var_key] = n_expected_total * category_fractions[category_name]
                
                # Print debug info
                eff_str = ", ".join([f"eff_{variation_mapping[k][1]}={efficiencies[k]:.4f}" for k in variation_mapping.keys()])
                n_exp_str = ", ".join([f"N_exp_{variation_mapping[k][1]}={n_expected_values[k]:.1f}" for k in variation_mapping.keys()])
                print(f"  {category_name} M={mass_val} GeV: {eff_str}, xsec={cross_section:.3f} pb (with acceptance = {acceptance*100:.1f}%), frac={category_fractions[category_name]:.4f}", flush=True)
                print(f"    {n_exp_str}", flush=True)
                
                # Create RooRealVar for expected events - ALWAYS save nominal first (no suffix)
                norm_var_nominal = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_expected_{self.era}', 
                                                   f'Zd{category_config.label}_M{mass_str}_expected_{self.era}', 
                                                   n_expected_values['nominal'])
                self.workspace.Import(norm_var_nominal, ROOT.RooCmdArg())
                
                # Then save variations (with suffixes before era)
                for var_key, (ws_suffix, desc_name) in variation_mapping.items():
                    if var_key == 'nominal':
                        continue  # Already saved above
                    norm_var = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_expected{ws_suffix}_{self.era}', 
                                              f'Zd{category_config.label}_M{mass_str}_expected{ws_suffix}_{self.era}', 
                                              n_expected_values[var_key])
                    self.workspace.Import(norm_var, ROOT.RooCmdArg())
                
                # Also save efficiencies - nominal first (no suffix), then variations
                eff_var_nominal = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_efficiency_{self.era}', 
                                                 f'Zd{category_config.label}_M{mass_str}_efficiency_{self.era}', 
                                                 efficiencies['nominal'])
                eff_var_nominal.setConstant(True)
                self.workspace.Import(eff_var_nominal, ROOT.RooCmdArg())
            
                print(f"DEBUG: for era {self.era}, e.g. M3.8 has expected = {n_expected_values['nominal']:.1f}, ID up variation = {n_expected_values['electronID_up']}, ID down variation = {n_expected_values['electronID_down']} ", flush=True)
                
                for var_key, (ws_suffix, desc_name) in variation_mapping.items():
                    if var_key == 'nominal':
                        continue  # Already saved above
                    eff_var = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_efficiency{ws_suffix}_{self.era}', 
                                             f'Zd{category_config.label}_M{mass_str}_efficiency{ws_suffix}_{self.era}', 
                                             efficiencies[var_key])
                    eff_var.setConstant(True)
                    self.workspace.Import(eff_var, ROOT.RooCmdArg())

                xsec_var = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_xsec_{self.era}', f'Zd{category_config.label}_M{mass_str}_xsec_{self.era}', cross_section)
                xsec_var.setConstant(True)
                self.workspace.Import(xsec_var, ROOT.RooCmdArg())

                acceptance_var = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_acceptance_{self.era}', f'Zd{category_config.label}_M{mass_str}_acceptance_{self.era}', acceptance)
                acceptance_var.setConstant(True)
                self.workspace.Import(acceptance_var, ROOT.RooCmdArg())
                
                frac_var = ROOT.RooRealVar(f'Zd{category_config.label}_M{mass_str}_fraction_{self.era}', f'Zd{category_config.label}_M{mass_str}_fraction_{self.era}', category_fractions[category_name])
                frac_var.setConstant(True)
                self.workspace.Import(frac_var, ROOT.RooCmdArg())
            
    def add_resonant_normalizations(self, datasets: Dict[str, ROOT.RooDataSet]):
        """Add normalization variables for resonant backgrounds (J/psi, psi2s) for each category"""
        print("Adding resonant background normalizations for all categories...")
        
        # Calculate inclusive J/psi expected events
        n_jpsi_exp_total = self.luminosity  # pb-1
        n_jpsi_exp_total *= 5.352e5  # xsec * filter eff (/pb)
        n_jpsi_exp_total *= 5.971/100  # branching ratio Jpsi -> ee
        # TODO FIXME: retrieve efficiency dynamically from csv in input fw output folder
        n_jpsi_exp_total *= 0.677/100  # analyzer selection efficiency
        
        # Calculate category fractions
        inclusive_events = datasets["inclusive"].sumEntries() if "inclusive" in datasets else 1.0
        
        for category_name, category_config in self.categories.items():
            if category_name == "inclusive":
                category_fraction = 1.0
            else:
                category_fraction = datasets[category_name].sumEntries() / inclusive_events
                
            n_jpsi_exp = n_jpsi_exp_total * category_fraction
            
            # J/psi expected events (using category label) with era suffix
            norm_jpsi = ROOT.RooRealVar(f"jpsi{category_config.label}_expected_{self.era}", f"jpsi{category_config.label}_expected_{self.era}", n_jpsi_exp)
            self.workspace.Import(norm_jpsi, ROOT.RooCmdArg())
            
            # psi(2S) expected events (can be rescaled later) with era suffix
            norm_psi2s = ROOT.RooRealVar(f"psi2s{category_config.label}_expected_{self.era}", f"psi2s{category_config.label}_expected_{self.era}", n_jpsi_exp)
            self.workspace.Import(norm_psi2s, ROOT.RooCmdArg())
            
            print(f"  {category_name}: J/psi expected: {n_jpsi_exp:.1f}, psi(2S) expected: {n_jpsi_exp:.1f}")
        
    def add_data_normalization(self, datasets: Dict[str, ROOT.RooDataSet]):
        """Add normalization for the data for each category"""
        print("Adding data normalization for all categories...")
        
        for category_name, category_config in self.categories.items():
            # Get total data events for this category
            n_data = datasets[category_name].sumEntries()
            data_norm = ROOT.RooRealVar(f'data_obs{category_config.label}_expected_{self.era}', f'data_obs{category_config.label}_expected_{self.era}', n_data)
            self.workspace.Import(data_norm, ROOT.RooCmdArg())
            
            print(f"  {category_name}: {n_data:.1f} events")
        
    def create_full_dataset(self) -> str:
        """Main method to create the complete dataset for all categories"""
        print("="*60)
        print("CREATING DATASETS FOR ALL CATEGORIES")
        print("="*60)
        
        # Setup mass variable (single shared variable)
        mass_var = self.setup_mass_variable()
        
        # Create or use cached datasets
        if self.cached_datasets is not None:
            print("Using cached datasets...")
            datasets = {}
            # Import cached datasets to workspace
            for category_name, category_config in self.categories.items():
                
                # Determine expected suffixes dynamically based on config
                suffixes = [""]
                if self.use_jpsi:
                    # In __init__, self.filepath was assigned from fit_region.background_resonant_data
                    if isinstance(self.filepath, dict):
                        suffixes = [f"_{bkg}" for bkg in self.filepath.keys()]
                    else:
                        suffixes = ["_resonant"]
                        
                for suffix in suffixes:
                    dataset_name = f'data_obs{category_config.label}{suffix}'
                    ds_key = f"{category_name}{suffix}"
                    
                    if dataset_name in self.cached_datasets:
                        datasets[ds_key] = self.cached_datasets[dataset_name]
                        # Use safer getattr import to prevent PyROOT GC crashes
                        getattr(self.workspace, 'import')(datasets[ds_key], ROOT.RooCmdArg())
                        print(f"  Using cached {dataset_name}: {datasets[ds_key].numEntries()} entries")
                    else:
                        print(f"  Warning: Cached dataset {dataset_name} not found")
                    
                    # If using data, also load MinBias dataset for background modeling
                    if self.use_data:
                        minbias_name = f'data_obs{category_config.label}_minbias{suffix}'
                        if minbias_name in self.cached_datasets:
                            minbias_dataset = self.cached_datasets[minbias_name]
                            getattr(self.workspace, 'import')(minbias_dataset, ROOT.RooCmdArg())
                            print(f"  Using cached {minbias_name}: {minbias_dataset.numEntries()} entries")
                        else:
                            print(f"  Warning: Cached MinBias dataset {minbias_name} not found")
                            
            # Anchor to self to prevent garbage collection from stripping them from the workspace
            self._keepalive_datasets = datasets
        else:
            # Create datasets from files
            datasets = self.create_dataset_from_files(mass_var)
            
            print("DEBUG: datasets created. Applying cuts to mass", flush=True)

            # Apply mass cuts and import datasets to single workspace
            for ds_key, dataset in datasets.items():
                print("DEBUG: importing dataset", ds_key, "with", dataset.numEntries(), "entries", flush=True)
                self.workspace.Import(datasets[ds_key], ROOT.RooCmdArg())
            
        # Import resonant background templates
        imported_models = self.import_resonant_background_templates()

        # ---------------------------------------------------------
        # Only compute normalizations/fractions for the main dataset
        # ---------------------------------------------------------
        if not self.use_jpsi:
            # Interpolate efficiencies and cross-sections
            if any(imported_models.values()):
                print(f"DEBUG: datasets = {datasets}", flush=True)
                print(f"DEBUG: inclusive dataset = {datasets.get('inclusive', None)}", flush=True)
                self.interpolate_efficiencies_xsecs(imported_models, datasets)
                
            # Add resonant background normalizations
            self.add_resonant_normalizations(datasets)

            # Add data normalization
            self.add_data_normalization(datasets)
        
        # Save workspace
        output_file = None
        if not hasattr(self, '_using_shared_workspace') or not self._using_shared_workspace or self.use_jpsi:
            sample_suffix = "_data" if self.use_data else "_jpsi" if self.use_jpsi else "_minbias"
            mass_suffix = "_reducedMass" if self.use_reduced_mass else ""
            binning_suffix = "_binned" if self.use_binned else ""            
            reweight_suffix = "_reweight" if self.use_reweighting else "_noReweight"
            tag_suffix = f"_{self.tag}" if self.tag else ""
            
            output_file = self.output_dir / f"dataset{sample_suffix}{mass_suffix}{binning_suffix}{reweight_suffix}{tag_suffix}.root"
            self.workspace.writeToFile(str(output_file))
            print(f"Dataset workspace saved to: {output_file}")
        else:
            print("Dataset added to shared workspace (no separate file created)")
        
        print("="*60)
        print(f"DATASET CREATION COMPLETE")
        if output_file:
            print(f"Output file: {output_file}")
        else:
            print("Objects added to shared workspace")
            
        # Iterate over ds_keys dynamically to avoid KeyErrors
        for ds_key, dataset in datasets.items():
            n_entries = dataset.numEntries()
            print(f"  {ds_key}: {n_entries} entries")
        print("="*60)
        
        return str(output_file) if output_file else "shared_workspace"


def main():
    """Main function for command line usage"""
    parser = argparse.ArgumentParser(description='Create dataset for background modeling')
    parser.add_argument('--use_data', action='store_true', default=False,
                       help='Use real data sample instead of MinBias sample')
    parser.add_argument('--use_jpsi', action='store_true', default=False,
                       help='Use J/psi sample instead of MinBias sample')
    parser.add_argument('--use_reduced_mass', action='store_true', default=False,
                       help='Use reduced mass instead of fitted mass')
    parser.add_argument('--binned', action='store_true', default=False,
                       help='Use binned data (RooDataHist) instead of unbinned (RooDataSet)')
    parser.add_argument('--no_reweighting', action='store_true', default=False,
                       help='Disable reweighting (set weights to luminosity rescale only)')
    parser.add_argument('--withSyst', action='store_true', default=False,
                       help='Include systematic uncertainties (not implemented yet)')
    parser.add_argument('--tag', type=str, default="",
                       help='Tag to append to output files')
    parser.add_argument('--categories', nargs='+', default=None,
                       help='Categories to create (specify as key=value pairs, e.g. central="pt_1>20&&pt_2>20")')
    
    args = parser.parse_args()
    
    # Parse categories if provided
    categories = None
    if args.categories:
        from shared_config import parse_category_args
        categories = parse_category_args(args.categories)
    
    try:
        # Create dataset creator
        use_reweighting = not args.no_reweighting
        creator = DatasetCreator(
            use_data=args.use_data,
            use_jpsi=args.use_jpsi,
            use_reduced_mass=args.use_reduced_mass,
            with_systematics=args.withSyst,
            categories=categories,
            use_reweighting=use_reweighting,
            use_binned=args.binned,
            tag=args.tag
        )
        
        # Create datasets
        output_file = creator.create_full_dataset()
        
        print(f"\n✅ Dataset creation successful!")
        print(f"Output file: {output_file}")
        
    except Exception as e:
        print(f"\n❌ Dataset creation failed: {e}")
        import traceback
        traceback.print_exc()
        return 1
        
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
