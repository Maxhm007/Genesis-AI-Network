from pathlib import Path


CONTROLLER = Path(".github/workflows/genesis-agentic-lab-recovery.yml")
WORKER = Path(".github/workflows/genesis-bounded-repair-worker.yml")
REPAIR_ENGINE = Path("scripts/github_issue_autorepair.py")


def test_agentic_lab_is_single_recovery_scheduler() -> None:
    text = CONTROLLER.read_text(encoding="utf-8")
    # Push also enters dispatch-agentic-pool, so it must not acquire a separate
    # concurrency group and race a scheduled or manually dispatched controller.
    assert "group: ${{ github.event_name == 'pull_request' && format('genesis-agentic-lab-recovery-pr-{0}', github.event.pull_request.number) || 'genesis-agentic-lab-recovery' }}" in text
    assert "genesis-agentic-lab-recovery-validation" not in text
    assert "if: github.event_name != 'pull_request'" in text
    assert "cancel-in-progress: false" in text
    assert "agentic_parallel_dispatch.py" in text
    assert "issues: write" in text
    assert "actions: write" in text


def test_worker_is_per_issue_serialized_and_bounded() -> None:
    text = WORKER.read_text(encoding="utf-8")

    assert "group: genesis-bounded-repair-${{ inputs.issue_number }}" in text
    assert "cancel-in-progress: false" in text
    assert "timeout-minutes: 90" in text
    assert "issue_number:" in text


def test_worker_uses_existing_guarded_repair_engine() -> None:
    worker = WORKER.read_text(encoding="utf-8")
    engine = REPAIR_ENGINE.read_text(encoding="utf-8")

    assert "python scripts/github_issue_autorepair.py" in worker
    assert "SelfDevelopmentExecutor" in engine
    assert "allowed_issue_repair_paths" in engine
    assert "restricted_issue_targets" in engine
    assert "MAX_VALIDATION_ATTEMPTS = 3" in engine


def test_worker_uses_free_replaceable_bounded_coder() -> None:
    text = WORKER.read_text(encoding="utf-8")

    assert "Qwen/Qwen2.5-Coder-0.5B-Instruct" in text
    assert "Qwen/Qwen2.5-Coder-1.5B-Instruct" in text
    assert "GENESIS_PROVIDER_MAX_NEW_TOKENS: '512'" in text
    assert "GENESIS_REPAIR_ESCALATION_MAX_NEW_TOKENS: '128'" in text
    assert "GENESIS_PROVIDER_TIMEOUT_SECONDS: '300'" in text
    assert "scripts/pulse_coding_provider.py" in text


def test_worker_blocks_control_plane_targets() -> None:
    text = WORKER.read_text(encoding="utf-8")

    assert '"$target" != genesis/*.py' in text
    assert "genesis/security.py" in text
    assert "genesis/selfdev.py" in text
    assert "genesis/issue_solver.py" in text
    assert "genesis/autonomy_guard.py" in text
    assert "No code was changed" in text


def test_candidate_scope_is_exact_target_plus_matching_test() -> None:
    text = WORKER.read_text(encoding="utf-8")

    assert 'target_test="tests/test_$(basename "$TARGET" .py).py"' in text
    assert 'if [[ "$path" != "$TARGET" && "$path" != "$target_test" ]]' in text
    assert "Rejected out-of-scope candidate path" in text


def test_promotion_requires_fresh_full_validation_and_exact_main_push() -> None:
    text = WORKER.read_text(encoding="utf-8")

    assert "python -m py_compile \"$TARGET\"" in text
    assert 'python -m pytest -q "$target_test"' in text
    assert text.count("python -m pytest -q") >= 3
    assert "for integration_attempt in 1 2 3" in text
    assert 'git cherry-pick "$CANDIDATE_SHA"' in text
    assert 'latest_main=$(git rev-parse origin/main)' in text
    assert 'git push origin HEAD:main' in text


def test_issue_closes_only_after_post_promotion_verification() -> None:
    text = WORKER.read_text(encoding="utf-8")

    reset_at = text.index("git reset --hard origin/main")
    final_tests_at = text.index("python -m pytest -q", reset_at)
    verified_at = text.index("--add-label genesis-verified", final_tests_at)
    close_at = text.index("genesis-issue-closure-manager.yml", verified_at)

    assert reset_at < final_tests_at < verified_at < close_at


def test_both_selected_models_are_cached_before_inference():
    for workflow, pair in (
        (WORKER, '"$GENESIS_REPAIR_FALLBACK_MODEL" "$GENESIS_REPAIR_ESCALATION_MODEL"'),
        (WORKER.with_name("genesis-agentic-strategy-worker.yml"), '"$primary_model" "$escalation_model"'),
    ):
        text = workflow.read_text(encoding="utf-8")
        assert (text.index("uses: actions/cache") < text.index("timeout 600 python - " + pair)
                < text.index("snapshot_download(model") < text.index("nohup python scripts/pulse_coding_provider.py"))
        assert "scripts/local_reasoning_provider.py" not in text
