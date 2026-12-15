# Stage 1 acceptance — ledger coverage

Black-box tests written from `stage-1/LEDGER.md` and `stage-1/DECISIONS.md` (not from the
sample checks). Abbreviations: `C` = test_contract.py, `D` = test_domain.py, `P` =
test_plans.py, `R` = test_retries.py, `T` = test_transfer_model.py, `K` =
test_concurrency_durability.py, `V` = test_volume.py. `[restart]` tests run only through
`run.sh` (RESTART_CMD = `docker restart --signal KILL`); `V` needs `ACCEPT_VOLUME=1`.

How to run: `stage-1/acceptance/run.sh <repo-root>` (builds `stage-1/Dockerfile`, starts it
with `--cpus 2 --memory 3g -e PORT=8080`, runs everything). Against a running service:
`BASE_URL=http://127.0.0.1:<port> .venv/bin/python -m pytest stage-1/acceptance`.

| Line | Covered by |
|---|---|
| L001 | D::test_scan_replaces_and_empty_runs_nothing, D::test_package_exists_once_released (refused scan keeps old), P::test_plan_closes_and_changes_nothing, P::test_plan_without_upgrade_carry_out_keeps_exposure, R::test_replay_of_scan_does_not_undo_later_scan, T::test_randomized_against_model (deployment == model after every plan/scan) |
| L002 | C::test_numeric_version_order, C::test_range_bounds_inclusive_exclusive, C::test_range_null_null_and_multiple_ranges, T::test_randomized_against_model (exposure list == model every day, 5 seeds) |
| L003 | P::test_plan_respects_windows, P::test_plan_uses_windows_changed_same_day, Model.check_plan in T::test_randomized_against_model and V |
| L004 | P::test_plan_unknown_package_versions_from_other_packages, Model.check_plan |
| L005 | P::test_plan_only_newer_released_versions, P::test_plan_unknown_package_versions_from_other_packages, Model.check_plan |
| L006 | P::test_plan_slot_limit_and_one_per_package, P::test_plan_shape_and_one_per_day (slots 0), Model.check_plan |
| L007 | P::test_plan_slot_limit_and_one_per_package (3 advisories on one package → one upgrade), Model.check_plan |
| L008 | P::test_plan_slot_limit_and_one_per_package (fill to 6), P::test_plan_fill_rule_counts_any_closing_version, P::test_plan_fill_after_carrying_out, P::test_plan_without_upgrade_carry_out_keeps_exposure, Model.check_plan (every plan in T and V: fewer than slots ⇒ no closable pair left) |
| L009 | D::test_exposure_close_and_reopen_is_new, D::test_change_does_not_move_fix_by_but_changes_weight, D::test_exposure_continues_within_range, T (opened/fix_by compared each day) |
| L010 | K::test_concurrent_plans_same_day_one_wins, K::test_concurrent_mixed_days_stale_consistency, K::test_concurrent_token_rotation_one_survivor, K::test_50_concurrent_identical_key_one_effect |
| L011 | C::test_large_day_values, D::test_summary_exact_big_arithmetic (risk 15,000,000 as an integer) |
| L020 | run.sh builds `stage-1/Dockerfile` and starts it with no other setup; gate also follows RUN.md verbatim |
| L021 | run.sh starts with `-e PORT=8080` and a port mapping; every test reaches it through the mapping |
| L022 | Justification: verified at the gate by the harness in `--mode isolated` (internal network, no egress); run.sh has egress so cannot prove it |
| L023 | run.sh uses `--cpus 2 --memory 3g`; V runs at full volume under those limits |
| L024 | run.sh fails if /health is not 200 within 60 s; helpers.restart_service asserts 60 s after every SIGKILL; V times restart at full volume |
| L025 | K::test_50_concurrent_distinct_releases, K::test_concurrent_reads_during_writes, K::test_concurrent_identical_key_scans_and_plans |
| L026 | V::test_full_volume_latency (20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories, 30 packages per deployment, 180 days) |
| L027 | Every request in the suite uses a 1 s client timeout (10 s for reset/import); V records the slowest of each kind at full volume and asserts ≤ 1 s (plan, summary, exposures, export, scan, release) |
| L028 | K::test_everything_answered_survives_sigkill [restart], K::test_restart_twice_and_reset_durable [restart] |
| L029 | K::test_everything_answered_survives_sigkill (last write just before SIGKILL kept) [restart], K::test_writes_under_load_then_kill [restart] |
| L030 | C::test_day_must_be_non_negative_integer (all six day-carrying POSTs), C::test_missing_day, C::test_large_day_values |
| L031 | Justification + indirect: all tests use days far from wall-clock time (0..1,000,000) and pass; C::test_large_day_values |
| L032 | C::test_stale_time_changes_nothing_and_equal_day_ok, C::test_order_stale_before_state, C::test_token_stale, D::test_exploited_flag, D::test_change_applies_and_sorts_windows, P::test_plan_shape_and_one_per_day |
| L033 | C::test_refusals_do_not_raise_day, C::test_day_rises_with_any_accepted_change, K::test_concurrent_mixed_days_stale_consistency |
| L034 | P::test_plan_respects_windows (days 8, 10, 14), P::test_plan_uses_windows_changed_same_day |
| L035 | C::test_bad_version_grammar_is_422 (25 bad strings + 5 non-strings, in releases, ranges and scans), C::test_good_versions_accepted |
| L036 | C::test_numeric_version_order (1.9.0 < 1.10.0, 9-digit components), T (versions 1.9.0/1.10.0/2.0.10/10.0.0) |
| L037 | C::test_bad_version_grammar_is_422 |
| L038 | C::test_bad_ranges (missing key, extra key, non-object — D3), C::test_range_null_null_and_multiple_ranges |
| L039 | C::test_range_bounds_inclusive_exclusive, C::test_numeric_version_order, C::test_range_null_null_and_multiple_ranges |
| L040 | C::test_bad_ranges (equal, inverted, numerically inverted) |
| L041 | C::test_bad_package_names (incl. trailing newline, 65 chars, non-ASCII), C::test_good_package_names |
| L042 | C::test_bad_advisory_ids, C::test_good_advisory_ids, C::test_invalid_reset_is_422_and_changes_nothing (bad deployment/team ids) |
| L043 | D::test_exposures_order_is_string_order (d1<d10<d2<d3; A10<A2<B<a), D::test_deployment_record_before_and_after_scan (a < a-b < a1 < libz) |
| L050 | C::test_health |
| L051 | helpers.err checks the exact `{"error": {"code", "message"}}` shape on every refusal in the suite |
| L052 | C::test_malformed_bodies, C::test_wrong_types, C::test_day_must_be_non_negative_integer |
| L053 | C::test_unnamed_fields_rejected_everywhere (top level and nested), C::test_bad_ranges, C::test_invalid_reset_is_422_and_changes_nothing |
| L054 | C::test_error_shape_and_unknown_path_id |
| L055 | C::test_order_* (8 tests: token > permission > path > body > key > stale > state), C::test_forbidden_callers_get_403 (403 with invalid body), D::test_scan_duplicate_package_422 (body before unknown_release) |
| L056 | C::test_reset_replaces_everything, C::test_reset_empty_fleet |
| L057 | C::test_invalid_reset_is_422_and_changes_nothing (37 variants), C::test_reset_non_json |
| L058 | C::test_invalid_reset_is_422_and_changes_nothing (missing/extra fields at each level) |
| L059 | C::test_invalid_reset_is_422_and_changes_nothing (duplicate ids, shared tokens, empty token) |
| L060 | C::test_invalid_reset_is_422_and_changes_nothing (criticality 0, 6, 2.0, true, "3", null) |
| L061 | C::test_invalid_reset_is_422_and_changes_nothing (windows [], [7], [-1], [1,1], non-ints) |
| L062 | C::test_invalid_reset_is_422_and_changes_nothing (unknown team) |
| L063 | C::test_reset_replaces_everything (day 0, no releases/advisories/scans/plans/exposures/keys/rotated tokens) |
| L064 | C::test_health, T::test_import_needs_no_token_and_export_is_fast, all reset/export/import calls carry no token |
| L070 | C::test_missing_or_unknown_token_is_401 (11 endpoints) |
| L071 | C::test_missing_or_unknown_token_is_401 (missing, unknown, Basic, no scheme, empty) |
| L072 | C::test_forbidden_callers_get_403 |
| L073 | C::test_forbidden_callers_get_403 (feed refused everywhere else) |
| L074 | C::test_forbidden_callers_get_403, C::test_feed_and_scanner_rotation |
| L075 | C::test_forbidden_callers_get_403, D::test_team_sees_only_own_exposures |
| L076 | C::test_forbidden_callers_get_403 (ops allowed list), D::* (ops reads everything) |
| L077 | C::test_other_teams_deployment_is_404_not_403 |
| L078 | C::test_team_token_rotation, C::test_feed_and_scanner_rotation (exact answers, D1) |
| L079 | C::test_token_body_validation (14 variants, D1) |
| L080 | C::test_token_unknown_team_404 |
| L081 | C::test_token_taken_for_held_tokens (ops, feed, scanner, teams), C::test_token_taken_for_old_tokens, T (after import), K (after restart) |
| L082 | C::test_team_token_rotation, C::test_feed_and_scanner_rotation, K::test_concurrent_token_rotation_one_survivor |
| L083 | C::test_token_answer_never_repeats_token |
| L090 | D::test_release_created_and_duplicate |
| L091 | D::test_package_exists_once_released |
| L092 | D::test_release_created_and_duplicate |
| L093 | P::test_plan_only_newer_released_versions (releases out of order), T (random release order) |
| L100 | D::test_advisory_created_echo_and_get |
| L101 | C::test_range_count_limits (0, 1, 10, 11, non-list) |
| L102 | C::test_severity_likelihood_bounds, C::test_wrong_types |
| L103 | D::test_advisory_without_release_and_duplicate |
| L104 | D::test_advisory_without_release_and_duplicate |
| L105 | D::test_advisory_created_echo_and_get |
| L106 | D::test_exploited_flag |
| L107 | D::test_exploited_flag |
| L108 | D::test_advisory_created_echo_and_get, D::test_exploited_flag, C::test_error_shape_and_unknown_path_id, C::test_forbidden_callers_get_403 |
| L109 | D::test_publication_opens_exposures, T (advisories published on top of running fleets) |
| L110 | D::test_deployment_record_before_and_after_scan |
| L111 | D::test_scan_replaces_and_empty_runs_nothing |
| L112 | D::test_scan_duplicate_package_422 |
| L113 | D::test_package_exists_once_released |
| L114 | D::test_deployment_record_before_and_after_scan (ops, own team) |
| L115 | D::test_deployment_record_before_and_after_scan |
| L116 | D::test_deployment_record_before_and_after_scan, C::test_reset_replaces_everything |
| L117 | D::test_change_applies_and_sorts_windows, D::test_change_validation |
| L118 | D::test_change_validation |
| L119 | D::test_change_applies_and_sorts_windows, D::test_change_does_not_move_fix_by_but_changes_weight, P::test_plan_uses_windows_changed_same_day, T (random changes, summary compared) |
| L120 | D::test_change_does_not_move_fix_by_but_changes_weight |
| L121 | D::test_deployment_record_before_and_after_scan (reset [3,0] → [0,3]), D::test_change_applies_and_sorts_windows |
| L130 | D::test_exposures_order_is_string_order (one record per pair), T |
| L131 | D::test_publication_opens_exposures, D::test_exposure_close_and_reopen_is_new, D::test_exposure_opened_and_closed_same_day (D8) |
| L132 | D::test_exposure_close_and_reopen_is_new, T::test_export_import_equivalence (reopened d2/A1) |
| L133 | D::test_exposure_continues_within_range (D4) |
| L134 | D::test_publication_opens_exposures (exact record) |
| L135 | D::test_exposure_continues_within_range |
| L136 | D::test_fix_by_tiers (100, 90, 89, 70, 69, 40, 39, 0) |
| L137 | D::test_exploited_and_overdue_flags |
| L138 | D::test_exploited_and_overdue_flags (fix_by day itself is not overdue) |
| L139 | D::test_exposures_order_is_string_order, D::test_exposures_paging |
| L140 | D::test_team_sees_only_own_exposures, T (team lists == model) |
| L141 | D::test_team_sees_only_own_exposures |
| L142 | D::test_exposures_paging (default 100), D::test_exposures_limit_bounds_ok, D::test_exposures_query_validation |
| L143 | D::test_exposures_paging (existing and non-existing `after`, before first, after last, with filter) |
| L144 | D::test_team_sees_only_own_exposures, C::test_other_teams_deployment_is_404_not_403, C::test_order_path_before_body_and_key |
| L145 | D::test_exposures_query_validation (D5: unknown and repeated params) |
| L146 | D::test_exposures_paging (exact fit → false; one short → true) |
| L150 | P::test_plan_shape_and_one_per_day, P::test_plan_closes_and_changes_nothing |
| L151 | P::test_plan_slots_validation (-1, 1001, 1.0, "1", true, null), P::test_plan_shape_and_one_per_day (0, 1000) |
| L152 | see L003–L008 |
| L153 | P::test_plan_shape_and_one_per_day, K::test_concurrent_plans_same_day_one_wins, T::test_already_planned_after_import |
| L154 | P::test_plan_fill_rule_counts_any_closing_version, P::test_plan_closes_and_changes_nothing |
| L155 | P::test_plan_closes_and_changes_nothing, P::test_plan_without_upgrade_carry_out_keeps_exposure |
| L156 | P::test_plan_uses_windows_changed_same_day |
| L160 | D::test_summary_arithmetic (×10 exploited, ×5 overdue, both), D::test_summary_severity_zero, T, V |
| L161 | D::test_change_does_not_move_fix_by_but_changes_weight, D::test_summary_arithmetic |
| L162 | D::test_summary_arithmetic, C::test_day_rises_with_any_accepted_change |
| L163 | D::test_summary_arithmetic |
| L164 | D::test_summary_arithmetic, T (summary == model every day), V (every day at full volume) |
| L165 | Justification: loss is the planner objective, not an endpoint; measured by the harness held-quarter score and the specialist's loss tools, reviewed at the gate |
| L170 | R::test_key_required_and_bounded (missing, "", 201 chars on all seven POSTs), R::test_key_length_bounds_ok, C::test_order_missing_key_before_stale |
| L171 | R::test_keys_scoped_to_caller, R::test_keys_survive_token_rotation, R::test_token_rotation_replay_by_ops_uses_ops_keys |
| L172 | R::test_replay_returns_first_response_and_no_second_effect (all seven), R::test_replay_of_* (scan, change, token, plan), R::test_same_body_means_same_json_value (D7) |
| L173 | R::test_replay_of_refusals (unknown_release, already_released, stale_time, already_planned), R::test_body_422_not_stored, R::test_auth_failures_not_stored, R::test_path_404_not_stored (D6) |
| L174 | R::test_key_reuse_different_body_or_path, R::test_key_reuse_across_deployment_paths, C::test_order_key_reuse_before_stale, C::test_order_body_before_key_reuse |
| L175 | R::test_replay_before_stale, T (replays after import) |
| L176 | K::test_everything_answered_survives_sigkill (four replays incl. a refusal) [restart] |
| L177 | K::test_50_concurrent_identical_key_one_effect, K::test_concurrent_identical_key_scans_and_plans |
| L180 | T::test_export_import_equivalence, T::test_export_is_repeatable_and_import_twice |
| L181 | T::test_export_import_equivalence (state touching every kind: releases, advisories, exploited, scans, closed+reopened exposure, change, plan, rotated tokens, stored success and refusal responses) |
| L182 | T::test_export_import_equivalence, T::test_export_is_repeatable_and_import_twice |
| L183 | T::test_export_import_equivalence (replays, stale_time, already_released, already_exploited, token_taken, old tokens 401, exposure continuity), T::test_already_planned_after_import |
| L184 | Justification: the format is the service's own; no test reads inside the document |
| L185 | T::test_import_garbage_is_422_and_changes_nothing (9 documents), T::test_import_of_a_mangled_export_is_422 |
| L186 | T::test_import_durable_across_restart [restart] |
| L190 | Justification: the starting policy is a baseline, not a requirement; the specialist's `PLANNER_POLICY=starting` is measured by their loss tools, not by this suite |
| L191 | Justification: rule safety (L003–L008) is checked by Model.check_plan on every plan in T and V; the loss comparison is the harness held-quarter score, reported at the gate |

