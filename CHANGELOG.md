# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This project does not yet use semantic-release automation or a machine-readable package version.

## [0.6.0] - 2026-12-02

### Added

- Component 4 Batch 2.2 — Expanded dataset and MLP Deep Ensemble validation:
    - Expanded dataset: 20,349 examples generated from 100 trajectories with high orbital diversity (`a ∈ [1.0, 4.0] AU`, `e ∈ [0.0, 0.7]`, `inc ∈ [0°, 25°]`).
    - MLP Deep Ensemble: 5-member ensemble architecture with independent training seeds and robust checkpointing.
    - Evaluation: Improved position and velocity prediction accuracy over original Batch 2 models, confirming mitigation of distribution shift.
    - Validation: Diagnostic suite for calibration (disagreement vs error) and prediction performance stratified by time offset.
    - Docs: `docs/component-4-batch-2-2-expanded-dataset.md` with full validation report.

### Changed

- `pyproject.toml`, `README.md` and `CHANGELOG.md`: project version updated from 0.5.0 to 0.6.0.
- Component status: Component 4 Batch 2.2 expanded dataset generation and ensemble validation complete.


### Added

- Component 3 Phase 4 — Reproducible multi-start candidate generation (`src/orbit_discovery/component3/candidates.py`): `run_multi_start_estimation()` with seeded Gaussian perturbations around the Phase 3D best-fit state; deterministic RNG; candidate validation (finite state, finite metrics, convergence boolean, Jacobian rank exactly 6, positive DOF, reduced chi-square < threshold); deterministic ranking by reduced chi-square / chi-square / start index; duplicate detection and greedy deduplication; retention limit; complete audit record (one per start); JSON-compatible serialization with `allow_nan=False`. Ground-truth isolation enforced. `tests/test_component3_candidates.py`: ~80 tests.
- Component 3 Phase 5B — Local linearized uncertainty estimation via SVD (`src/orbit_discovery/component3/uncertainty.py`): physical Cartesian covariance `P_phys = diag(s) @ V diag(1/sigma^2) V.T @ diag(s)` with parameter scaling `s = [1, 1, 1, 2π, 2π, 2π]`; condition number, numerical rank, degrees of freedom (`n_valid_scalar_residuals - 6`); invalid-result reasons (non-converged, invalid Jacobian, insufficient DOF, rank-deficient, singular-value failure, non-finite covariance). `tests/test_component3_uncertainty.py`: 13 tests.
- Component 3 Phase 5C — Candidate ensemble diagnostics (`src/orbit_discovery/component3/candidate_diagnostics.py`): per-coordinate spread, pairwise distances, complete-linkage clustering, cluster representatives and internal distances, assessment (insufficient_candidates / single_compact_group / multiple_separated_groups / broadly_dispersed / no_candidates). `tests/test_component3_candidate_diagnostics.py`: ~40 tests including repair of the broken diagnostics test collection defect.
- Component 3 Phase 6 — CLI integration (`src/orbit_discovery/cli/cmd_estimate.py`): `orbit estimate` subcommand integrating the full Component 3 pipeline — load observations, best-fit estimation, local uncertainty diagnostics, multi-start candidate generation, candidate ensemble diagnostics, structured JSON output (`allow_nan=False`), exit codes 0 = success / 1 = pipeline failure / 2 = serialization error. `tests/test_cli_phase6_integration.py`.
- Component 3 Phase 7 — Scientific validation and regression (`tests/test_component3_phase7_regression.py`): end-to-end integration regression tests covering exact-start pipeline consistency, perturbed-start recovery to machine precision (~1e-13 AU), noisy observations, and sparse observations. Docs: `docs/component-3/PHASE_7_VALIDATION.md`.
- Component 3 Phase 8 audit complete — acceptance decision APPROVED; all 457 tests pass.

### Changed

- `pyproject.toml`, `README.md` and `CHANGELOG.md`: project version updated from 0.4.1 to 0.5.0.
- Component 3 phase status: Phases 4–5 (candidate generation, uncertainty, ensemble diagnostics) moved from pending to implemented/tested/released; Phase 6 CLI integration added; Phase 7 validation complete; Components 4–5 remain pending.

### Documentation

- `docs/component-3/PHASE_4_DESIGN.md`: Phase 4 multi-start candidate generation design record.
- `docs/component-3/PHASE_7_VALIDATION.md`: Phase 7 scientific validation results with measured validation metrics.

## [0.4.0] - 2026-11-13

### Added

- Component 3 Phase 3B — Residual calculation: `src/orbit_discovery/component3/residuals.py` implementing wrapped right-ascension residuals (branch-cut at RA = 0/360), declination residuals (no wrapping), tangent-plane RA weighting with cos(dec) applied exactly once using the observed declination as the fixed reference, degrees-to-arcseconds conversion, normalization by `sigma_ra_cosdec_arcsec` / `sigma_dec_arcsec`, fixed residual-vector structure over pole-retained observations, pole screening (`|cos(dec)| >= 1e-12`), and the chi-square objective `chi2 = r^T r`. NumPy-only; no optimizer, no estimator, no forward-model change, no new dependencies, no ground-truth access.
- Focused tests `tests/test_component3_residuals.py`: 57 tests covering RA wraparound, declination difference, pole screening, residual weighting, arcsec conversion, cos(dec)-not-double-applied, chi-square, angular-input validation, declination bounds, invalid pole thresholds, all-observations-excluded rejection, empty/NaN/infinite chi-square rejection, hand-calculated chi-square cross-check, and an integration test combining RA wraparound with the observed-dec cosine correction.

