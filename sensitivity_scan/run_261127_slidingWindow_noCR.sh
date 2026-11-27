#!/bin/bash
# ==============================================================================
# Master Workflow for Xee Sliding-Window Analysis (Tag: 261127, Chebyshev deg 3)
# ==============================================================================
# set -e

# # Setup CMSSW Release Environment if not already set
# if [ -z "$CMSSW_BASE" ]; then
#     source /cvmfs/cms.cern.ch/cmsset_default.sh
#     cd /eos/home-n/npalmeri/DiEleAnalyzer/combine/CMSSW_14_1_0_pre4/src
#     eval $(scram runtime -sh)
#     cd /eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan
# fi

export FOLDER_TAG="261127"
export DATASET_TAG="261106"
export SR_DEGREE_LOW=3
export SR_DEGREE_HIGH=4
export TAG="envelope_allCorrections"
export BASE_WEB="/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0"
export WINDOW_DEFS="cards/${FOLDER_TAG}/sliding_window_definitions/records.json"

mkdir -p logs/${FOLDER_TAG}
mkdir -p ${BASE_WEB}/cr_fits
mkdir -p ${BASE_WEB}/sliding_window_sr
mkdir -p ${BASE_WEB}/fits/sliding_window
mkdir -p ${BASE_WEB}/inclusive_allYears

# echo "======================================================================"
# echo ">> [STEP 0] Derive Sliding Window Signal Regions (95% DCB envelope)"
# echo "======================================================================"

# python3 scripts/utilities/derive_sliding_window_sr.py \
#     --folder_tag ${FOLDER_TAG} \
#     --dataset_folder_tag ${DATASET_TAG} \
#     --out_plot_dir ${BASE_WEB}/sliding_window_sr \
#     --plot

# echo "=============================================================="
# echo ">> [STEP 1] Build Sliding-Window Workspaces & Datacards"
# echo "=============================================================="

# python3 make_combine_workspace_slidingWindow_v2.py \
#     --region all \
#     --era all \
#     --folder_tag ${FOLDER_TAG} \
#     --dataset_folder_tag ${DATASET_TAG} \
#     --window_definitions ${WINDOW_DEFS} \
#     --tag ${TAG} \
#     --sr_degree ${SR_DEGREE_HIGH} \
#     --float_mean jpsi psi2s phi omega upsilon1s --mean_variation 0.2 0.2 0.4 0.4 0.5 \
#     --float_sigma jpsi psi2s phi omega upsilon1s --sigma_variation 0.2 0.3 0.4 0.4 0.5 \
#     --cr_config scripts/utilities/JpsiCRchecks/cr_definitions_configD.json \
#     --c1 omega_phi charmonium upsilon --float_cr_bkg omega_phi charmonium upsilon \
#     --envelope \
#     --no_cr \
#     --data --binned --withSyst \
#     --jobs `nproc` > logs/${FOLDER_TAG}/workspace_creation_${TAG}_all.log

# tail -n 10 logs/${FOLDER_TAG}/workspace_creation_${TAG}_all.log

# echo "======================================================================"
# echo ">> [STEP 2] Limits (AsymptoticLimits)"
# echo "======================================================================"

# python3 scripts/run_limits_parallel.py --cat inclusive \
#     --tag ${TAG}_binned \
#     --folder_tag ${FOLDER_TAG} \
#     --eras 2022 2022EE 2023 2023BPix allYears \
#     --eras allYears \
#     --regions region0 region1 region2 \
#     --no_caching \
#     --data \
#     --unblind \
#     --jobs `nproc` \
#     --noGrid

# for era in 2022 2022EE 2023 2023BPix allYears; do
#     python3 scripts/plot_limits_result.py \
#         -i cards/${FOLDER_TAG}/cards_region0_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region1_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region2_data_${TAG}_binned \
#         -c inclusive -r region0 region1 region2 \
#         --era ${era} \
#         --unblind \
#         -o ${BASE_WEB}/inclusive_${era} &> ${BASE_WEB}/inclusive_${era}/limits_summary_all_regions.log || true
# done

# # Copy era limits to mu0 root level and generate all-regions combination
# for era in 2022 2022EE 2023 2023BPix allYears; do
#     cp -f ${BASE_WEB}/inclusive_${era}/mu_limit_results_region0_region1_region2.png ${BASE_WEB}/mu_limit_${era}.png 2>/dev/null || true
# done

# echo "======================================================================"
# echo ">> [STEP 3] FitDiagnostics"
# echo "======================================================================"

python3 scripts/run_diagnostics_parallel.py --cat inclusive \
    --folder_tag ${FOLDER_TAG} \
    --tag ${TAG}_binned \
    --regions region0 region1 region2 \
    --data --binned \
    --fitdiagnostics_only \
    --no_caching \
    --jobs `nproc` \
    --eras 2022 2022EE 2023 2023BPix allYears

