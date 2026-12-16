# Stage 4 acceptance — ledger coverage

Black-box tests written from `stage-4/LEDGER.md` (L500-L595) and `stage-4/DECISIONS.md`
(D42-D49), not from the sample checks or the code. The stage 1-3 suites are carried forward
(their coverage tables follow) with these stage-4 changes to their expectations, each marked
`# S4:` in the code: every exposure row carries `"accepted_until": null` (L566; `model.py`
adds it), every advisory record `"amended_day": null, "withdrawn_day": null` (L511, L512; also
added in the stage-1/2/3 import comparisons, L591), and `test_contract.py::test_order_stale_before_state`
now expects a scan 1 day back to pass the time check and fail `unknown_release` (L540).

`model4.py` is an independent stage-4 model. It keeps only the log of accepted requests (D46)
and answers every read by replaying it: the `known` cut in acceptance order (L552), moments
ordered by (day, acceptance order) (L530), scans, amendments, publication and withdrawal by
moment (L531-L535), fix-by from the severity of the day read (L536), `exploited` from the
advisory's exploited_day as known (L525), acceptances by pair (L565, D48). Plans are checked by
the stage-3 rule checker on a view of the present with accepted exposures out of rule 4 (L568).
`s4.py` drives the service and the model together; `S4.compare_all` compares exposures (ops,
each team, each ecosystem), summary, deployments and advisories now, for every `as_of`, and for
every (known, as_of).

Stage 4 files: `S4X` = test_s4_revisions.py, `S4L` = test_s4_late_scans.py,
`S4K` = test_s4_known.py, `S4A` = test_s4_acceptances.py, `S4T` = test_s4_transfer.py,
`S4R` = test_s4_random.py (`S4_RANDOM_SEEDS`, default 6 seeds x 24 days, full as_of and
6+1 known days), `S4W` = test_s4_world4.py (the judges' simulator `world_4` over HTTP: play +
`audit(days="all")` incl. every kept (known, as_of), for each profile `standard`, `shared`,
`staggered`, `interrupted`; `WORLD_SEEDS`, `ACCEPT_WORLD=0` skips). `[stage3]` needs STAGE3_URL
(run.sh builds and starts `<repo>/stage-3` unless `ACCEPT_STAGE3=0`); `[compare]` needs
STARTING_URL (`ACCEPT_COMPARE=1`); `[starting]` needs `DOCKER_ENV=PLANNER_POLICY=starting`;
`[restart]` needs RESTART_CMD (run.sh).

## Stage 4 lines

