#!/bin/bash
# ==============================================================================
# Master Workflow for Xee Sliding-Window Analysis (Tag: 261123, Chebyshev deg 3)
# ==============================================================================
# set -e

# # Setup CMSSW Release Environment if not already set
# if [ -z "$CMSSW_BASE" ]; then
#     source /cvmfs/cms.cern.ch/cmsset_default.sh
#     cd /eos/home-n/npalmeri/DiEleAnalyzer/combine/CMSSW_14_1_0_pre4/src
#     eval $(scram runtime -sh)
#     cd /eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan
# fi

export FOLDER_TAG="261123"
export TAG="envelope_allCorrections"
export DATASET_TAG="261106"
export SR_DEGREE_LOW=3
export SR_DEGREE_HIGH=4
export BASE_WEB="/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0"
export WINDOW_DEFS="cards/${FOLDER_TAG}/sliding_window_definitions/records.json"

mkdir -p logs/${FOLDER_TAG}
mkdir -p ${BASE_WEB}/cr_fits
mkdir -p ${BASE_WEB}/sliding_window_sr
mkdir -p ${BASE_WEB}/fits/sliding_window
mkdir -p ${BASE_WEB}/inclusive_allYears

echo "======================================================================"
echo ">> [STEP 0] Derive Sliding Window Signal Regions (95% DCB envelope)"
echo "======================================================================"

python3 scripts/utilities/derive_sliding_window_sr.py \
    --folder_tag ${FOLDER_TAG} \
    --dataset_folder_tag ${DATASET_TAG} \
    --out_plot_dir ${BASE_WEB}/sliding_window_sr \
    --plot

echo "======================================================================"
echo ">> [STEP 1] Preliminary Control Region Fits (omega_phi, charmonium, upsilon)"
echo "======================================================================"

python3 scripts/utilities/fit_cr_regions.py \
    --era all \
    --cr upsilon \
    --float_tails jpsi \
    --tail_variation 0.5 \
    --float_mean jpsi psi2s phi omega upsilon1s --mean_variation 0.2 0.2 0.4 0.4 0.5 \
    --float_sigma jpsi psi2s phi omega upsilon1s --sigma_variation 0.2 0.2 0.4 0.4 0.5 \
    --folder_tag ${FOLDER_TAG} \
    --cr_config scripts/utilities/cr_definitions_altCRupsilon.json \
    --dataset_folder_tag ${DATASET_TAG} \
    --out_plot_dir ${BASE_WEB}/cr_fits \
    --plot

# python3 scripts/utilities/fit_cr_regions.py \
#     --era all \
#     --cr upsilon \
#     --float_tails upsilon1s --tail_variation 0.1 \
#     --float_mean upsilon1s --mean_variation 0.1 \
#     --float_sigma upsilon1s --mean_variation 0.1 \
#     --folder_tag ${FOLDER_TAG} \
#     --dataset_folder_tag ${DATASET_TAG} \
#     --out_plot_dir ${BASE_WEB}/cr_fits \
#     --plot

# echo 1.3 > ${BASE_WEB}/cr_fits/.zoom

# python3 scripts/utilities/fit_cr_regions.py \
#     --era all \
#     --cr upsilon \
#     --folder_tag ${FOLDER_TAG} \
#     --dataset_folder_tag ${DATASET_TAG} \
#     --out_plot_dir ${BASE_WEB}/cr_fits \
#     --plot

echo ">> Preliminary CR fit plots generated at: ${BASE_WEB}/cr_fits/"

echo "======================================================================"
echo ">> [STEP 2] Build Sliding-Window Workspaces & Datacards (Chebyshev deg ${SR_DEGREE})"
echo "======================================================================"

python3 make_combine_workspace_slidingWindow_v2.py \
    --region all \
    --era all \
    --folder_tag ${FOLDER_TAG} \
    --dataset_folder_tag ${DATASET_TAG} \
    --window_definitions ${WINDOW_DEFS} \
    --tag ${TAG} \
    --sr_degree ${SR_DEGREE_HIGH} \
    --float_tails jpsi \
    --tail_variation 0.5 \
    --float_mean jpsi psi2s phi omega upsilon1s --mean_variation 0.2 0.2 0.4 0.4 0.5 \
    --float_sigma jpsi psi2s phi omega upsilon1s --sigma_variation 0.2 0.2 0.4 0.4 0.5 \
    --cr_config scripts/utilities/cr_definitions_altCRupsilon.json \
    --c1 upsilon --float_cr_bkg upsilon \
    --envelope \
    --plot_cr \
    --data --binned --withSyst \
    --jobs `nproc` > logs/${FOLDER_TAG}/workspace_creation_${TAG}_all.log

