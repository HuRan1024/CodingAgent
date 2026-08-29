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
            "tests/unit/test_deepseek_provider.py::test_provider_retries_recoverable_api_errors_with_increasing_delays",
        ),
        failure_tests=(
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