### Changed

- `pyproject.toml`, `README.md` and `CHANGELOG.md`: project version updated from 0.3.0 to 0.4.0.
- Component 3 phase status: Phase 1 (observation loader and state model) and Phase 2 (trial-orbit propagation and observation prediction) complete; Phase 3 design (Phase 3A) approved; Phase 3B (residual calculation) implemented, hardened, tested and approved; Phase 3C (optimizer implementation) not started; Phases 4–8 pending.

### Documentation

- `docs/component-3/PHASE_3_DESIGN.md`: Phase 3A design status updated to approved; Phase 3B residual implementation recorded.
- `docs/BUILD_ROADMAP.md`: version history (Section 13) append-only row added for project version 0.4.0.

## [0.3.0] - 2026-11-13

### Added

- Component 3 Phase 1 — Observation loader and state model: `src/orbit_discovery/component3/` package with `models.py`, `loader.py`, `__init__.py`, focused tests `tests/test_component3_phase1.py` (18 tests).
- Component 3 Phase 2 — Trial-orbit propagation and observation prediction: `dynamics.py` (`build_trial_simulation`, `propagate_trial_state`, `propagate_trial_state_single`), `observation_model.py` (`predict_apparent_coordinates`, `predict_from_orbit_state`, `reconstruct_observer_config`, `get_obliquity_deg`), focused tests `tests/test_component3_phase2.py` (23 tests).
- Docs: `docs/component-3/` with Phase 1, Phase 2, scientific verification, and Diagnostics 1–4 (C2 vs C3 prediction, C1 vs C3 planetary state, initial-state preservation, long-span stability).
- Declination denominator fix in `src/orbit_discovery/component2_observations/observer.py`: `calculate_sky_coordinates` now uses `sqrt(x_eq^2 + y_eq^2)` (equatorial denominator) instead of `sqrt(x^2 + y^2)` (ecliptic denominator).
- `tests/test_component2_observer.py`: added `CalculateSkyCoordinatesRegressionTests` validating declination against `frames.calculate_ra_dec`.

### Changed

- `pyproject.toml`, `README.md` and `CHANGELOG.md`: project version updated from 0.2.2 to 0.3.0.
- `README.md`: rewritten to reflect v0.3.0 state — C1/C2 implemented and integrated, C3 Phase 1–2 implemented and verified, Component 3 Phase 3 not started, Components 4–5 not implemented.

### Fixed

- `src/orbit_discovery/component2_observations/observer.py`: `calculate_sky_coordinates()` declination now uses the equatorial denominator `sqrt(x_eq^2 + y_eq^2)`, matching `frames.calculate_ra_dec`. RA was already correct.

### Documentation

- `docs/component-3/PHASE_1_IMPLEMENTATION.md`, `PHASE_2_IMPLEMENTATION.md`, `PHASE_2_SCIENTIFIC_VERIFICATION.md`: C3 implementation status and verification records.
- `docs/component-3/DIAGNOSTIC_1_C2_VS_C3_PREDICTION_COMPARISON.md`: C3 forward model matches C2 `calculate_sky_coordinates` and C2 frames reference at floating-point tolerance (32 samples).
- `docs/component-3/DIAGNOSTIC_2_C1_VS_C3_PLANETARY_STATE_COMPARISON.md`: C3 planetary initial conditions and propagated states match C1 numerically for the standard circular-coplanar configuration.
- `docs/component-3/DIAGNOSTIC_3_INITIAL_STATE_PRESERVATION.md`: C3 preserves supplied 6D heliocentric asteroid states at tolerance 1e-12 AU / 1e-12 AU/yr for all 5 test states; short propagation to 0.001 yr remains finite.
- `docs/component-3/DIAGNOSTIC_4_LONG_SPAN_STABILITY.md`: 10-year C3 REBOUND/IAS15 integration stable; energy max relative drift ≤ 9.24e-16, angular momentum max relative drift ≤ 3.80e-16; all states finite; cross-run consistency within round-off.

## [0.2.2] - 2026-11-13

### Added

- Added `tests/test_end_to_end_integration.py` covering all 8 required C1→C2 end-to-end scenarios plus 2 extras (propagate_state single epoch, orbital element round trip): 10/10 pass.
- Added `docs/STAGE_2.7_COMPLETION_REPORT.md` documenting the verified Stage 2.7 end-to-end integration results.
- Added `docs/STAGE_2.7.1_VERIFICATION_REPORT.md` documenting the Stage 2.7.1 physical-consistency audit and defect remediation.

### Changed