tail -n 10 logs/${FOLDER_TAG}/workspace_creation_${TAG}_all.log    

# python3 make_combine_workspace_slidingWindow_v2.py \
#     --region region0 \
#     --masses 0.4,0.5,0.6 \
#     --era all \
#     --folder_tag ${FOLDER_TAG} \
#     --dataset_folder_tag ${DATASET_TAG} \
#     --window_definitions ${WINDOW_DEFS} \
#     --tag ${TAG} \
#     --sr_degree ${SR_DEGREE_LOW} \
#     --float_tails jpsi \
#     --tail_variation 0.5 \
#     --float_mean jpsi psi2s phi omega upsilon1s --mean_variation 0.2 0.2 0.4 0.4 0.2 \
#     --float_sigma jpsi psi2s phi omega upsilon1s --sigma_variation 0.2 0.2 0.4 0.4 0.2 \
#     --envelope \
#     --data --binned --withSyst \
#     --jobs `nproc` &> logs/${FOLDER_TAG}/workspace_creation_${TAG}_r0_verylow.log

# tail -n 10 logs/${FOLDER_TAG}/workspace_creation_${TAG}_r0_verylow.log

echo "======================================================================"
echo ">> [STEP 3] Limits (AsymptoticLimits)"
echo "======================================================================"

python3 scripts/run_limits_parallel.py --cat inclusive \
    --tag ${TAG}_binned \
    --folder_tag ${FOLDER_TAG} \
    --eras 2022 2022EE 2023 2023BPix allYears \
    --regions region0 region1 region2 \
    --no_caching \
    --data \
    --unblind \
    --jobs `nproc` \
    --noGrid

python3 scripts/run_limits_parallel.py --cat inclusive \
    --tag ${TAG}_binned \
    --folder_tag ${FOLDER_TAG} \
    --fit_tag frozenTriggerNuisance \
    --freezeParameters CMS_eff_trigger_e \
    --setParameters CMS_eff_trigger_e=0 \
    --eras 2022 2022EE 2023 2023BPix allYears \
    --regions region0 region1 region2 \
    --no_caching \
    --data \
    --unblind \
    --jobs `nproc` \
    --noGrid

# for era in allYears; do
for era in 2022 2022EE 2023 2023BPix allYears; do
    python3 scripts/plot_limits_result.py \
        -i cards/${FOLDER_TAG}/cards_region0_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region1_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region2_data_${TAG}_binned \
        -c inclusive -r region0 region1 region2 \
        --era ${era} \
        --unblind \
        -o ${BASE_WEB}/inclusive_${era} &> ${BASE_WEB}/inclusive_${era}/limits_summary_all_regions.log || true

    python3 scripts/plot_limits_result.py \
        -i cards/${FOLDER_TAG}/cards_region0_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region1_data_${TAG}_binned cards/${FOLDER_TAG}/cards_region2_data_${TAG}_binned \
        -c inclusive -r region0 region1 region2 \
        --era ${era} \
        --tag frozenTriggerNuisance \
        --unblind \
        -o ${BASE_WEB}/inclusive_${era} &> ${BASE_WEB}/inclusive_${era}/limits_summary_all_regions_frozenTriggerNuisance.log || true
done

# Copy era limits to mu0 root level and generate all-regions combination
for era in 2022 2022EE 2023 2023BPix allYears; do
    cp -f ${BASE_WEB}/inclusive_${era}/mu_limit_results_region0_region1_region2.png ${BASE_WEB}/mu_limit_${era}.png 2>/dev/null || true
    cp -f ${BASE_WEB}/inclusive_${era}/mu_limit_results_frozenTriggerNuisance_region0_region1_region2.png ${BASE_WEB}/mu_limit_${era}.png 2>/dev/null || true