| Line | Tests |
|---|---|
| L500 amendment endpoint | S4X test_amendment_both_fields_record, test_amend_severity_keeps_ranges_and_ranges_keep_severity |
| L501 day + at least one of ranges/severity; other fields 422 | S4X test_amendment_body_422 (neither, likelihood, advisory_id, package, extra), test_amendment_malformed_422 |
| L502 ranges/severity as §7 in the advisory's ecosystem | S4X test_amendment_body_422 (0/11 ranges, bad bounds, order, types, severity range/types), test_amendment_ten_ranges_ok, test_amendment_ranges_in_the_advisory_ecosystem (wren, heron, crane order and same-version) |
| L503 new values from then on; unnamed field kept | S4X test_amend_severity_keeps_ranges_and_ranges_keep_severity, test_amend_narrows_closes_and_widens_opens; S4R |
| L504 withdrawal endpoint, day only | S4X test_withdrawal_record_and_get, test_withdrawal_body_422 |
| L505 withdrawn exposes nothing | S4X test_withdrawal_closes_and_opens_nothing, test_withdrawn_advisory_not_planned; S4L test_late_scan_after_withdrawal_opens_nothing; S4A test_acceptance_withdrawn_not_exposed |
| L506 Idempotency-Key | S4X test_revision_key_required, test_amendment_replay_and_reuse, test_withdrawal_replay_and_refusal_replay |
| L507 409 withdrawn for amend/withdraw/flag | S4X test_withdrawn_refuses_amend_withdraw_flag, test_flagged_then_withdrawn_refuses_flag_as_withdrawn |
| L508 404 path id, 403 non-feed, 401, order | S4X test_revision_callers, test_revision_check_order |
| L509 stale_time; a 200 raises the day | S4X test_revisions_raise_highest_day, test_stale_before_withdrawn; S4L test_other_requests_keep_stale_time[amendment, withdrawal] |
| L510 record shows current ranges/severity | S4X test_amendment_both_fields_record, test_amendment_keeps_ranges_as_written, test_flag_reply_carries_revision_days; S4.compare_now (every advisory, S4R) |
| L511 amended_day (last amendment or null) | S4X test_created_record_carries_null_revision_days, test_amended_day_is_the_last_amendment, test_amendment_repeating_values_still_sets_amended_day; carried test_domain / test_s2_ecosystems records |
| L512 withdrawn_day | S4X test_withdrawal_record_and_get, test_created_record_carries_null_revision_days |
| L513 / D43 withdrawn advisory still readable | S4X test_withdrawal_record_and_get, test_withdrawn_refuses_amend_withdraw_flag |
| L520 since 0..day | S4X test_flag_since_sets_exploited_day, test_flag_since_bounds_ok |
| L521 anything else 422 | S4X test_flag_since_invalid_422 (-1, > day, float, string, bool, null, list, object), test_flag_other_field_422 |
| L522 since < published_day 409 before_publication | S4X test_flag_since_before_publication_409 |
| L523 exploited_day = since or day | S4X test_flag_since_sets_exploited_day, test_flag_without_since_uses_day, test_flag_since_equals_day_as_before |
| L524 / D44 refusal order | S4X test_flag_refusal_order, test_flagged_then_withdrawn_refuses_flag_as_withdrawn, test_flag_since_replay |
| L525 late flag makes earlier days exploited, raises their risk | S4X test_late_flag_rewrites_the_past, test_flag_on_unpublished_window_since_publication_day; S4K test_known_hides_a_late_flag; S4R; S4W |
| L530 moments: day, then acceptance order | S4L test_same_day_late_scan_wins_by_acceptance_order; S4X test_severity_amendment_same_day_uses_end_of_day |
| L531 runs its last scan up to the moment | S4L test_late_scan_between_two_scans, test_late_scan_keeps_present_packages |
| L532 ranges/severity of the last amendment up to the moment | S4L test_late_scan_into_an_amended_past; S4X test_severity_amendment_moves_fix_by_by_day_read |
| L533 nothing before publication or after withdrawal | S4L test_late_scan_before_publication_opens_at_publication, test_late_scan_after_withdrawal_opens_nothing; S4X test_withdrawal_same_day_as_publication |
| L534 exposure from the moment rule 2 holds to the moment it stops | S4X test_amend_narrows_closes_and_widens_opens; S4L test_late_scan_splits_an_exposure |
| L535 opened_day = first moment's day; same-day stop+start is new; same-day start+stop never shows | S4X test_same_day_close_and_reopen_is_a_new_exposure, test_same_day_open_and_close_never_shows; S4L test_late_scan_opens_earlier |
| L536 fix_by from severity of the day read (L009 superseded) | S4X test_severity_amendment_moves_fix_by_by_day_read, test_severity_amendment_same_day_uses_end_of_day; S4L test_late_scan_risk_and_overdue_in_the_past; S4A test_overdue_and_weight_after_amended_severity_and_acceptance |
| L537 open = holds now | S4L test_late_scan_keeps_the_present_and_plans; S4A test_acceptance_needs_an_exposure_open_now |
| L538 the past as known now, no stale cache | S4X test_late_flag_rewrites_the_past; S4L every test's compare_all after late scans; S4L test_late_scan_history_survives_restart [restart] |
| L539 version/via of a past day follow the late scan | S4L test_late_scan_changes_version_and_via_of_past_days |
| L540 scan up to 14 back; 15 → stale_time | S4L test_scan_window_fourteen_days, test_scan_window_at_start, test_window_counts_from_accepted_days_only |
| L541 every other request keeps §3 | S4L test_other_requests_keep_stale_time (release, advisory, amendment, withdrawal, flag, flag-since, change, freeze, yank, token, plan, acceptance) |
| L542 lower-day scan changes only until the later scan | S4L test_late_scan_keeps_present_packages, test_late_scan_between_two_scans, test_late_scan_reply_is_the_deployment_record |
| L543 last_scan_day = highest scan day (≤ as_of) | S4L test_late_scan_keeps_present_packages, test_first_scan_arrives_late |
| L544 late scan does not move the clock; release check | S4L test_late_scan_does_not_move_the_clock, test_late_scan_release_check |
| L545 late scan opens earlier / closes earlier / splits | S4L test_late_scan_opens_earlier, test_late_scan_closes_earlier, test_late_scan_splits_an_exposure; S4R |
| L550 known with as_of on /exposures and /summary | S4K test_known_syntax (good), test_known_with_paging_and_filters, test_known_callers |
| L551 / D45 known syntax, after as_of | S4K test_known_syntax (no as_of, < as_of, > highest, empty, signs, non-digit, non-ASCII, repeated, huge; leading zeros ok) |
| L552 / D46 the cut in acceptance order | S4K test_known_hides_a_late_scan_accepted_after_the_cut, test_late_scan_before_any_later_day_is_known_that_day, test_refusals_and_replays_do_not_cut, test_known_hides_a_late_flag; S4R; S4W |
| L553 summary day = as_of, everything as known then | S4K test_known_hides_a_late_scan_accepted_after_the_cut, test_known_and_acceptances |
| L554 known = highest equals as_of alone | S4K test_known_equal_highest_same_as_as_of |
| L555 known on /deployments/{id} 422 | S4K test_known_not_on_deployments |
| L556 known answers fixed for good, across restarts and export/import | S4K test_known_answers_fixed_after_later_requests, test_known_survives_restart [restart]; S4T test_stage4_round_trip_answers_everything; S4W audit of kept reads |
| L560 POST /acceptances 201 record | S4A test_acceptance_created, test_acceptance_until_equal_day |
| L561 until ≥ day; ids; unnamed fields | S4A test_acceptance_body_422, test_acceptance_malformed_422 |
| L562 unknown / other team's deployment 404 | S4A test_acceptance_unknown_deployment, test_acceptance_by_own_team |
| L563 no open exposure (incl. unknown advisory) 409 not_exposed | S4A test_acceptance_not_exposed, test_acceptance_needs_an_exposure_open_now, test_acceptance_withdrawn_not_exposed |
| L564 idempotent; stale_time | S4A test_acceptance_idempotency, test_acceptance_check_order; S4L test_other_requests_keep_stale_time[acceptance] |
| L565 accepted on from..until, by pair | S4A test_accepted_until_overdue_and_weight, test_acceptance_covers_a_later_exposure_of_the_pair, test_acceptance_after_a_late_scan_opened_earlier |
| L566 accepted_until = highest covering until or null | S4A test_highest_covering_until, test_shorter_acceptance_alone; S4K test_known_and_acceptances; carried rows |
| L567 accepted: not overdue, weight 0, still counted open/exploited | S4A test_accepted_until_overdue_and_weight, test_overdue_and_weight_after_amended_severity_and_acceptance |
| L568 rule 4 skips exposures accepted on the plan's day | S4A test_rule_4_skips_accepted, test_rule_4_still_counts_unaccepted, test_accepted_on_plan_day_only; every S4R plan |
| L569 loss weighs accepted 0 | S4W (world_4 loss), [compare] test_world4_default_beats_starting |
| L570 / D48 several acceptances of a pair | S4A test_highest_covering_until |
| L575 failed upgrade: nothing changes, planned again | S4A test_failed_upgrade_changes_nothing_and_is_planned_again; S4R (30% of planned upgrades never scanned); S4W |
| L580 starting policy leaves accepted off | S4A test_starting_policy_leaves_accepted_off, test_starting_policy_plans_the_rest [starting] |
| L581 default beats starting on world_4, every plan within 1 s | S4W test_world4_play_and_audit (slowest < 1 s), test_world4_default_beats_starting [compare]; harness `--stage 4` at the gate |
| L582 world_4 audit passes on every profile | S4W test_world4_play_and_audit (4 profiles), test_world4_has_the_four_profiles |
| L590 stage-3 document accepted (stage-1/2 still) | S4T test_stage3_export_imports [stage3]; carried S3T/S2 transfer tests |
| L591 never amended/withdrawn, no acceptances | S4T test_stage3_export_imports |
| L592 the quarter continues | S4T test_stage3_export_imports (every as_of of the stage-3 history), test_stage3_import_then_stage4_requests |
| L593 earlier responses repeated exactly | S4T test_stage3_export_imports (stored stage-3 bodies, no stage-4 fields) |
| L594 scan before the document's highest day 409; known ≥ it else 422 | S4T test_stage3_import_floor_for_scans_and_known |
| L595 stage-4 round trip answers every as_of / known | S4T test_stage4_round_trip_answers_everything, test_stage4_mangled_export_422, test_stage4_import_durable [restart] |