for era in 2022 2022EE 2023 2023BPix; do
    cp -f ${BASE_WEB}/inclusive_${era}/s/sliding_window_fit_*.png ${BASE_WEB}/fits/sliding_window/ 2>/dev/null || true
    cp -f ${BASE_WEB}/inclusive_${era}/s/sliding_window_fit_*.pdf ${BASE_WEB}/fits/sliding_window/ 2>/dev/null || true
done
echo 1.3 > ${BASE_WEB}/fits/sliding_window/.zoom

echo "======================================================================"
echo ">> [STEP 8] Bias test"
echo "======================================================================"

python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 100 \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --fit_envelope \
                                                --eras allYears

python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 100 \
                                                --expectSignal limits \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --fit_envelope \
                                                --no_caching \
                                                --eras allYears

echo "======================================================================"
echo ">> [STEP 4] Significance Scan"
echo "======================================================================"

python3 scripts/run_pvalue_scan.py \
    --folder-tag ${FOLDER_TAG} \
    --fit-tag ${TAG} \
    --observed --significance \
    --no_caching --signed --resolve_overlap \
    --sliding_window

python3 scripts/run_pvalue_scan.py \
    --folder-tag ${FOLDER_TAG} \
    --fit-tag ${TAG} \
    --observed \
    --resolve_overlap \
    --sliding_window

echo "======================================================================"
echo ">> [STEP 5] Goodness of fit test"
echo "======================================================================"

python3 scripts/run_gof_parallel__slidingWindow.py --cat inclusive \
                                    --folder_tag ${FOLDER_TAG} \
                                    --tag ${TAG}_binned \
                                    --regions region0 region1 region2 \
                                    --data --binned \
                                    --no_caching \
                                    --jobs `nproc` \
                                    --eras 2022 2022EE 2023 2023BPix

echo "======================================================================"
echo ">> [STEP 6] NLL"
echo "======================================================================"

python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc`
python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc` --breakdown #stat/syst
# python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc` --envelope-scan #freeze to each envelope function

echo "======================================================================"
echo ">> [STEP 7] Impacts"
echo "======================================================================"

python3 scripts/run_impacts.py --folder-tag ${FOLDER_TAG} --eras 2022 2022EE 2023 2023BPix allYears

###########################################
##### COMPARISON PLOTS WRT FITS W/ CR #####
###########################################

### limit comparison wrt frozen trigger SF approach
python3 scripts/plot_limits_comparison.py \
    --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears" \
                    "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_allYears" \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    --region region0 region1 region2 \
    --labels "Nominal" "No CRs included" \
    --ratio --ratio_observed_only --ratio_ylim 0 2 \
    --ymax 1e2 \
    -m \
    --unblind \
    --tag "compare_CRs"

### fit comparison for a few points
mkdir -p /eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison
echo 1.3 > /eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison/.zoom

###### by era
for era in 2022 2022EE 2023 2023BPix; do
    python3 scripts/plot_fit_debug_comparison__slidingWindow.py \
        --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_${era}" \
                        "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_${era}" \
        -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison" \
        --labels "Nominal" "No CRs" \
        -m 1.3,2.0,2.5,4.1,4.6,5.9,7.5,8.7,9.0 \
        --tag "compare_CRs"
done

###### allYears combined
mkdir -p /eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison_allYearsProjected
echo 1.3 > /eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison_allYearsProjected/.zoom

for era in allYears; do
    python3 scripts/plot_fit_debug_comparison__slidingWindow.py \
        --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_${era}" \
                        "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_${era}" \
        -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits/comparison_allYearsProjected" \
        --labels "Nominal" "No CRs" \
        -m 1.3,2.0,2.5,4.1,4.6,5.9,7.5,8.7,9.0 \
        --tag "compare_CRs"
done

### full best-fit r comparison
python3 scripts/plot_r_comparison.py \
    --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears" \
                    "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_allYears" \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/fits" \
    --labels "Nominal" "No CRs" \
    --tag "compare_CRs"

### pvalue comparison
python3 scripts/plot_pvalue_comparison.py \
    --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears" \
                    "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_allYears" \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    --labels "Nominal" "No CRs included" \
    --era allYears \
    --signed \
    --ratio \
    --tag "compare_CRs"

### nll comparison
python3 scripts/plot_nll_comparison.py \
    --input_folders "261123/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears" \
                    "261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/inclusive_allYears" \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/261127/fitDiagnostics_grid_data_envelope_configD1_full_allCorrections_binned/mu0/nll_scans/comparison" \
    --labels "Nominal" "No CRs" \
    -m 0.5,1.3,1.9,2.6,4.8,5.8,7.1,8.4 \
    --tag "compare_CRs"