- `pyproject.toml`, `README.md` and `CHANGELOG.md`: project version updated from 0.2.0 to 0.2.2.
- `README.md`: rewritten to reflect the current actual state — C1/C2 implemented and integrated, Stage 2.7.1 physical-consistency correction documented, Components 3–5 not implemented.

### Fixed

- Gravitational parameter consistency correction (Defect D-1): downstream analytic modules now use `MU_REBOUND = 39.476926421373`, matching C1's REBOUND `sim.G` with units `(yr, AU, Msun)`; previously these modules declared `MU = 1.0`, which disagreed with C1's actual propagation.
  - `src/orbit_discovery/core/orbital_elements.py`: vis-viva energy, eccentricity vector and perifocal velocity now use `MU_REBOUND`; element-conversion round trip now exact at machine precision (~4.4e-16 AU).
  - `src/orbit_discovery/component2_observations/observer.py`: observer velocity changed from `sqrt(1.0 / r)` to `sqrt(MU_REBOUND / r)`; at r=1 AU this is 6.283 AU/yr (previously 1.000 AU/yr).
  - `src/orbit_discovery/component2_observations/prediction.py`: `MU_REBOUND` declared and documented (computations propagate through REBOUND directly).
  - `src/orbit_discovery/core/interpolation_validation.py`: `MU_REBOUND` declared and documented.
- `src/orbit_discovery/component2_observations/c5_loader.py`: fixed syntax corruption (literal escape sequences in module docstring) that caused `SyntaxError`.
- `src/orbit_discovery/component2_observations/prediction.py`: wrapped trajectory positions/velocities with `np.asarray()` to handle Python-list inputs (Defect 2).
- `src/orbit_discovery/core/propagation.py`: `propagate_multi()` now interpolates inside the trajectory span and integrates beyond it (Defect 3); `propagate_from_trajectory()` integrates from the first trajectory sample at t=0 directly to the target beyond-span time (Defect 4).
- `tests/test_component2_generator.py`: fixed `GeneratorSignatureAndConstantTests` inheritance and column-order assertion.
- `tests/test_observation_output.py`: validates ground truth from the separate `ground_truth.json` instead of `true_*` columns in the observation CSV.

### Documentation

- `docs/BUILD_ROADMAP.md`: Section 2.7 gap table updated to mark truth separation, observation schema, propagation and state↔elements conversion as complete/verified; version history (Section 13) append-only row added for 0.2.2.

## [0.2.0] - Unreleased

Initial documented prototype baseline. No earlier changelog exists, and no dated release event was recorded for this version. This entry describes the repository state at baseline preparation; it does not claim that the listed capabilities were added by the documentation changes in this commit.

### Added

- Documented the existing Component 1 configurable N-body simulator:
  - REBOUND/IAS15 integration with the Sun, Mercury, Venus, Earth and Jupiter;
  - synthetic asteroid initial conditions from orbital elements;
  - trajectory CSV, configuration copy, run metadata and trajectory plots.
- Documented the existing Component 2 synthetic observation generator:
  - fixed-cadence observation scheduling;
  - idealized circular observer model;
  - ecliptic-to-equatorial conversion and RA/Dec calculation;
  - seeded independent Gaussian angular noise;
  - observation CSV and metadata output.
- Documented the three synthetic scenarios: standard, eccentric and inclined.
- Retained reference trajectories, observation datasets and validation artefacts for the 0.2.0 baseline.
- Added `README.md` with verified commands, current status, assumptions and limitations.
- Added `docs/development/DATA_VERSIONING_POLICY.md`.
- Added `docs/development/BASELINE_0.2.0.md`.

### Changed

- Prepared the repository for its first Git publication while preserving the 0.2.0 prototype as a baseline.
- Replaced the broad data ignore rules with path-specific rules for generated figures.
- Clarified that Components 3, 4 and 5 are planned and not implemented.
- Linked the existing codebase analysis and refactoring plan from the project README.

### Fixed

- Corrected `.gitignore` so that scientific JSON configurations, metadata, observation tables, trajectories and validation CSVs are no longer globally ignored.
- Corrected repository documentation paths that referred to the former `prototype-1/code` directory.
- Removed the outdated pending-rename instructions from the codebase analysis.

### Known limitations

- No orbit estimation, candidate-orbit generation or uncertainty quantification.
- No active observation selection or schedule evaluation.
- No absolute astronomical epoch; observation times are elapsed simulation times.
- Linear interpolation is used for observation positions; the measured median/maximum difference from cubic Hermite is approximately 0.223″/1.731″.
- No light-time correction, aberration, topocentric parallax, precession/nutation or relativistic deflection.
- No solar-elongation or visibility filtering; approximately 25.6% of current observation epochs have elongation below 30°.
- Noise-free `true_ra_deg` and `true_dec_deg` remain in the estimator-facing observation CSV.
- No covariance/correlated noise model.
- The observer is an idealized circular model, not a real ephemeris.
- The synthetic planetary initial conditions are simplified and not a real-world accuracy claim.
- The test suite is script-based; `pytest` is not installed.
- No machine-readable version, package metadata, license or citation file is present.