Superseded or restated lines: L009 → L536 (S4X severity tests); L032 → L540/L541 (S4L);
L002/L131-L133 → L530-L535; L137/L435 → L525; L138/L436/L160 → L567; L441 → L543;
L470-L475 → L580; L451-L454 → L590-L594. Not tested: a late scan naming a version released
after the scan's day (the spec does not say; the suite avoids it), and whether a stage-1/2
import also floors late scans (L594 names only the stage-3 document).

## Stage 4 decisions

| Decision | Tests |
|---|---|
| D42 check order (amend/withdraw, acceptances, since) | S4X test_revision_check_order, test_stale_before_withdrawn, test_amendment_replay_and_reuse (body before key); S4A test_acceptance_check_order, test_acceptance_unknown_deployment; S4X test_flag_refusal_order |
| D43 withdrawn stays readable | S4X test_withdrawal_record_and_get |
| D44 flag refusal order | S4X test_flag_refusal_order, test_flagged_then_withdrawn_refuses_flag_as_withdrawn |
| D45 known syntax and scope | S4K test_known_syntax, test_known_not_on_deployments; S4T test_stage3_import_floor_for_scans_and_known |
| D46 accepted = 200/201; replays and refusals do not cut | S4K test_refusals_and_replays_do_not_cut |
| D47 amendment semantics; likelihood not amendable | S4X test_amend_severity_keeps_ranges_and_ranges_keep_severity, test_amendment_repeating_values_still_sets_amended_day, test_amendment_body_422[likelihood] |
| D48 acceptances by pair | S4A test_acceptance_covers_a_later_exposure_of_the_pair, test_highest_covering_until |
| D49 planner seam (withdrawn omitted, current values, accepted flag) | S4X test_withdrawn_advisory_not_planned, test_amended_ranges_drive_plans; S4A plan tests |
| D50 planner seam: team_id, last_scan_day, recent_attempts (reference kept across replay) | S4T test_plans_after_import_equal_plans_without, test_plans_after_restart_equal_plans_without [restart]; every S4R plan against rules 3/4; S4W default < starting |
| D51 a late scan's reply shows the deployment now | S4L test_late_scan_reply_is_the_deployment_record |
| D52 stage-4 import keeps the 14-day window; earlier documents set a floor | S4T test_stage4_round_trip_answers_everything (day-0 late scan after import), test_stage3_import_floor_for_scans_and_known |
| D53 same-day close then reopen is a new exposure | S4X test_same_day_close_and_reopen_is_a_new_exposure |

# Stage 3 acceptance — ledger coverage (carried)

Black-box tests written from `stage-3/LEDGER.md` (L400-L477) and `stage-3/DECISIONS.md`
(D30-D41), not from the sample checks or the code. The stage-1 and stage-2 suites are carried
forward (their coverage tables follow the Stage 3 table) with two stage-3 changes to their
expectations, each marked `# S3:` in the code: every release record carries `"requires": []`
(L407) and every exposure row `"via": [<its package>]` (L411; with no requirements every package
is top-level). `model.py` (stage 2) adds that `via`; `model3.py` is the stage-3 model:
requirements (D31 same-version lookup, yanked releases included), `via` (D32), rule 3's
requirement clauses and the replaced rule 4 as a set search (L420-L423), and the end-of-day
history every `as_of` reads (D35).

Stage 3 files: `S3Q` = test_s3_requires.py, `S3V` = test_s3_via.py, `S3P` = test_s3_plans.py,
`S3A` = test_s3_as_of.py, `S3T` = test_s3_transfer.py, `S3R` = test_s3_random.py (6 seeds),
`S3W` = test_s3_world3.py (the judges' simulator `world_3` over HTTP: play + `audit(days="all")`
for each profile `standard`, `shared`, `staggered`; `WORLD_SEEDS`, `ACCEPT_WORLD=0` skips).
`[stage2]` needs STAGE2_URL (run.sh builds and starts `<repo>/stage-2` unless `ACCEPT_STAGE2=0`);
`[compare]` needs STARTING_URL (run.sh `ACCEPT_COMPARE=1` starts the same image with
`PLANNER_POLICY=starting`).