done

echo "======================================================================"
echo ">> [STEP 4] FitDiagnostics"
echo "======================================================================"
python3 scripts/run_diagnostics_parallel.py --cat inclusive \
    --folder_tag ${FOLDER_TAG} \
    --tag ${TAG}_binned \
    --regions region0 region1 region2 \
    --data --binned \
    --fitdiagnostics_only \
    --no_caching \
    --jobs `nproc` \
    --eras 2022 2022EE 2023 2023BPix allYears

python3 scripts/run_diagnostics_parallel.py --cat inclusive \
    --folder_tag ${FOLDER_TAG} \
    --tag ${TAG}_binned \
    --regions region0 region1 region2 \
    --data --binned \
    --multidim_only \
    --no_caching \
    --jobs `nproc` \
    --eras 2022 2022EE 2023 2023BPix

# python3 scripts/run_diagnostics_parallel.py --cat inclusive \
#     --folder_tag ${FOLDER_TAG} \
#     --tag ${TAG}_binned \
#     --regions region2 \
#     --data --binned \
#     --fitdiagnostics_only \
#     --no_caching \
#     --jobs `nproc` \
#     --eras 2022 2022EE 2023 2023BPix

for era in 2022 2022EE 2023 2023BPix; do
    cp -f ${BASE_WEB}/inclusive_${era}/s/sliding_window_fit_*.png ${BASE_WEB}/fits/sliding_window/ 2>/dev/null || true
    cp -f ${BASE_WEB}/inclusive_${era}/s/sliding_window_fit_*.pdf ${BASE_WEB}/fits/sliding_window/ 2>/dev/null || true
done
echo 1.3 > ${BASE_WEB}/fits/sliding_window/.zoom

python3 scripts/utilities/plot_envelope_indices.py \
        -i cards/${FOLDER_TAG}/cards_{region}_data_${TAG}_binned/ee \
        -o /eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0 \
        --regions region0 region1 region2 \
        --eras 2022 2022EE 2023 2023BPix

echo "======================================================================"
echo ">> [STEP 5] Significance Scan"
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
echo ">> [STEP 6] Goodness of fit test"
echo "======================================================================"

python3 scripts/run_gof_parallel__slidingWindow.py --cat inclusive \
                                    --folder_tag ${FOLDER_TAG} \
                                    --tag ${TAG}_binned \
                                    --regions region0 region1 region2 \
                                    --data --binned \
                                    --no_caching \
                                    --jobs `nproc` \
                                    --eras 2022 2022EE 2023 2023BPix

python3 scripts/run_gof_parallel__slidingWindow.py --cat inclusive \
                                    --folder_tag ${FOLDER_TAG} \
                                    --tag ${TAG}_binned \
                                    --regions region0 region1 region2 \
                                    --data --binned \
                                    --timeout 7200 \
                                    --jobs `nproc` \
                                    --eras allYears

echo "======================================================================"
echo ">> [STEP 7] Bias test"
echo "========================================= ============================="
python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 100 \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --fit_envelope \
                                                --eras allYears

# python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
#                                                 --folder_tag 261123 \
#                                                 --tag ${TAGn}_binned \
#                                                 --regions region0 region1 region2 \
#                                                 --ntoys 100 \
#                                                 --expectSignal 10 \
#                                                 --jobs `nproc` \
#                                                 --data --binned \
#                                                 --no_caching \
#                                                 --eras allYears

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

### frozen trigger test
python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --fit_tag frozenTriggerNuisance \
                                                --freezeParameters CMS_eff_trigger_e \
                                                --setParameters CMS_eff_trigger_e=0 \
                                                --fit_envelope \
                                                --regions region0 region1 region2 \
                                                --ntoys 100 \
                                                --expectSignal limits \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --no_caching \
                                                --eras allYears                                                

### debugging tests
python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 40 \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --no_caching \
                                                --fit_envelope \
                                                --eras 2022

python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 40 \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --plot_only \
                                                --fit_envelope \
                                                --eras 2022

