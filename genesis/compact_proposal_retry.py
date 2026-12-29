"""Explicit bounded retry feedback for malformed or oversized coding proposals.

This changes instructions, never parses/reconstructs invalid code or increases
the edit/file limits. Ordinary validation and independent promotion remain.
"""
from __future__ import annotations

from .coding import CodingModule


INSTALL_MARKER = "_genesis_compact_proposal_retry_installed"
_ORIGINAL_REPAIR_PROMPT = CodingModule._repair_prompt


def _is_json_failure(error: Exception) -> bool:
    return any(fragment in str(error).lower() for fragment in (
        "malformed json",
        "did not return a complete json",
        "expecting ',' delimiter",
        "invalid control character",
        "unterminated string",
    ))


def _compact_retry_feedback(module: CodingModule, raw: str, error: Exception) -> str:
    message = str(error).lower()
    if "byte limit" in message:
        return (
            "\nCOMPACT_SIZE_RECOVERY: The previous proposal exceeded a strict byte budget. "
            "MAX_EDIT_BYTES is " + str(module.MAX_EDIT_BYTES) + " UTF-8 bytes for replacement edits; "
            "MAX_TOTAL_BYTES is " + str(module.MAX_TOTAL_BYTES) + " bytes for whole-file proposals. "
            "Do NOT emit a files mapping, complete source file, repeated context, or multi-line explanation. "
            "Emit exactly one compact edit in the JSON edits list using an existing path from VALID_PATHS, "
            "the original NUMBERED_CONTEXT line numbers, and a short real replacement under the edit limit. "
            "Use start_line/end_line to replace one complete statement or insert_after_line to add one. "
            "Do not truncate code mechanically, omit required executable bodies, introduce undefined names, "
            "or weaken verification. If the correct fix cannot fit, the provider must not invent a fake fix.\n"
        )
    if _is_json_failure(error):
        return (
            "\nCOMPACT_JSON_RECOVERY: The previous response was not parseable JSON. "
            "Start with { and end with }; output ONE JSON object, no markdown code fence or prose. "
            "Use the edits array exactly as specified by OUTPUT_CONTRACT, including its required edit count. "
            "Use double quotes around keys and strings, escape embedded newlines as \\n and embedded "
            "double quotes as JSON escapes, and never use Python triple quotes outside a JSON string. "
            "Choose a short, syntactically complete edit grounded in NUMBERED_CONTEXT; "
            "do not output a files mapping or a partial JSON object.\n"
        )
    return ""


def _repair_prompt_with_compact_feedback(
    self: CodingModule,
    original_prompt: str,
    raw: str,
    error: Exception,
    attempt: int,
    allowed_paths: tuple[str, ...],
    edit_hint: tuple[str, int],
    require_regression_test: bool = False,
) -> str:
    # Do not prime the next generation with the very malformed JSON it
    # must replace. Keep source context, error details and the output contract.
    previous = "" if _is_json_failure(error) else raw
    base = _ORIGINAL_REPAIR_PROMPT(
        self, original_prompt, previous, error, attempt, allowed_paths, edit_hint,
        require_regression_test=require_regression_test,
    )
    feedback = _compact_retry_feedback(self, raw, error)
    if _is_json_failure(error) and require_regression_test:
        feedback += (
            "The regression-test contract above still applies: include the required "
            "second test edit in the same edits array.\n"
        )
    return base + feedback


def install_compact_proposal_retry() -> None:
    if getattr(CodingModule, INSTALL_MARKER, False):
        return
    CodingModule._repair_prompt = _repair_prompt_with_compact_feedback
    setattr(CodingModule, INSTALL_MARKER, True)