How to run: `stage-3/acceptance/run.sh <repo-root>` (builds `stage-3/Dockerfile`, starts it with
`--cpus 2 --memory 3g -e PORT=8080`, starts stage-1 and stage-2 exporters, runs everything).
Starting policy: `DOCKER_ENV=PLANNER_POLICY=starting stage-3/acceptance/run.sh <repo-root>
test_s3_plans.py test_s3_random.py test_s2_plans.py`. Loss comparison: `ACCEPT_COMPARE=1
stage-3/acceptance/run.sh <repo-root> test_s3_world3.py`.

## Stage 3 lines

| Line | Covered by |
|---|---|
| L400 | S3Q::test_ten_requirements_accepted, ::test_explicit_empty_requires, ::test_bad_requires_422 (null, object, string, int, bool, eleven entries) |
| L401 | S3Q::test_bad_requires_422 (entry not an object, missing package/range, `ecosystem` or other field, bad names), ::test_required_name_known_only_in_another_ecosystem_is_accepted, S3V::test_requirements_stay_in_the_ecosystem_names_only, ::test_crane_requirement_to_plain_name_does_not_cross |
| L402 | S3Q::test_without_requires_record_shows_empty_list |
| L403 | S3Q::test_bad_requires_422 (range null/list/missing key/extra key, bad bound, int bound, introduced newer/equal), ::test_bounds_in_the_release_ecosystem (8: other ecosystem's text, same version written differently, crane `~` order), ::test_bound_length_64_ok_65_rejected, ::test_same_version_other_spelling_ok_when_ordered |
| L404 | S3Q::test_bad_requires_422[own-name], ::test_own_name_other_package_case |
| L405 | S3Q::test_bad_requires_422[repeated, repeated-apart] |
| L406 | S3Q::test_unknown_required_package_is_accepted, ::test_required_name_known_only_in_another_ecosystem_is_accepted |
| L407 | S3Q::test_requires_record_in_request_order_as_written, ::test_heron_bounds_kept_as_written, ::test_replay_shows_requires, ::test_same_version_other_requires_already_released; D30 order: ::test_bad_requires_before_already_released, ::test_bad_requires_before_stale_time, ::test_bad_requires_before_key_reuse, ::test_bad_requires_not_stored, ::test_token_and_permission_before_requires; S3R (every release record); carried release records (`# S3:`) |
| L408 | S3V::test_requirement_of_other_version_does_not_count, ::test_same_version_other_spelling_uses_release_requirements (D31), ::test_yanked_release_requirements_still_count (D31), S3P::test_yanked_running_release_still_constrains, ::test_worked_example_heron_spellings |
| L409 | S3P::test_target_requirement_on_package_not_run_fails (not run → does not hold), ::test_target_requirement_already_holding, ::test_dependant_range_picks_the_version_it_allows |
| L410 | S3V::test_requirement_that_does_not_hold_still_links (D32), ::test_edges_only_between_packages_run, ::test_chain_is_transitive |
| L411 | S3V::test_exposure_record_fields, ::test_every_caller_and_filter_sees_via (ops, teams, deployment_id, ecosystem, limit), S3A (every `as_of` row), S3R, S3W audit, carried rows (`# S3:`) |
| L412 | S3V::test_chain_is_transitive, ::test_diamond_names_each_top_once_in_string_order, ::test_edges_only_between_packages_run, ::test_self_cycle_impossible_but_cycle_below_top |
| L413 | S3V::test_no_requirements_package_is_its_own_top, ::test_self_cycle_impossible_but_cycle_below_top (`lone`, `top`), ::test_chain_is_transitive (A3 on app) |
| L414 | S3V::test_diamond_names_each_top_once_in_string_order (`a10` before `a2`, no repeats), ::test_requirements_stay_in_the_ecosystem_names_only (names without ecosystem) |
| L415 | S3V::test_cycle_without_top_is_empty |
| L416 | S3V::test_rescan_recomputes_via_exposure_continues, S3A::test_story_explicit_points (via at day 1 vs 3) |
| L420 | S3P::test_target_requirement_on_package_not_run_fails, ::test_target_requirement_needs_second_upgrade, ::test_target_requirement_already_holding, Model3.check_plan (S3P, S3R), S3W (world_3 `conflict` every day) |
| L421 | S3P::test_libz_alone_breaks_dependant, ::test_dependant_range_picks_the_version_it_allows, ::test_dependant_that_is_not_run_does_not_constrain, ::test_requirement_checked_per_deployment, ::test_yanked_running_release_still_constrains, Model3.check_plan |
| L422 | S3P::test_worked_example_three_slots_closes, ::test_cycle_upgrades_together, ::test_target_requirement_needs_second_upgrade |
| L423 | S3P::test_worked_example_* (3+ slots must close; frozen/out of window/yanked → may stay open), ::test_unfixable_bundle_does_not_block_other_work, ::test_worked_example_newer_worker_admits_libz_2, Model3.check_plan rule-4 set search (S3P, S3R), S3W (world_3 `closing` every day) |
| L424 | S3P::test_worked_example_three_slots_closes (3, 4, 10 slots), ::test_worked_example_two_slots_no_set_fits (0, 1, 2), ::test_worked_example_carried_out_closes, ::test_worked_example_wren_shares_slots_across_deployments, ::test_worked_example_wren_two_slots_empty, ::test_worked_example_heron_spellings |
| L425 | S3P::test_libz_alone_breaks_dependant, ::test_worked_example_two_slots_no_set_fits, S3T::test_stage3_round_trip_keeps_requirements |
| L426 | S3P::test_broken_requirement_between_unmoved_packages_ignored, S3R (scans that break requirements) |
| L430 | S3A::test_as_of_zero_and_highest_ok, ::test_fresh_reset_only_day_zero, ::test_reset_clears_history |
| L431 | S3A::test_bad_as_of_422 (15 values x 3 endpoints: sign, empty, spaces, decimal, exponent, letters, hex, non-ASCII digits, `true`, huge, above highest), ::test_repeated_as_of_422, ::test_refused_higher_day_does_not_raise_limit |
| L432 | S3A::test_exposures_order_404_before_as_of (unknown and foreign `deployment_id`), ::test_exposures_bad_limit_after_ecosystem_with_good_as_of, ::test_token_and_permission_before_as_of. Justification for "after `limit`/`after`": both are `422 validation_failed`, so the order is not observable beyond the code; the 404 and 401/403 orders are tested |
| L433 | S3A::test_every_day_matches_model (days 0-12 with gaps), ::test_same_day_requests_all_count (D35), ::test_gap_day_uses_last_state_with_its_own_day, S3R (every day, 6 seeds), S3W audit (every day) |
| L434 | S3A::test_story_explicit_points (version and via then; opened later absent; closed later present), ::test_closed_and_reopened_is_new_exposure_in_past |
| L435 | S3A::test_flag_on_as_of_day_counts, ::test_story_explicit_points (days 3/4), ::test_same_day_requests_all_count |
| L436 | S3A::test_story_explicit_points (as_of 8 = fix_by not overdue, 9 overdue), ::test_gap_day_uses_last_state_with_its_own_day |
| L437 | S3A::test_criticality_on_the_day, ::test_story_explicit_points (risk on day 9), ::test_gap_day_uses_last_state_with_its_own_day |
| L438 | S3A::test_paging_filters_and_teams_apply_with_as_of, ::test_rotated_token_reads_the_past, compare_day (teams, ecosystem) |
| L439 | S3A::test_bad_as_of_422 / ::test_repeated_as_of_422 on `/deployments/d3`, ::test_deployment_path_404_before_as_of, ::test_token_and_permission_before_as_of, ::test_unknown_parameter_422 (D33) |
| L440 | S3A::test_story_explicit_points (criticality 3→5, windows changed on day 4), compare_day for every deployment and day |
| L441 | S3A::test_story_explicit_points (`packages` [] and `last_scan_day` null before the first scan; scan spelling as of the day) |
| L442 | S3A::test_highest_day_equals_current; the carried stage-1/2 suites (unchanged but for `requires`/`via`) |
| L443 | S3A::test_highest_day_equals_current, S3T::check_stage2_import (as_of = floor == current) |
| L444 | S3A::test_history_survives_restart [restart], S3T::test_stage3_import_durable [restart]; time: S3W reads every past day through `world_3.Http` with the 1 s limit on 200-deployment quarters (full-volume `as_of` timing is not separately measured: justification, L026 volume is within 1.5x of these quarters) |
| L450 | S3T::test_stage2_export_imports [stage2], ::test_stage1_import_sets_floor [stage1], carried ST stage-1 import tests |
| L451 | S3T::check_stage2_import (wren `libz` stays top-level beside wren `api`; replays have no `requires`) |
| L452 | S3T::check_stage2_import (records, exposures with opened_day/fix_by, stale_time, already_released, already_yanked, already_planned, already_exploited), ::continue_after_floor |
| L453 | S3T::check_stage2_import (every stored stage-2 response incl. 409s), ::test_stage2_replays_byte_for_byte |
| L454 | S3T::check_stage2_import (floor-1 and 0 → 422 on all three endpoints, floor == current), ::continue_after_floor, ::test_stage2_import_then_stage3_export_keeps_floor (D34), ::test_stage2_import_durable [restart] |
| L455 | S3T::test_stage3_round_trip_answers_every_as_of, ::test_stage3_round_trip_keeps_requirements, ::test_stage3_mangled_export_422, ::test_stage3_import_durable [restart]; ::test_stage2_export_mangled_422 |
| L470 | S3P::test_starting_oldest_version_rule_3_allows [starting], Model3.check_plan on starting plans |
| L471 | S3P::test_starting_oldest_version_rule_3_allows [starting] |
| L472 | S3P::test_starting_walk_then_set_for_first_exposure (A1 passed over in the walk) [starting] |
| L473 | S3P::test_starting_walk_then_set_for_first_exposure [starting] |
| L474 | S3P::test_starting_walk_then_set_for_first_exposure, ::test_starting_fewest_upgrades_set [starting] |
| L475 | S3P::test_starting_walk_then_set_for_first_exposure (3 slots: stops with the set not fitting) [starting]. Justification for the unexercised orders: when a walk restarts and which of several equally small sets is taken are not fixed by the text; the tests use scenarios where every reading gives the same plan |
| L476 | S3W::test_world3_default_beats_starting [compare] (each profile and seed); and at the gate the harness held-quarter score |
| L477 | S3W::test_world3_play_and_audit (each profile, `audit(world, days="all")`) |

## Stage 3 decisions

| Decision | Covered by |
|---|---|
| D30 requires shape and check order | S3Q (all) |
| D31 same-version release, yanked too | S3V::test_same_version_other_spelling_uses_release_requirements, ::test_yanked_release_requirements_still_count, S3P::test_worked_example_heron_spellings, ::test_yanked_running_release_still_constrains |
| D32 via edges | S3V::test_requirement_that_does_not_hold_still_links |
| D33 as_of syntax and order | S3A validation tests |
| D34 import floor | S3T floor tests |
| D35 end of day | S3A::test_same_day_requests_all_count, ::test_gap_day_uses_last_state_with_its_own_day |
| D36 planner seam | Justification: an internal interface; covered by the plan behaviour tests (S3P, S3R, S3W) and reviewed in the diff |
| D37 starting walk restarts after each addition; set tie-break | S3P [starting] tests (scenarios where every reading agrees). Justification for the rest: the two walk readings differ in 22 of 63,000 random instances (`tools/planner_fuzz_s3.py`, which checks D37's restart reading at 0 mismatches) — an over-HTTP pin would need a hand-built instance and the policy is only the L476 baseline |
| D38 import floor = highest accepted day | S3T::test_stage2_refused_higher_day_does_not_raise_floor, ::test_stage1_refused_higher_day_does_not_raise_floor, floor tests |
| D39 as_of leading zeros | S3A::test_leading_zeros_as_of |
| D40 one write per response, TCP_NODELAY | S3W world_3 quarters in containers (run.sh `--cpus 2 --memory 3g`, httpx keep-alive; each about 30 s, previously not finishing), and `tools/scan_burst_s3.py` for concurrent scans |
| D41 S3-E shared-target extension | S3P, S3R and S3W plan checks on every plan; `tools/planner_fuzz_s3.py` (rules 3 and 4 by enumeration, counting the extension's moves) and `tools/planner_extend_s3.py` (300-deployment timing) |

# Stage 1 and 2 lines (carried; tests unchanged but for the `# S3:` record fields)

| Line | Covered by |
|---|---|
| L001 | D::test_scan_replaces_and_empty_runs_nothing, D::test_package_exists_once_released (refused scan keeps old), P::test_plan_closes_and_changes_nothing, P::test_plan_without_upgrade_carry_out_keeps_exposure, R::test_replay_of_scan_does_not_undo_later_scan, T::test_randomized_against_model (deployment == model after every plan/scan) |
| L002 | C::test_numeric_version_order, C::test_range_bounds_inclusive_exclusive, C::test_range_null_null_and_multiple_ranges, T::test_randomized_against_model (exposure list == model every day, 5 seeds) |
| L003 | P::test_plan_respects_windows, P::test_plan_uses_windows_changed_same_day, Model.check_plan in T::test_randomized_against_model and V |
| L004 | P::test_plan_unknown_package_versions_from_other_packages, Model.check_plan |
| L005 | P::test_plan_only_newer_released_versions, P::test_plan_unknown_package_versions_from_other_packages, Model.check_plan |
| L006 | [S2] SP::test_plain_upgrades_take_a_slot_each, SP::test_upgrades_to_one_version_share_a_slot, Model.check_plan (slots) in SP, SR, T, V; P::test_plan_slot_limit_and_one_per_package |
| L007 | P::test_plan_slot_limit_and_one_per_package (3 advisories on one package → one upgrade), Model.check_plan |
| L008 | [S2] see L253; P::test_plan_slot_limit_and_one_per_package, P::test_plan_fill_rule_counts_any_closing_version, P::test_plan_fill_after_carrying_out, Model.check_plan in every SP/SR/T/V plan |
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
| L035 | C::test_bad_version_grammar_is_422 (25 bad strings + 5 non-strings, in releases, ranges and scans), C::test_good_versions_accepted | — [S2] plain only; other ecosystems L210-L245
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
| L190 | [S2] superseded by L310-L313: SP::test_starting_policy_* and SR (every plan == model.starting_plan) [starting] |
| L191 | Justification: rule safety is checked by Model.check_plan on every plan in SP, SR, T and V; the loss comparison (L314) is the harness held-quarter score, reported at the gate |

## Stage 2 lines

| Line | Covered by |
|---|---|
| L200 | SE::test_ecosystem_values_validated_everywhere (only the four), SV (all four parametrized) |
| L201 | SE::test_same_name_in_two_ecosystems_is_two_packages, SE::test_releases_and_advisories_per_ecosystem_independent, SV::test_release_of_same_version_in_another_spelling_is_409 (same text, other ecosystem → 201) |
| L202 | SE::test_absent_ecosystem_means_plain, carried C/D/P/R/T tests (no `ecosystem` sent → plain records) |
| L203 | SE::test_ecosystem_values_validated_everywhere (null, "", Plain, WREN, npm, spaces, 1, true, list, object × release, advisory, scan entry, yank; D17) |
| L204 | SE::test_same_name_in_two_ecosystems_is_two_packages (scan listing, advisory matching, one upgrade per deployment+package), SV::test_unreleased_in_this_ecosystem_is_unknown_release, SE::test_releases_and_advisories_per_ecosystem_independent |
| L205 | SE::test_records_carry_ecosystem_beside_package (release, advisory POST/GET/exploited, deployment, exposure for ops and team, plan upgrade, yank), carried D/P tests with `plain` (D18), SR (records == model) |
| L206 | SE::test_packages_order_ecosystem_then_name, SR (deployment == model) |
| L207 | SE::test_exposures_ecosystem_filter (×4, with deployment_id, limit, after, team), SE::test_has_more_with_ecosystem_filter, SR (filtered list == model each day) |
| L208 | SE::test_exposures_bad_ecosystem_422 (6 values incl. empty), SE::test_exposures_repeated_ecosystem_422, SE::test_exposures_precedence_404_before_ecosystem_422 (D19) |
| L210 | SV::test_order_through_range_bounds, SV::test_order_through_exposures (×4) |
| L211 | SV::test_bad_versions_are_422_everywhere (release, both range bounds, scan incl. unreleased package, yank; ×4), SV::test_version_length_limit_64 (64 ok / 65 → 422 ×3 ecosystems × 4 places), SV::test_version_of_another_ecosystem_is_422 |
| L212 | SV::test_order_through_range_bounds (introduced must be older in the advisory's ecosystem), SV::test_range_same_version_differently_written_is_422 |
| L213 | SV::test_order_through_range_bounds (same version → 422), SV::test_release_of_same_version_in_another_spelling_is_409 |
| L214 | SV::test_release_of_same_version_in_another_spelling_is_409, SV::test_scan_in_another_spelling_is_accepted_and_kept, SY::test_yank_answer_names_the_release_as_released, SY::test_yank_already_yanked_in_any_spelling, SP::test_yank_in_another_spelling_blocks_plans |
| L215 | SV::test_scan_in_another_spelling_is_accepted_and_kept (deployment + exposure text follow the latest scan, exposure continues, D4), SV::test_good_versions_accepted_everywhere (release/range/scan echo), SP::test_plan_writes_the_release_text, SR (deployment/exposure text == model) |
| L216 | SV BAD lists (leading zeros, 10 digits in plain/wren/heron/epochs), SV GOOD (`0`, 9 digits) |
| L217 | SV::test_order_through_range_bounds (wren `B` < `a`, `a` < `a-b`), SE::test_packages_order_ecosystem_then_name |
| L220 | SV (plain GOOD/BAD/ORDER), carried C::test_bad_version_grammar_is_422 |
| L221 | SV::test_good_versions_accepted_everywhere[wren] (all four spec examples) |
| L222 | SV BAD wren (`01.0.0`, `1.0`, `1.0.0.0`) |
| L223 | SV BAD wren (`1.0.0-`, `1.0.0+`, `1.0.0-a..b`, `1.0.0-.a`, `1.0.0-a.`, `1.0.0+a+b`, `_`, non-ASCII); GOOD (`1.0.0--`, `1.0.0+-`, `1.0.0-a-b`) |
| L224 | SV BAD wren (`1.0.0-01`, `1.0.0-00`, `1.0.0-rc.01`, 10-digit identifier), GOOD (`1.0.0+01`, `1.0.0-0a`, `1.0.0-0`) |
| L225 | SV::test_order_through_range_bounds[wren] (`1.9.0` < `1.10.0`, `0.9.9`) |
| L226 | SV::test_order_through_range_bounds[wren] (`1.0.0-rc.1` < `1.0.0`) |
| L227 | SV::test_order_through_range_bounds[wren] (`-2` < `-10` numeric; `-B` < `-a` strings; alphanumeric `-a`, `-0a` < numeric `-1`) |
| L228 | SV::test_order_through_range_bounds[wren] (`-a` < `-a.1` < `-a.1.0`, `-a` < `-a.b`) |
| L229 | SV::test_order_through_range_bounds[wren] (`1.0.0` == `1.0.0+z`), SV::test_release_of_same_version_in_another_spelling_is_409[wren] |
| L230 | SV::test_good_versions_accepted_everywhere[heron] (all six spec examples) |
| L231 | SV::test_order_through_range_bounds[heron] (`0!2.0` == `2.0`, `1!0` > `10.0`), SV BAD (`01!1.0`, `!2.0`, `1!`) |
| L232 | SV GOOD `1.2.3.4.5`, BAD `1.2.3.4.5.6`, `1.0.0.0.0.0` |
| L233 | SV BAD heron (`2.0.rc1`, `2.0post1`, `2.0rc`, `2.0a01`, `2.0rc1.post1`, `2.0.dev`, `2.0dev0`, `2.0a1b1`, `2.0c1`, `2.0+local`, `2.0RC1`) |
| L234 | SV::test_order_through_range_bounds[heron] (`1!0.1` newest) |
| L235 | SV::test_order_through_range_bounds[heron] (`2` == `2.0` == `2.0.0`; `1.9` < `1.10`; `2.0.1` > `2.0.0.0.1`), SV::test_release_of_same_version_in_another_spelling_is_409[heron] |
| L236 | SV::test_order_through_range_bounds[heron] (`.dev` < `a` < `b` < `rc` < none < `.post`), SV::test_release_order_free_and_newer_by_ecosystem_order |
| L237 | SV::test_order_through_range_bounds[heron] (`a2` < `a10`, `.post1` < `.post10`, `.dev0` < `.dev1`) |
| L240 | SV::test_good_versions_accepted_everywhere[crane] (all four spec examples) |
| L241 | SV::test_order_through_range_bounds[crane] (`0:1.0` == `1.0`, `1:0.1` newest), SV BAD (`01:1.0`, 10-digit epoch) |
| L242 | SV BAD crane (`a1`, `1-2-3`, `1.0-`, `-1`, `1:`, `_`, `:` in parts, 10-digit runs in upstream and revision); GOOD (leading zeros `000000001`, `007-007`, `1A.z~+-0`) |
| L243 | SV::test_order_through_range_bounds[crane] (`1.0` == `1.0-0`), SV::test_release_of_same_version_in_another_spelling_is_409[crane] |
| L244 | SV::test_order_through_range_bounds[crane] (epoch, then upstream, then revision: `1.0-1~` < `1.0-1`, `1.0-a` > `1.0-1`) |
| L245 | SV::test_order_through_range_bounds[crane] (`~` < end < letters < `.` < `+`; `1.0` < `1.0.0` < ...; `01` == `1`; `1.0Z` < `1.0z`) |
| L250 | SP::test_upgrades_to_one_version_share_a_slot (×3: 3 upgrades in 1 slot forced by rule 4 with 2 slots), SP::test_spec_example_slots, SR (Model.slot_ids) |
| L251 | SP::test_plain_upgrades_take_a_slot_each (exactly 2 of 3 with 2 slots) |
| L252 | SP::test_plain_upgrades_take_a_slot_each (slots 0), SP::test_slots_mixed_count, Model.check_plan everywhere |
| L253 | SP::test_upgrades_to_one_version_share_a_slot, SP::test_slots_mixed_count, SP::test_spec_example_slots, Model.check_plan (fewer slots ⇒ no closable pair) in SP/SR/T/V |
| L254 | SP::test_spec_example_slots (the model counts the example 2 then 3 slots; service plan checked) |
| L255 | SE::test_records_carry_ecosystem_beside_package (exact upgrade), SP::test_plan_writes_the_release_text (D20), Model.check_plan (keys and released text) |
| L260 | SY::test_yank_answer_names_the_release_as_released (exact answers ×4 ecosystems, 200, day raised) |
| L261 | SY::test_yank_answer_names_the_release_as_released (`2.0.0` → `2.0`, `0:1.0` → `1.0-0`, `1.0.0` → `1.0.0+b7`) |
| L262 | SY::test_yank_unknown_release (never, other ecosystem, other version, other package) |
| L263 | SY::test_yank_already_yanked_in_any_spelling |
| L264 | SY::test_yank_retries (replay after later day, reuse other body/path, stored unknown_release/already_yanked, per-caller), SY::test_yank_check_order (missing/empty/201-char key) |
| L265 | SP::test_no_upgrade_to_a_yanked_release, SP::test_yank_in_another_spelling_blocks_plans, SR (Model.check_plan: no yanked target) |
| L266 | SY::test_scan_may_report_a_yanked_release |
| L267 | SY::test_yank_permissions, SY::test_yank_body_422 (15), SY::test_yank_malformed_body_422, SY::test_yank_check_order (D23: body, key, stale, unknown_release, already_yanked) |
| L270 | SY::test_freeze_created_by_ops_and_own_team (exact answers) |
| L271 | SY::test_freeze_body_422 (18 variants for ops and team), SY::test_freeze_created_by_ops_and_own_team (from == day, until == from) |
| L272 | SY::test_freeze_unknown_or_foreign_deployment_404, SY::test_freeze_permissions, SY::test_freeze_check_order (D22: body, key, stale before 404; 404 stored) |
| L273 | SY::test_freeze_retries (replay, reuse, per caller, kept across token rotation, stored stale_time) |
| L274 | SP::test_frozen_deployment_gets_no_upgrade (inclusive bounds, several freezes), SR (random freezes) |
| L275 | SP::test_frozen_deployment_gets_no_upgrade, SP::test_frozen_whatever_its_windows_and_rule4_ignores_it, SP::test_freeze_after_the_plan_does_not_change_it (D24), SR |
| L280 | ST::test_stage1_export_imports_into_stage2 [stage1] (the export of a running stage-1 service, imported as sent) |
| L281 | ST::check_stage1_import: records read as `plain`, opened_day/fix_by kept, stale_time, already_planned, already_released, already_exploited, token_taken, old tokens 401 [stage1] |
| L282 | ST::check_stage1_import: every stored stage-1 response replayed with equal status and bytes (no `ecosystem` added) [stage1] |
| L283 | ST::test_stage2_export_import_keeps_yanks_and_freezes, ST::test_stage2_export_mangled_422, ST::test_stage1_import_then_stage2_export_reimports, ST::test_stage1_export_mangled_is_422_and_changes_nothing, SR::test_randomized_stage2_with_import_midway |
| L290 | SD::test_dashboard_served_without_token (200 text/html; charset=utf-8, with and without a token) |
| L291 | SD::test_dashboard_flow_in_browser (every browser request goes to the service's origin) |
| L292 | SD::test_dashboard_flow_in_browser (every listed data-testid present) |
| L293 | SD::test_dashboard_flow_in_browser (`input` of type text/password) |
| L294 | SD::test_dashboard_flow_in_browser |
| L295 | SD::test_dashboard_flow_in_browser (refresh after a new advisory shows it; token and filter kept) |
| L296 | SD::test_dashboard_flow_in_browser (team, feed, scanner, unknown, empty tokens; after a success too), SD::test_dashboard_rotated_ops_token, SD::test_dashboard_ops_token_with_trailing_space_is_denied (D29) |
| L297 | SD::expect_fleet (five values == GET /summary), SD::test_dashboard_empty_fleet_and_after_reset, SD::test_dashboard_integers_beyond_double_precision |
| L298 | SD::test_dashboard_flow_in_browser (`SELECT`, five option values, each choice shows its rows) |
| L299 | SD::expect_fleet (container children == first 50 of GET /exposures in order, 64 exposures exist), SD::test_dashboard_empty_fleet_and_after_reset |
| L300 | SD::expect_fleet (row visible) |
| L301 | SD::expect_fleet (`heron libz` form) |
| L302 | SD::expect_fleet (versions scanned in non-release spellings) |
| L303 | SD::expect_fleet, SD::test_dashboard_integers_beyond_double_precision (fix_by past 2^53) |
| L304 | SD::expect_fleet (exploited, overdue, open; exploited+overdue → exploited) |
| L305 | SD::test_dashboard_flow_in_browser (nothing visible before open, nothing after failed opens) |
| L310 | SP::test_starting_policy_slots_and_pass_over, SP::test_starting_policy_never_yanked_or_frozen, SR (every plan) [starting] |
| L311 | SP::test_starting_policy_slots_and_pass_over (oldest closing version that fits; joins a slot) [starting] |
| L312 | SP::test_starting_policy_slots_and_pass_over (passed over, walk continues) [starting] |
| L313 | SP::test_starting_policy_never_yanked_or_frozen (`1.1.0+b7` as released), SR [starting] |
| L314 | Justification: a loss comparison over world_2 quarters; checked at the gate by the harness held-quarter score of the default policy (and the specialist's loss tools); rule safety by Model.check_plan here |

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