python3 scripts/run_bias_test__slidingWindow.py --cat inclusive \
                                                --folder_tag ${FOLDER_TAG} \
                                                --tag ${TAG}_binned \
                                                --regions region0 region1 region2 \
                                                --ntoys 40 \
                                                --jobs `nproc` \
                                                --data --binned \
                                                --fit_envelope \
                                                --plot_only --debug-masses 6.2 \
                                                --eras 2022
                                                
echo "======================================================================"
echo ">> [STEP 8] Coverage Test"
echo "======================================================================"
# Evaluates 95% CLs coverage for injected signal r = expected limit
python3 scripts/run_coverage_test__slidingWindow.py --cat inclusive \
                                                    --folder_tag ${FOLDER_TAG} \
                                                    --tag ${TAG}_binned \
                                                    --regions region0 region1 region2 \
                                                    --ntoys 100 \
                                                    --mass 0.4,0.5,0.6 \
                                                    --no_caching \
                                                    --expectSignal limits \
                                                    --timeout 3600 \
                                                    --jobs `nproc` \
                                                    --eras allYears

# Optional: Coverage test with frozen trigger nuisance
# python3 scripts/run_coverage_test__slidingWindow.py --cat inclusive \
#                                                     --folder_tag ${FOLDER_TAG} \
#                                                     --tag ${TAG}_binned \
#                                                     --fit_tag frozenTriggerNuisance \
#                                                     --freezeParameters CMS_eff_trigger_e \
#                                                     --setParameters CMS_eff_trigger_e=0 \
#                                                     --regions region0 region1 region2 \
#                                                     --ntoys 200 \
#                                                     --expectSignal limits \
#                                                     --jobs `nproc` \
#                                                     --eras allYears

echo "======================================================================"
echo ">> [STEP 8] Coverage Test (Astra Section 5.3 replication)"
echo "======================================================================"

python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc`
python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc` --breakdown #stat/syst
python3 scripts/run_nll_scan__slidingWindow.py --folder-tag ${FOLDER_TAG} --jobs `nproc` --envelope-scan #freeze to each envelope function

echo "======================================================================"
echo ">> [STEP 9] Impacts"
echo "======================================================================"

python3 scripts/run_impacts.py --folder-tag ${FOLDER_TAG} --eras 2022 2022EE 2023 2023BPix allYears

echo "======================================================================"
echo ">> Done! All outputs stored under: ${BASE_WEB}"
echo "======================================================================"

##### individual fit debugging

mkdir -p /eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/fits/zoom

for era in 2022 2022EE 2023 2023BPix; do 
    for mass in 4.7 4.8 4.9 5.0 5.1 5.2; do
        python3 scripts/utilities/plot_fit_debug__slidingWindow.py \
            --f /eos/home-n/npalmeri/DiEleAnalyzer/Xee_fits/sensitivity_scan/cards/${FOLDER_TAG}/cards_region1_data_${TAG}_binned/ee/${mass}/fitDiagnostics_inclusive_${era}.root \
            -m ${mass} \
            --era ${era} \
            --xmin 4.4 \
            --legend_xmin 0.15 --legend_ymin 0.65 \
            --no_components \
            -o /eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/fits/zoom
    done
done

echo 1.3 > /eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/fits/zoom/.zoom



### limit comparison wrt previous fit approach
python3 scripts/plot_limits_comparison.py \
    --input_folders "261021/fitDiagnostics_grid_data_envelope_allCorrections_binned/mu0/inclusive_allYears" \
                    "${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    --region region0 region1 region2 \
    --labels "Nominal" "Sliding window" \
    --ratio --ratio_observed_only --ratio_ylim 0 2 \
    -m \
    --unblind \
    --tag "compare_${FOLDER_TAG}"

### limit comparison wrt frozen trigger SF approach
python3 scripts/plot_limits_comparison.py \
    --input_folders "${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
                    "${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    --fit_tags "" frozenTriggerNuisance \
    -o "/eos/home-n/npalmeri/www/DiElectron/sensitivity/${FOLDER_TAG}/fitDiagnostics_grid_data_${TAG}_binned/mu0/inclusive_allYears" \
    --region region0 region1 region2 \
    --labels "Nominal" "Frozen trigger nuisance" \
    --ratio --ratio_observed_only --ratio_ylim 0 2 \
    -m \
    --unblind \
    --tag "compare_frozenTriggerNuisance"