## Later decisions (main @ 73c0f5f)

| Decision | Covered by |
|---|---|
| D11 reset ids match §3 | C::test_invalid_reset_is_422_and_changes_nothing (empty, `a/b`, `t 1`) |
| D12 exposures 404 before 422 | test_decisions_late.py::test_exposures_unknown_deployment_before_bad_limit, C::test_order_path_before_body_and_key |
| D13 405 / 404 | test_decisions_late.py::test_wrong_method_is_405 (10), ::test_unknown_path_is_404 (6) |
| D14 limit plain digits | test_decisions_late.py::test_limit_plain_digits_only (8), ::test_limit_leading_zero_digits_ok |
| D15 unreadable body 422 | test_decisions_late.py::test_invalid_utf8_body_is_422, ::test_bad_content_length_is_422, ::test_oversized_content_length_is_422, ::test_bad_content_length_still_401_without_token |

Plan rules are also checked by the specialist's independent checker,
`stage-1/tools/check_plan_rules.py --url $BASE_URL --trials 30`, run against the container
(`EXTRA_CMD` in run.sh) for every review and the gate.

Dense-state latency (L027 at the L026 limits): `test_dense_plan.py` (opt in with
`ACCEPT_DENSE=1`) times POST /plans, summary, exposures and export at about 60k and about
150k open exposures (300 deployments x 600 advisories is a 180k ceiling).

