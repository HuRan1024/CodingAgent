from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS_DOCUMENT = REPOSITORY_ROOT / "docs/REQUIREMENTS.md"
MUST_REQUIREMENT_PATTERN = re.compile(r"^\| (REQ-\d{3}) \| 必须 \|", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class RequirementEvidence:
    components: tuple[str, ...]
    normal_tests: tuple[str, ...]
    failure_tests: tuple[str, ...]


REQUIREMENT_EVIDENCE: dict[str, RequirementEvidence] = {
    "REQ-001": RequirementEvidence(
        components=("src/coding_agent/cli.py", "src/coding_agent/session.py"),
        normal_tests=(
            "tests/integration/test_cli_session.py::test_interactive_session_reuses_core_state_with_summary_only_context",
        ),
        failure_tests=(
            "tests/integration/test_cli_session.py::test_eof_exits_successfully_without_creating_a_task",
            "tests/integration/test_cli_session.py::test_input_keyboard_interrupt_cancels_input_and_continues",
        ),
    ),
    "REQ-002": RequirementEvidence(
        components=(
            "src/coding_agent/session.py",
            "src/coding_agent/agent/controller.py",
        ),
        normal_tests=(
            "tests/integration/test_agent_loop.py::test_agent_returns_ordered_tool_results_to_next_model_request",
        ),
        failure_tests=(
            "tests/integration/test_agent_loop.py::test_controller_sends_summary_instead_of_previous_raw_task",
        ),
    ),
    "REQ-003": RequirementEvidence(
        components=("src/coding_agent/context/manager.py",),
        normal_tests=(
            "tests/unit/test_context_manager.py::test_context_keeps_mandatory_and_recent_content_without_old_raw_task",
            "tests/unit/test_context_manager.py::test_context_selects_assistant_tool_call_and_results_as_one_group",
        ),
        failure_tests=(
            "tests/unit/test_context_manager.py::test_context_marks_exhausted_when_mandatory_content_exceeds_budget",
            "tests/unit/test_context_manager.py::test_context_manager_rejects_invalid_limits",
        ),
    ),
    "REQ-004": RequirementEvidence(
        components=(
            "src/coding_agent/models/base.py",
            "src/coding_agent/models/deepseek.py",
            "src/coding_agent/config.py",
        ),
        normal_tests=(
            "tests/unit/test_deepseek_provider.py::test_provider_parses_text_finish_reason_and_usage",
            "tests/unit/test_config.py::test_config_accepts_environment_overrides",
        ),
        failure_tests=(
            "tests/unit/test_config.py::test_config_requires_api_key",
            "tests/unit/test_deepseek_provider.py::test_provider_maps_authentication_error_without_retry_or_secret_detail",
        ),
    ),
    "REQ-005": RequirementEvidence(
        components=(
            "src/coding_agent/models/types.py",
            "src/coding_agent/models/deepseek.py",
        ),
        normal_tests=(
            "tests/unit/test_deepseek_provider.py::test_provider_parses_multiple_tool_calls",
            "tests/unit/test_types.py::test_assistant_tool_call_and_tool_result_message_are_valid",
        ),
        failure_tests=(
            "tests/unit/test_deepseek_provider.py::test_provider_rejects_tool_arguments_that_are_not_json_objects",
            "tests/unit/test_types.py::test_tool_call_from_dict_rejects_invalid_shapes",
        ),
    ),
    "REQ-006": RequirementEvidence(
        components=(
            "src/coding_agent/models/deepseek.py",
            "src/coding_agent/tools/registry.py",
        ),
        normal_tests=("tests/unit/test_tool_registry.py::test_runtime_wraps_successful_outcome",),
        failure_tests=(
            "tests/unit/test_tool_registry.py::test_runtime_rejects_unknown_tool_and_lists_available_names",
            "tests/unit/test_tool_registry.py::test_runtime_rejects_invalid_arguments_before_execution",
        ),
    ),
    "REQ-007": RequirementEvidence(
        components=(
            "src/coding_agent/tools/base.py",
            "src/coding_agent/tools/registry.py",
        ),
        normal_tests=(
            "tests/unit/test_tool_registry.py::test_registry_generates_deterministic_model_schemas",
            "tests/unit/test_tool_registry.py::test_default_runtime_registers_project_tools_in_stable_order",
        ),
        failure_tests=(
            "tests/unit/test_tool_registry.py::test_registry_rejects_duplicate_tool_names",
            "tests/unit/test_tool_registry.py::test_runtime_hides_unexpected_exception_details",
        ),
    ),
    "REQ-008": RequirementEvidence(
        components=("src/coding_agent/tools/files.py",),
        normal_tests=(
            "tests/unit/test_file_tools.py::test_list_directory_is_shallow_sorted_and_truncated",
            "tests/unit/test_file_tools.py::test_replace_text_is_atomic_and_requires_exact_match_count",
        ),
        failure_tests=(
            "tests/unit/test_file_tools.py::test_file_tool_rejects_escape_without_side_effect",
        ),
    ),
    "REQ-009": RequirementEvidence(
        components=("src/coding_agent/tools/shell.py",),
        normal_tests=("tests/unit/test_shell_tool.py::test_bash_tool_captures_normal_output",),
        failure_tests=(
            "tests/unit/test_shell_tool.py::test_nonzero_exit_is_a_successful_observation",
            "tests/unit/test_shell_tool.py::test_compound_command_stops_at_first_unhandled_failure",
            "tests/unit/test_shell_tool.py::test_pipeline_reports_failure_from_any_stage",
            "tests/unit/test_shell_tool.py::test_timeout_kills_process_group_and_retains_partial_output",
        ),
    ),
    "REQ-010": RequirementEvidence(
        components=(
            "src/coding_agent/tools/policy.py",
            "src/coding_agent/tools/files.py",
        ),
        normal_tests=(
            "tests/unit/test_tool_policy.py::test_workspace_policy_accepts_dot_and_nested_relative_paths",
        ),
        failure_tests=(
            "tests/unit/test_tool_policy.py::test_workspace_policy_rejects_non_posix_or_escaping_paths",
            "tests/unit/test_tool_policy.py::test_workspace_policy_rejects_symlink_escape",
        ),
    ),
    "REQ-011": RequirementEvidence(
        components=("src/coding_agent/tools/shell.py",),
        normal_tests=(
            "tests/unit/test_shell_tool.py::test_bash_tool_captures_normal_output",
            "tests/unit/test_shell_tool.py::test_large_stdout_and_stderr_are_head_tail_truncated",
            "tests/unit/test_shell_tool.py::test_explicit_recovery_can_handle_nonzero_command",
        ),
        failure_tests=(
            "tests/unit/test_shell_tool.py::test_dangerous_command_requires_approval_without_side_effect",
            "tests/unit/test_shell_tool.py::test_timeout_kills_process_group_and_retains_partial_output",
        ),
    ),
    "REQ-012": RequirementEvidence(
        components=(
            "src/coding_agent/agent/controller.py",
            "src/coding_agent/tools/control.py",
        ),
        normal_tests=(
            "tests/unit/test_termination.py::test_update_plan_tool_updates_session_plan_through_runtime",
        ),
        failure_tests=(
            "tests/integration/test_agent_loop.py::test_agent_rejects_execution_before_plan",
        ),
    ),
    "REQ-013": RequirementEvidence(
        components=("src/coding_agent/planning/manager.py",),
        normal_tests=(
            "tests/unit/test_plan_manager.py::test_plan_manager_accepts_refined_text_and_completed_item_removal",
            "tests/unit/test_plan_manager.py::test_plan_manager_allows_completed_item_to_reopen_for_failed_verification",
        ),
        failure_tests=(
            "tests/unit/test_plan_manager.py::test_plan_manager_allows_at_most_one_in_progress_item",
            "tests/unit/test_plan_manager.py::test_plan_update_is_atomic_when_one_transition_is_invalid",
        ),
    ),
    "REQ-014": RequirementEvidence(
        components=(
            "src/coding_agent/agent/controller.py",
            "src/coding_agent/agent/termination.py",
        ),
        normal_tests=(
            "tests/integration/test_failure_recovery.py::test_fake_model_recovers_after_failed_verification",
            "tests/integration/test_agent_loop.py::test_agent_finishes_after_completed_plan_and_successful_verification",
        ),
        failure_tests=(
            "tests/unit/test_termination.py::test_failed_verification_attempt_invalidates_earlier_evidence",
            "tests/unit/test_termination.py::test_successful_mutation_invalidates_earlier_verification",
        ),
    ),
    "REQ-015": RequirementEvidence(
        components=(
            "src/coding_agent/agent/termination.py",
            "src/coding_agent/tools/control.py",
        ),
        normal_tests=(
            "tests/unit/test_termination.py::test_finish_succeeds_only_with_completed_plan_and_observed_evidence",
        ),
        failure_tests=(
            "tests/integration/test_agent_loop.py::test_agent_rejects_finish_without_observed_verification_and_continues",
            "tests/unit/test_termination.py::test_finish_policy_rejects_completed_plan_without_observed_evidence",
        ),
    ),
    "REQ-016": RequirementEvidence(
        components=(
            "src/coding_agent/agent/state.py",
            "src/coding_agent/agent/termination.py",
        ),
        normal_tests=(
            "tests/integration/test_agent_loop.py::test_agent_finishes_after_completed_plan_and_successful_verification",
            "tests/integration/test_agent_loop.py::test_agent_cancel_stops_without_calling_model",
        ),
        failure_tests=(
            "tests/unit/test_termination.py::test_policy_stops_at_total_timeout_without_sleeping",
            "tests/unit/test_termination.py::test_policy_stops_after_consecutive_tool_errors",
            "tests/unit/test_termination.py::test_policy_detects_repeated_action_with_canonical_arguments",
            "tests/unit/test_termination.py::test_policy_stops_at_maximum_iterations",
            "tests/unit/test_termination.py::test_policy_creates_model_failure_decision",
            "tests/unit/test_termination.py::test_policy_stops_when_context_is_exhausted",
        ),
    ),
    "REQ-017": RequirementEvidence(
        components=(
            "src/coding_agent/models/deepseek.py",
            "src/coding_agent/tools/registry.py",
            "src/coding_agent/agent/controller.py",
        ),
        normal_tests=(
            "tests/integration/test_failure_recovery.py::test_fake_model_recovers_after_failed_verification",
            "tests/integration/test_agent_loop.py::test_controller_retries_one_incomplete_model_turn_without_executing_partial_tool",
            "tests/unit/test_deepseek_provider.py::test_provider_retries_recoverable_api_errors_with_increasing_delays",
        ),
        failure_tests=(
            "tests/integration/test_agent_loop.py::test_controller_stops_after_one_incomplete_stream_retry",
            "tests/unit/test_deepseek_provider.py::test_provider_stops_after_three_recoverable_attempts",
            "tests/unit/test_tool_registry.py::test_runtime_hides_unexpected_exception_details",
            "tests/integration/test_agent_loop.py::test_agent_maps_unexpected_controller_failure_to_internal_error",
        ),
    ),
    "REQ-018": RequirementEvidence(
        components=(
            "src/coding_agent/observability/events.py",
            "src/coding_agent/agent/controller.py",
            "src/coding_agent/models/deepseek.py",
        ),
        normal_tests=(
            "tests/integration/test_agent_loop.py::test_controller_emits_ordered_lifecycle_events",
            "tests/unit/test_deepseek_provider.py::test_provider_emits_one_sanitized_event_for_each_actual_retry",
        ),
        failure_tests=(
            "tests/unit/test_events.py::test_recording_sink_recursively_redacts_credentials_and_marked_values",
            "tests/unit/test_events.py::test_emit_safely_does_not_propagate_sink_failure",
        ),
    ),
    "REQ-019": RequirementEvidence(
        components=("src/coding_agent/cli.py",),
        normal_tests=(
            "tests/integration/test_cli_session.py::test_help_clear_and_exit_commands_reset_only_session_contents",
        ),
        failure_tests=(
            "tests/integration/test_cli_session.py::test_blank_input_does_not_call_controller",
            "tests/integration/test_cli_session.py::test_input_keyboard_interrupt_cancels_input_and_continues",
        ),
    ),
    "REQ-020": RequirementEvidence(
        components=(
            "src/coding_agent/permissions/gate.py",
            "src/coding_agent/planning/manager.py",
            "src/coding_agent/tools/control.py",
        ),
        normal_tests=(
            "tests/integration/test_plan_approval.py::test_approved_plan_enters_ask_mode_and_executes_one_approved_write",
            "tests/integration/test_plan_approval.py::test_plan_modification_feedback_requires_revised_structure_and_reapproval",
        ),
        failure_tests=(
            "tests/integration/test_plan_approval.py::test_rejected_plan_keeps_plan_permissions_and_blocks_write",
            "tests/unit/test_permission_gate.py::test_plan_mode_denies_mutating_tools",
        ),
    ),
    "REQ-021": RequirementEvidence(
        components=(
            "src/coding_agent/persistence/store.py",
            "src/coding_agent/persistence/types.py",
        ),
        normal_tests=(
            "tests/integration/test_iteration2_workbench.py::test_same_project_sessions_isolate_state_journals_and_temporary_permissions",
            "tests/integration/test_session_recovery.py::test_two_sessions_in_one_project_restore_independent_history",
        ),
        failure_tests=(
            "tests/integration/test_session_recovery.py::test_session_cannot_be_resumed_from_another_project",
            "tests/unit/test_session_store.py::test_store_rejects_snapshot_state_bound_to_another_workspace",
        ),
    ),
    "REQ-022": RequirementEvidence(
        components=(
            "src/coding_agent/cli.py",
            "src/coding_agent/ui/tui/app.py",
            "src/coding_agent/presentation.py",
        ),
        normal_tests=(
            "tests/integration/test_session_recovery.py::test_interactive_session_commands_switch_and_manage_persisted_sessions",
            "tests/integration/test_iteration2_workbench.py::test_plain_status_commands_present_plan_and_context_without_internal_noise",
        ),
        failure_tests=(
            "tests/integration/test_session_recovery.py::test_session_cannot_be_resumed_from_another_project",
            "tests/integration/test_tui_app.py::test_cancelling_initial_session_picker_closes_without_attaching",
        ),
    ),
    "REQ-023": RequirementEvidence(
        components=(
            "src/coding_agent/models/streaming.py",
            "src/coding_agent/models/deepseek.py",
            "src/coding_agent/agent/controller.py",
        ),
        normal_tests=(
            "tests/unit/test_stream_assembler.py::test_assembler_combines_text_reasoning_and_usage_tail",
            "tests/integration/test_agent_loop.py::test_controller_executes_two_interleaved_streamed_tool_calls",
            "tests/integration/test_agent_loop.py::test_controller_retries_one_incomplete_model_turn_without_executing_partial_tool",
        ),
        failure_tests=(
            "tests/unit/test_stream_assembler.py::test_assembler_rejects_invalid_streams",
            "tests/integration/test_agent_loop.py::test_controller_discards_partial_message_when_stream_fails",
            "tests/integration/test_agent_loop.py::test_controller_stops_after_one_incomplete_stream_retry",
        ),
    ),
    "REQ-024": RequirementEvidence(
        components=(
            "src/coding_agent/models/types.py",
            "src/coding_agent/models/deepseek.py",
            "src/coding_agent/context/manager.py",
        ),
        normal_tests=(
            "tests/unit/test_types.py::test_assistant_reasoning_round_trip",
            "tests/unit/test_deepseek_provider.py::test_provider_replays_reasoning_and_can_enable_thinking",
        ),
        failure_tests=(
            "tests/unit/test_types.py::test_only_assistant_message_can_carry_reasoning_content",
            "tests/unit/test_types.py::test_message_rejects_invalid_reasoning_content",
        ),
    ),
    "REQ-025": RequirementEvidence(
        components=(
            "src/coding_agent/persistence/journal.py",
            "src/coding_agent/persistence/store.py",
            "src/coding_agent/persistence/recorder.py",
        ),
        normal_tests=(
            "tests/integration/test_iteration2_workbench.py::test_iteration2_workbench_completes_and_restores_the_approved_repair",
            "tests/unit/test_session_store.py::test_store_snapshots_and_restores_strict_state_and_pending_interaction",
        ),
        failure_tests=(
            "tests/integration/test_iteration2_workbench.py::test_persistence_ambiguity_stops_without_retrying_the_completed_mutation",
            "tests/unit/test_session_journal.py::test_journal_rejects_corruption_before_the_incomplete_tail",
            "tests/unit/test_session_store.py::test_snapshot_replace_failure_preserves_previous_snapshot",
        ),
    ),
    "REQ-026": RequirementEvidence(
        components=(
            "src/coding_agent/permissions/gate.py",
            "src/coding_agent/permissions/preview.py",
            "src/coding_agent/ui/tui/screens.py",
        ),
        normal_tests=(
            "tests/unit/test_permission_gate.py::test_accept_edits_allows_ordinary_workspace_write",
            "tests/integration/test_tui_app.py::test_permission_modal_defaults_to_cancel_and_records_explicit_deny",
        ),
        failure_tests=(
            "tests/unit/test_permission_gate.py::test_hard_denials_cannot_be_approved",
            "tests/unit/test_permission_gate.py::test_stale_approved_preview_does_not_execute_file_mutation",
        ),
    ),
    "REQ-027": RequirementEvidence(
        components=(
            "src/coding_agent/interaction/broker.py",
            "src/coding_agent/interaction/types.py",
            "src/coding_agent/tools/control.py",
        ),
        normal_tests=(
            "tests/unit/test_interaction_broker.py::test_broker_persists_request_before_waiting_and_decision_before_waking",
            "tests/integration/test_plan_approval.py::test_recovered_ask_user_request_returns_answer_without_model_replay",
        ),
        failure_tests=(
            "tests/unit/test_interaction_broker.py::test_broker_allows_only_one_pending_request",
            "tests/unit/test_interaction_broker.py::test_broker_rejects_wrong_request_or_choice_without_waking_worker",
        ),
    ),
    "REQ-028": RequirementEvidence(
        components=(
            "src/coding_agent/cancellation.py",
            "src/coding_agent/application/runner.py",
            "src/coding_agent/tools/shell.py",
        ),
        normal_tests=(
            "tests/unit/test_shell_tool.py::test_cancellation_kills_process_group_and_retains_bounded_partial_output",
            "tests/integration/test_tui_app.py::test_ctrl_c_cancels_worker_without_exiting_tui",
        ),
        failure_tests=(
            "tests/integration/test_cancellation.py::test_runner_cancels_model_stream_without_committing_partial_assistant",
            "tests/integration/test_iteration2_workbench.py::test_stream_interruption_restores_only_durable_user_input_as_interrupted",
        ),
    ),
    "REQ-029": RequirementEvidence(
        components=(
            "src/coding_agent/cli.py",
            "src/coding_agent/ui/tui/app.py",
            "src/coding_agent/ui/tui/view_model.py",
        ),
        normal_tests=(
            "tests/unit/test_cli_ui_selection.py::test_frontend_selection_respects_terminal_and_explicit_flags",
            "tests/integration/test_tui_app.py::test_tui_streams_to_real_timeline_without_duplicate_final_text",
        ),
        failure_tests=(
            "tests/unit/test_cli_ui_selection.py::test_explicit_tui_reports_why_it_cannot_start",
            "tests/integration/test_tui_app.py::test_closing_tui_cancels_active_worker",
        ),
    ),
    "REQ-030": RequirementEvidence(
        components=(
            "src/coding_agent/context/manager.py",
            "src/coding_agent/presentation.py",
            "src/coding_agent/ui/tui/view_model.py",
        ),
        normal_tests=(
            "tests/integration/test_iteration2_workbench.py::test_plain_status_commands_present_plan_and_context_without_internal_noise",
            "tests/unit/test_tui_view_model.py::test_plan_context_interaction_and_task_status_reduce_independently",
        ),
        failure_tests=(
            "tests/unit/test_context_manager.py::test_context_marks_exhausted_when_mandatory_content_exceeds_budget",
            "tests/unit/test_tui_view_model.py::test_model_failure_discards_partial_draft_and_adds_sanitized_error",
        ),
    ),
}


def _must_requirement_ids() -> set[str]:
    contents = REQUIREMENTS_DOCUMENT.read_text(encoding="utf-8")
    return set(MUST_REQUIREMENT_PATTERN.findall(contents))


def _test_function_exists(node_id: str) -> bool:
    relative_path, separator, function_name = node_id.partition("::")
    if not separator or not function_name.startswith("test_"):
        return False
    source_path = REPOSITORY_ROOT / relative_path
    if not source_path.is_file():
        return False
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=relative_path)
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name
        for node in tree.body
    )


def test_every_must_requirement_has_complete_evidence() -> None:
    must_ids = _must_requirement_ids()

    assert must_ids == set(REQUIREMENT_EVIDENCE)
    for requirement_id, evidence in REQUIREMENT_EVIDENCE.items():
        assert evidence.components, requirement_id
        assert evidence.normal_tests, requirement_id
        assert evidence.failure_tests, requirement_id


def test_all_requirement_evidence_references_existing_sources() -> None:
    for requirement_id, evidence in REQUIREMENT_EVIDENCE.items():
        for component in evidence.components:
            assert (REPOSITORY_ROOT / component).is_file(), (
                requirement_id,
                component,
            )
        for node_id in evidence.normal_tests + evidence.failure_tests:
            assert _test_function_exists(node_id), (requirement_id, node_id)