## Second-read gaps (builder, on main @ 425ba6e) and D16 — test_gaps.py

| Gap | Lines | Test |
|---|---|---|
| 1 old token cannot replay its key | L055, L082, L171 | test_old_token_cannot_replay_its_key_after_rotation |
| 2 stale before token/exploited refusals | L055, L032 | test_stale_before_token_and_exploited_refusals |
| 3 path before key reuse | L055, L174 | test_unknown_path_id_beats_key_reuse |
| 4 refusals and their replays keep the day | L033 | test_state_refusals_and_their_replays_do_not_raise_day |
| 5 middle token is unknown | L082 | test_middle_token_after_two_rotations_is_401 |
| 6 / D16 token history ends at reset/import | L063, L081, L183 | test_d16_rotated_token_reusable_after_reset, test_d16_import_replaces_token_history |
| 7 key replays after other callers used it | L171 | test_feed_key_replays_after_other_callers_used_it |
| 8 import replaces a higher day and keys | L183 | test_import_replaces_higher_day_and_keys |
| 9 continuity across two ranges | L133 (D4) | test_continuity_across_two_ranges_of_one_advisory |
| 10 close + reopen same day is new | L131, L132 (D8) | test_close_and_reopen_same_day_is_new_exposure |
| 11 publication-opened exposure keeps its day | L109, L133 | test_publication_opened_exposure_keeps_day_across_rescan |

Planner seam after S1-CORE-PERF (cached views): `test_transfer_model.py::test_randomized_with_import_midway`
(3 seeds) and `::test_randomized_with_restart_midway` (2 seeds, restart) keep checking every plan
against rules 3-4 after an import / SIGKILL restart at day 15. White-box review tool
`tools/planner_inputs_check.py <stage-1>` checks cached views == fresh build, no input mutation,
order independence and recorded plan == fresh plan in process.
