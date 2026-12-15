"""
Ojas Orchestrator: Coordinates execution of development tasks, planning,
code generation, static checks, workspace updates, and SSE progress events.
"""

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.agents.development_agent import DevelopmentAgent
from backend.app.events.event_bus import EventBus, get_event_bus
from backend.app.llm.client import LLMClient
from backend.app.metrics import RunMetrics
from backend.app.rag.chunker import chunk_code

try:
    from backend.app.rag.index import IndexManager
except ImportError:
    IndexManager = None  # type: ignore

try:
    from backend.app.rag.search import SearchEngine
except ImportError:
    SearchEngine = None  # type: ignore
from backend.app.schemas.development import DevelopmentPlan, FileSpec
from backend.app.storage.file_store import (
    get_all_workspace_files,
    get_workspace_folders,
    read_file,
    resolve_safe_path,
    write_file,
)
from backend.app.storage.run_store import (
    get_latest_plan,
    get_run,
    save_run,
    save_run_step,
    update_run,
)
from backend.app.storage.test_store import (
    get_next_tc_id,
    get_test_case_by_name_or_function,
    get_test_cases,
    save_test_case,
    save_test_result,
)
from backend.app.storage.bug_store import get_bug_reports, save_bug_report
from backend.app.validation.static_check import check_file
from backend.app.validation.test_runner import TestCaseResult, TestRunResult, TestRunner
from backend.app.tasks.task_manager import TaskManager, get_task_manager

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class RunResult:
    """Structured result of an orchestrated run."""

    run_id: str
    success: bool
    status: str
    message: str = ""
    plan_text: Optional[str] = None
    files_generated: List[str] = field(default_factory=list)
    stop_reason: Optional[str] = None
    errors: List[str] = field(default_factory=list)


class Orchestrator:
    """
    State-machine coordinator for Ojas agent execution:
    IDLE → PLANNING → PLAN_REVIEW → GENERATING → CHECKING → DONE / FAILED
    """

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        search_engine: Optional[SearchEngine] = None,
        task_manager: Optional[TaskManager] = None,
        event_bus: Optional[EventBus] = None,
        mcp_manager: Optional[Any] = None,
    ) -> None:
        self.llm_client = llm_client
        self.search_engine = search_engine
        self.task_manager = task_manager or get_task_manager()
        self.event_bus = event_bus or get_event_bus()
        self.mcp_manager = mcp_manager

    def _get_llm_client(self) -> LLMClient:
        """Resolve LLM client singleton if not explicitly injected."""
        if self.llm_client is not None:
            return self.llm_client
        from backend.app.main import get_llm_client

        client = get_llm_client()
        if client is None:
            raise RuntimeError("LLM client is not initialized or loaded.")
        return client

    def _publish(self, run_id: str, event_type: str, data: Any) -> None:
        """Publish an event to the EventBus."""
        if self.event_bus:
            try:
                self.event_bus.publish(run_id, event_type, data)
            except Exception as exc:
                logger.warning("Failed to publish SSE event %s for run %s: %s", event_type, run_id, exc)

    def _is_cancelled(self, run_id: str) -> bool:
        """Cooperative cancellation probe."""
        if self.task_manager:
            return self.task_manager.is_cancelled(run_id)
        return False

    # -----------------------------------------------------------------------
    # 1. Plan Execution (PLANNING stage)
    # -----------------------------------------------------------------------

    def run_plan(
        self,
        project_id: str,
        prompt: str,
        run_id: Optional[str] = None,
    ) -> RunResult:
        """
        Execute requirement analysis and development plan generation.
        Transitions run into PLAN_REVIEW (status: pending_approval).
        """
        now = _now_iso()
        existing = get_run(run_id) if run_id else None
        if not existing:
            saved = save_run(
                project_id=project_id,
                run_type="plan",
                prompt=prompt,
                status="running",
                run_id=run_id,
            )
            r_id = saved["id"]
        else:
            r_id = existing["id"]
            update_run(r_id, status="running", started_at=now)

        logger.info("Starting run_plan for project %s (run_id: %s)", project_id, r_id)
        start_time = time.time()
        metrics = RunMetrics(run_id=r_id, project_id=project_id)

        # Step 0: Record audit step & publish event
        save_run_step(r_id, step_index=0, stage="planning", status="started", message="Analyzing requirements")
        self._publish(r_id, "stage", {"stage": "planning", "status": "started", "message": "Analyzing requirements..."})

        try:
            llm = self._get_llm_client()
            agent = DevelopmentAgent(
                llm_client=llm,
                search_engine=self.search_engine,
                project_id=project_id,
            )

            if self._is_cancelled(r_id):
                update_run(r_id, status="cancelled", stop_reason="user_cancelled")
                self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled")

            # 1. Inspect existing workspace files
            ws_files = get_all_workspace_files(project_id)

            # 2. Analyze requirements
            analysis = agent.analyze_requirements(prompt)

            if self._is_cancelled(r_id):
                update_run(r_id, status="cancelled", stop_reason="user_cancelled")
                self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled")

            # 3. Generate plan aware of existing workspace files
            plan = agent.generate_plan(prompt, analysis=analysis, existing_files=ws_files)
            plan_text = json.dumps(plan.model_dump(), indent=2)

            duration_ms = int((time.time() - start_time) * 1000)
            metrics.record_stage("planning", time.time() - start_time)
            metrics.finalize("pending_approval")
            update_run(
                r_id,
                status="pending_approval",
                plan_text=plan_text,
                completed_at=_now_iso(),
            )
            save_run_step(
                r_id,
                step_index=1,
                stage="planning",
                status="completed",
                message="Plan generated and awaiting user review",
                duration_ms=duration_ms,
            )

            # Publish completion events
            self._publish(
                r_id,
                "stage",
                {"stage": "planning", "status": "completed", "plan": plan.model_dump()},
            )
            self._publish(
                r_id,
                "plan_ready",
                {"run_id": r_id, "plan_text": plan_text, "status": "pending_approval"},
            )

            # Signal completion so the frontend SSE handler closes the stream
            # and transitions the UI out of the "running" state.
            self._publish(
                r_id,
                "done",
                {"status": "completed", "stop_reason": "plan_ready"},
            )

            return RunResult(
                run_id=r_id,
                success=True,
                status="pending_approval",
                message="Development plan generated successfully. Awaiting approval.",
                plan_text=plan_text,
            )

        except Exception as exc:
            logger.exception("run_plan failed for run %s: %s", r_id, exc)
            metrics.record_stage("planning", time.time() - start_time)
            metrics.finalize("failed")
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            save_run_step(r_id, step_index=1, stage="planning", status="failed", message=str(exc))
            self._publish(r_id, "error", {"message": f"Planning failed: {exc}"})
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(run_id=r_id, success=False, status="failed", message=str(exc), errors=[str(exc)])

    # -----------------------------------------------------------------------
    # 2. Develop Execution (GENERATING & CHECKING stage)
    # -----------------------------------------------------------------------

    def run_develop(
        self,
        project_id: str,
        prompt: str = "",
        plan_text: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> RunResult:
        """
        Execute code generation for each file in the plan with static checks,
        cooperative cancellation, workspace persistence, and code vector indexing.
        """
        now = _now_iso()
        existing = get_run(run_id) if run_id else None
        if not existing:
            saved = save_run(
                project_id=project_id,
                run_type="develop",
                prompt=prompt,
                plan_text=plan_text,
                status="running",
                run_id=run_id,
            )
            r_id = saved["id"]
        else:
            r_id = existing["id"]
            update_run(r_id, status="running", started_at=now)

        logger.info("Starting run_develop for project %s (run_id: %s)", project_id, r_id)
        dev_start = time.time()
        metrics = RunMetrics(run_id=r_id, project_id=project_id)

        try:
            llm = self._get_llm_client()
            agent = DevelopmentAgent(
                llm_client=llm,
                search_engine=self.search_engine,
                project_id=project_id,
            )

            # Resolve plan
            active_plan_text = plan_text
            if not active_plan_text:
                latest = get_latest_plan(project_id)
                if latest and latest.get("plan_text"):
                    active_plan_text = latest["plan_text"]

            if not active_plan_text:
                # No plan exists — generate one and return for user approval.
                # The user must approve the plan via the /approve endpoint,
                # which starts a new develop run with the approved plan text.
                logger.info("No plan found for develop run %s. Generating plan first.", r_id)
                return self.run_plan(project_id, prompt or "Build system", run_id=r_id)

            # Parse plan
            plan_obj = self._parse_plan_object(active_plan_text, prompt)

            self._publish(
                r_id,
                "stage",
                {"stage": "generating", "status": "started", "file_count": len(plan_obj.files)},
            )

            existing_ws_files = get_all_workspace_files(project_id)
            files_generated: List[str] = []
            step_idx = 0
            # Accumulate all file contents so each new or edited file
            # can see what IDs / functions / classes were already defined.
            generated_context: Dict[str, str] = dict(existing_ws_files)

            # Loop through each file in plan
            for file_spec in plan_obj.files:
                if self._is_cancelled(r_id):
                    logger.info("run_develop cancelled by user between files (run %s)", r_id)
                    update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                    self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                    return RunResult(
                        run_id=r_id,
                        success=False,
                        status="cancelled",
                        stop_reason="user_cancelled",
                        files_generated=files_generated,
                    )

                step_idx += 1
                f_path = file_spec.file_path
                is_existing = f_path in existing_ws_files and bool(existing_ws_files[f_path].strip())

                action_label = "editing" if is_existing else "generating"
                self._publish(r_id, "stage", {"stage": "generating", "file": f_path, "status": "started", "action": action_label})
                self._publish(r_id, "file", {"path": f_path, "action": action_label, "status": "started"})

                f_start = time.time()
                if is_existing:
                    # File already exists: EDIT it to preserve working functions
                    other_context = "\n\n".join(
                        f"### {fp}\n```\n{code}\n```"
                        for fp, code in generated_context.items()
                        if fp != f_path
                    )
                    gen_file = agent.edit_file(
                        file_path=f_path,
                        current_code=existing_ws_files[f_path],
                        user_request=prompt or file_spec.description,
                        other_files_context=other_context,
                        max_retries=2,
                        related_files=dict(generated_context),
                    )
                else:
                    # New file: Generate code with AST and lint self-correction
                    prior_files_context = "\n\n".join(
                        f"### Already in project: {fp}\n```\n{code}\n```"
                        for fp, code in generated_context.items()
                    )
                    gen_file = agent.generate_file(
                        file_spec,
                        plan=plan_obj,
                        existing_code=prior_files_context,
                        max_retries=2,
                        related_files=dict(generated_context),
                    )
                duration_ms = int((time.time() - f_start) * 1000)

                # Persist to project workspace
                write_file(project_id, f_path, gen_file.content)
                files_generated.append(f_path)
                # Store this file's updated content for subsequent files
                generated_context[f_path] = gen_file.content

                # AST code chunk indexing
                if IndexManager is not None:
                    try:
                        code_chunks = chunk_code(f_path, gen_file.content, project_id)
                        idx_mgr = IndexManager(project_id)
                        idx_mgr.index_code(f_path, code_chunks)
                    except Exception as exc:
                        logger.warning("Code indexing failed for %s: %s", f_path, exc)

                # Publish file result event
                check_status = "ast_ok" if gen_file.check_result.passed else "check_failed"
                self._publish(
                    r_id,
                    "stage",
                    {"stage": "checking", "file": f_path, "status": "completed", "check_status": check_status},
                )
                self._publish(
                    r_id,
                    "file",
                    {
                        "path": f_path,
                        "action": "created",
                        "status": check_status,
                        "retries": gen_file.retry_count,
                        "issues": [i.model_dump() for i in gen_file.check_result.issues],
                    },
                )

                save_run_step(
                    r_id,
                    step_index=step_idx,
                    stage="generating",
                    status="completed" if gen_file.check_result.passed else "failed",
                    message=f"Created {f_path} (retries={gen_file.retry_count})",
                    duration_ms=duration_ms,
                )

            # Completion
            metrics.record_stage("generating", time.time() - dev_start)
            metrics.finalize("completed")
            update_run(r_id, status="completed", completed_at=_now_iso())
            self._publish(r_id, "stage", {"stage": "generating", "status": "completed"})
            self._publish(
                r_id,
                "done",
                {"status": "completed", "stop_reason": "completed", "files_generated": files_generated},
            )

            try:
                from backend.app.storage.report_writer import ReportWriter
                ReportWriter(project_id).generate_consolidated_report()
            except Exception as rw_exc:
                logger.debug("Failed auto-generating report: %s", rw_exc)

            return RunResult(
                run_id=r_id,
                success=True,
                status="completed",
                message=f"Generated {len(files_generated)} files successfully.",
                files_generated=files_generated,
                plan_text=active_plan_text,
            )

        except Exception as exc:
            logger.exception("run_develop failed for run %s: %s", r_id, exc)
            metrics.record_stage("generating", time.time() - dev_start)
            metrics.finalize("failed")
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            self._publish(r_id, "error", {"message": f"Development failed: {exc}"})
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(run_id=r_id, success=False, status="failed", message=str(exc), errors=[str(exc)])

    # -----------------------------------------------------------------------
    # 3. Test Execution (TESTING stage)
    # -----------------------------------------------------------------------

    def run_test(
        self,
        project_id: str,
        run_id: Optional[str] = None,
        test_file: Optional[str] = None,
    ) -> RunResult:
        """
        Execute tests via TestRunner, record results, and generate bug reports on failure.
        """
        r_id = run_id or str(uuid.uuid4())
        existing = get_run(r_id)
        if not existing:
            save_run(project_id=project_id, run_type="test", status="running", run_id=r_id)
        else:
            update_run(r_id, status="running", started_at=_now_iso())

        self._publish(r_id, "stage", {"stage": "testing", "status": "started"})
        save_run_step(r_id, step_index=0, stage="testing", status="started", message="Running pytest suite")

        runner = TestRunner()
        test_res = runner.run_tests(project_id, test_file=test_file)

        # Save test results
        for tc in test_res.results:
            tc_rec = get_test_case_by_name_or_function(project_id, tc.name)
            if not tc_rec:
                tc_id = tc.tc_id or get_next_tc_id(project_id)
                tc_rec = save_test_case(
                    project_id=project_id,
                    tc_id=tc_id,
                    name=tc.name,
                    file_path=tc.file_path or "tests/test_suite.py",
                    function_name=tc.name,
                )
            tc_record_id = tc_rec["id"]
            tc_id = tc_rec["tc_id"]
            save_test_result(
                run_id=r_id,
                test_case_id=tc_record_id,
                tc_id=tc_id,
                result=tc.result,
                duration_ms=tc.duration_ms,
                stdout=tc.stdout,
                stderr=tc.stderr,
                error_message=tc.error_message,
                project_id=project_id,
            )
            self._publish(r_id, "test", {
                "tc_id": tc_id,
                "name": tc.name,
                "result": tc.result,
                "duration_ms": tc.duration_ms,
                "error_message": tc.error_message,
            })

        # Analyze failures if any
        failures = [t for t in test_res.results if t.result in ("failed", "error")]
        bug_reports = []
        if failures:
            llm_client = None
            try:
                llm_client = self._get_llm_client()
            except Exception:
                pass
            from backend.app.agents.testing_agent import TestingAgent

            agent = TestingAgent(
                llm_client=llm_client,
                search_engine=self.search_engine,
                project_id=project_id,
            )
            bug_reports = agent.analyze_failures(failures, project_id=project_id, run_id=r_id, iteration=0)
            for b in bug_reports:
                self._publish(r_id, "bug", b)

        final_status = "completed" if test_res.success else "failed"
        update_run(r_id, status=final_status, completed_at=_now_iso())
        self._publish(r_id, "stage", {"stage": "testing", "status": "completed"})
        self._publish(r_id, "done", {
            "status": final_status,
            "passed": test_res.passed,
            "failed": test_res.failed,
            "summary": test_res.summary,
        })
        save_run_step(
            r_id,
            step_index=1,
            stage="testing",
            status=final_status,
            message=test_res.summary,
            duration_ms=test_res.duration_ms,
        )

        return RunResult(
            run_id=r_id,
            success=test_res.success,
            status=final_status,
            message=test_res.summary,
            stop_reason="all_passed" if test_res.success else "test_failures",
        )

    # -----------------------------------------------------------------------
    # 4. Automated Fix Loop (FIX_LOOP stage with 3 Stop Conditions)
    # -----------------------------------------------------------------------

    def run_fix_loop(
        self,
        project_id: str,
        iteration_limit: int = 5,
        run_id: Optional[str] = None,
    ) -> RunResult:
        """
        Automated test-and-repair fix loop with three mandatory stop rules:
        1. Stop when all tests pass.
        2. Stop when the same failure repeats across consecutive iterations.
        3. Stop when the iteration limit (e.g. 5) is reached.
        """
        r_id = run_id or str(uuid.uuid4())
        existing = get_run(r_id)
        if not existing:
            save_run(project_id=project_id, run_type="fix_loop", status="running", run_id=r_id, iteration_limit=iteration_limit)
        else:
            update_run(r_id, status="running", started_at=_now_iso())

        iteration = 0
        previous_failures: Optional[frozenset] = None
        step_index = 0
        fix_loop_start = time.time()
        metrics = RunMetrics(run_id=r_id, project_id=project_id)

        runner = TestRunner()
        llm_client = None
        try:
            llm_client = self._get_llm_client()
        except Exception:
            pass

        from backend.app.agents.testing_agent import TestingAgent

        testing_agent = TestingAgent(
            llm_client=llm_client,
            search_engine=self.search_engine,
            project_id=project_id,
        )
        dev_agent = DevelopmentAgent(
            llm_client=llm_client,
            search_engine=self.search_engine,
            project_id=project_id,
        )

        while iteration < iteration_limit:
            iteration += 1
            update_run(r_id, iteration_count=iteration)
            self._publish(r_id, "iteration", {"iteration": iteration, "limit": iteration_limit})
            self._publish(r_id, "stage", {"stage": "testing", "status": "started", "iteration": iteration})

            # Check cooperative cancellation
            if self._is_cancelled(r_id):
                update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled", message="Run cancelled by user.")

            # 1. Run tests
            test_run = runner.run_tests(project_id)
            step_index += 1
            save_run_step(
                r_id,
                step_index=step_index,
                stage="testing",
                status="completed",
                message=f"Iteration {iteration}: {test_run.summary}",
                duration_ms=test_run.duration_ms,
            )

            failures = [t for t in test_run.results if t.result in ("failed", "error")]
            for tc in test_run.results:
                tc_rec = get_test_case_by_name_or_function(project_id, tc.name)
                if not tc_rec:
                    tc_id = tc.tc_id or get_next_tc_id(project_id)
                    tc_rec = save_test_case(
                        project_id=project_id,
                        tc_id=tc_id,
                        name=tc.name,
                        file_path=tc.file_path or "tests/test_suite.py",
                        function_name=tc.name,
                    )
                tc_record_id = tc_rec["id"]
                tc_id = tc_rec["tc_id"]
                save_test_result(
                    run_id=r_id,
                    test_case_id=tc_record_id,
                    tc_id=tc_id,
                    iteration=iteration,
                    result=tc.result,
                    duration_ms=tc.duration_ms,
                    stdout=tc.stdout,
                    stderr=tc.stderr,
                    error_message=tc.error_message,
                    project_id=project_id,
                )
                self._publish(r_id, "test", {
                    "tc_id": tc_id,
                    "name": tc.name,
                    "result": tc.result,
                    "iteration": iteration,
                    "duration_ms": tc.duration_ms,
                    "error_message": tc.error_message,
                })

            # 2. Stop condition 1: All tests pass
            if not failures and test_run.total > 0:
                metrics.fix_loop_iterations = iteration
                metrics.record_stage("testing_and_fixing", time.time() - fix_loop_start)
                metrics.finalize("completed")
                update_run(r_id, status="completed", stop_reason="all_passed", completed_at=_now_iso())
                self._publish(r_id, "stage", {"stage": "done", "status": "completed"})
                self._publish(r_id, "done", {
                    "status": "completed",
                    "stop_reason": "all_passed",
                    "message": "All tests passed successfully!",
                    "iteration": iteration,
                })
                try:
                    from backend.app.storage.report_writer import ReportWriter
                    ReportWriter(project_id).generate_consolidated_report()
                except Exception:
                    pass
                return RunResult(
                    run_id=r_id,
                    success=True,
                    status="completed",
                    stop_reason="all_passed",
                    message=f"All tests passed on iteration {iteration}.",
                )

            # If no tests exist in project workspace
            if test_run.total == 0:
                update_run(r_id, status="completed", stop_reason="no_tests", completed_at=_now_iso())
                self._publish(r_id, "done", {"status": "completed", "stop_reason": "no_tests", "message": "No tests found."})
                return RunResult(run_id=r_id, success=True, status="completed", stop_reason="no_tests", message="No tests found.")

            # 3. Stop condition 2: Same failure repeats (normalize memory addresses like 0x7f1a...)
            current_failure_set = frozenset(
                (f.name, re.sub(r"0x[0-9a-fA-F]+", "0xADDR", f.error_message or ""))
                for f in failures
            )
            if previous_failures is not None and current_failure_set == previous_failures:
                msg = f"Fix loop stopped: same {len(failures)} failure(s) repeated across iterations. Manual intervention required."
                metrics.fix_loop_iterations = iteration
                metrics.record_stage("testing_and_fixing", time.time() - fix_loop_start)
                metrics.finalize("failed")
                update_run(r_id, status="failed", stop_reason="repeated_failure", error_message=msg, completed_at=_now_iso())
                self._publish(r_id, "error", {"message": msg, "stop_reason": "repeated_failure"})
                self._publish(r_id, "done", {
                    "status": "failed",
                    "stop_reason": "repeated_failure",
                    "message": msg,
                    "iteration": iteration,
                })
                return RunResult(
                    run_id=r_id,
                    success=False,
                    status="failed",
                    stop_reason="repeated_failure",
                    message=msg,
                )
            previous_failures = current_failure_set

            # 4. Generate bug reports
            bug_reports = testing_agent.analyze_failures(failures, project_id=project_id, run_id=r_id, iteration=iteration)
            for b in bug_reports:
                self._publish(r_id, "bug", b)

            # 5. Fix each failing function
            for bug in bug_reports:
                if self._is_cancelled(r_id):
                    update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                    self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                    return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled", message="Run cancelled by user.")

                f_path = bug.get("file_path")
                func_name = bug.get("function_name")
                if not f_path:
                    continue

                self._publish(r_id, "stage", {"stage": "fixing", "file": f_path, "function": func_name, "status": "started"})
                try:
                    res = read_file(project_id, f_path)
                    current_code = res.content if hasattr(res, "content") else str(res)
                except Exception:
                    current_code = ""

                if not current_code:
                    continue

                ws_files = get_all_workspace_files(project_id)
                fixed_code = dev_agent.fix_function(bug, current_code, related_files=ws_files)
                write_file(project_id, f_path, fixed_code)

                # Re-check syntax / lint / contract on fixed file
                full_path = resolve_safe_path(project_id, f_path)
                check_res = check_file(fixed_code, str(full_path), related_files=ws_files)
                step_index += 1
                save_run_step(
                    r_id,
                    step_index=step_index,
                    stage="fixing",
                    status="completed" if check_res.passed else "failed",
                    message=f"Applied fix to {f_path}:{func_name or ''} (syntax={'ok' if check_res.passed else 'failed'})",
                )
                self._publish(r_id, "file", {
                    "path": f_path,
                    "action": "fixed",
                    "function": func_name,
                    "status": "ast_ok" if check_res.passed else "check_failed",
                })

        # 6. Stop condition 3: Iteration limit reached
        limit_msg = f"Fix loop stopped: maximum iteration limit ({iteration_limit}) reached without resolving all test failures."
        metrics.fix_loop_iterations = iteration
        metrics.record_stage("testing_and_fixing", time.time() - fix_loop_start)
        metrics.finalize("failed")
        update_run(r_id, status="failed", stop_reason="iteration_limit", error_message=limit_msg, completed_at=_now_iso())
        self._publish(r_id, "error", {"message": limit_msg, "stop_reason": "iteration_limit"})
        self._publish(r_id, "done", {
            "status": "failed",
            "stop_reason": "iteration_limit",
            "message": limit_msg,
            "iteration": iteration,
        })
        return RunResult(
            run_id=r_id,
            success=False,
            status="failed",
            stop_reason="iteration_limit",
            message=limit_msg,
        )

    # -----------------------------------------------------------------------
    # 5. Full Autonomous Agent Pipeline (PLAN → DEVELOP → TEST → FIX)
    # -----------------------------------------------------------------------

    def run_agent(
        self,
        project_id: str,
        prompt: str,
        run_id: Optional[str] = None,
        iteration_limit: int = 5,
    ) -> RunResult:
        """
        One-shot autonomous agent pipeline:
          PLANNING → GENERATING → TESTING → FIXING → (loop until pass or limit)

        The user provides a single prompt. The agent plans, writes all code,
        runs tests, fixes failures, and repeats — without any manual steps.
        """
        from backend.app.config import get_settings

        cfg = get_settings()
        r_id = run_id or str(uuid.uuid4())
        existing = get_run(r_id) if run_id else None
        if not existing:
            save_run(
                project_id=project_id,
                run_type="agent",
                prompt=prompt,
                status="running",
                run_id=r_id,
                iteration_limit=iteration_limit,
            )
        else:
            update_run(
                r_id,
                status="running",
                started_at=_now_iso(),
            )

        self._publish(r_id, "stage", {
            "stage": "agent",
            "status": "started",
            "message": "🤖 Autonomous agent started — planning, coding, testing, fixing...",
        })

        logger.info("run_agent started for project %s (run_id: %s)", project_id, r_id)

        # ── Step 1: PLANNING ─────────────────────────────────────────────────
        self._publish(r_id, "stage", {"stage": "planning", "status": "started", "message": "📋 Generating development plan..."})
        try:
            plan_result = self.run_plan(project_id, prompt=prompt, run_id=str(uuid.uuid4()))
            if not plan_result.success:
                update_run(r_id, status="failed", error_message="Planning failed", completed_at=_now_iso())
                self._publish(r_id, "done", {"status": "failed", "error": "Planning failed"})
                return RunResult(run_id=r_id, success=False, status="failed", message="Planning failed: " + plan_result.message)
            plan_text = plan_result.plan_text
            self._publish(r_id, "stage", {"stage": "planning", "status": "completed", "message": "✅ Plan ready"})
        except Exception as exc:
            logger.exception("run_agent: planning failed: %s", exc)
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(run_id=r_id, success=False, status="failed", message=str(exc))

        # ── Step 2: CODE GENERATION ──────────────────────────────────────────
        self._publish(r_id, "stage", {"stage": "generating", "status": "started", "message": "⚙️ Generating code for all files..."})
        try:
            dev_result = self.run_develop(
                project_id,
                prompt=prompt,
                plan_text=plan_text,
                run_id=str(uuid.uuid4()),
            )
            if not dev_result.success:
                update_run(r_id, status="failed", error_message="Code generation failed", completed_at=_now_iso())
                self._publish(r_id, "done", {"status": "failed", "error": "Code generation failed"})
                return RunResult(run_id=r_id, success=False, status="failed", message="Code generation failed: " + dev_result.message)
            files_generated = dev_result.files_generated
            self._publish(r_id, "stage", {
                "stage": "generating",
                "status": "completed",
                "message": f"✅ Generated {len(files_generated)} file(s): {', '.join(files_generated)}",
            })
        except Exception as exc:
            logger.exception("run_agent: code generation failed: %s", exc)
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(run_id=r_id, success=False, status="failed", message=str(exc))

        # ── Step 3: TEST + FIX LOOP ──────────────────────────────────────────
        self._publish(r_id, "stage", {
            "stage": "testing",
            "status": "started",
            "message": f"🧪 Running tests (up to {iteration_limit} fix iterations)...",
        })
        try:
            fix_result = self.run_fix_loop(
                project_id,
                iteration_limit=iteration_limit,
                run_id=str(uuid.uuid4()),
            )
        except Exception as exc:
            logger.warning("run_agent: fix loop error (non-fatal): %s", exc)
            fix_result = RunResult(run_id=r_id, success=False, status="failed", message=str(exc))

        # ── Final Status ─────────────────────────────────────────────────────
        if fix_result.success:
            final_msg = f"✅ Agent complete — all tests passing. Files: {', '.join(files_generated)}"
            final_status = "completed"
        else:
            stop = fix_result.stop_reason or "unknown"
            final_msg = f"⚠️ Agent finished with stop reason: {stop}. {fix_result.message}"
            final_status = "completed_with_issues"

        update_run(r_id, status=final_status, completed_at=_now_iso(), stop_reason=fix_result.stop_reason)
        self._publish(r_id, "stage", {"stage": "agent", "status": final_status, "message": final_msg})
        self._publish(r_id, "done", {
            "status": final_status,
            "stop_reason": fix_result.stop_reason,
            "files_generated": files_generated,
            "message": final_msg,
        })

        logger.info("run_agent finished for project %s — %s", project_id, final_status)
        return RunResult(
            run_id=r_id,
            success=fix_result.success,
            status=final_status,
            message=final_msg,
            files_generated=files_generated,
            stop_reason=fix_result.stop_reason,
        )

    # -----------------------------------------------------------------------
    # 6. Direct File Editing (EDIT stage)
    # -----------------------------------------------------------------------

    def run_edit(
        self,
        project_id: str,
        prompt: str,
        target_file: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> RunResult:
        """
        Directly inspect and edit existing workspace file(s) based on user prompt,
        preserving all existing functionality and structure.
        """
        now = _now_iso()
        existing = get_run(run_id) if run_id else None
        if not existing:
            saved = save_run(
                project_id=project_id,
                run_type="edit",
                prompt=prompt,
                status="running",
                run_id=run_id,
            )
            r_id = saved["id"]
        else:
            r_id = existing["id"]
            update_run(r_id, status="running", started_at=now)

        logger.info("Starting run_edit for project %s (run_id: %s)", project_id, r_id)
        start_time = time.time()
        metrics = RunMetrics(run_id=r_id, project_id=project_id)

        try:
            ws_files = get_all_workspace_files(project_id)
            if not ws_files:
                logger.info("No files in workspace for edit; delegating to run_agent.")
                return self.run_agent(project_id, prompt, run_id=r_id)

            llm = self._get_llm_client()
            agent = DevelopmentAgent(
                llm_client=llm,
                search_engine=self.search_engine,
                project_id=project_id,
            )

            # Determine files to edit
            targets: List[str] = []
            if target_file and target_file in ws_files:
                targets = [target_file]
            else:
                p_lower = prompt.lower()
                for f in ws_files.keys():
                    f_lower = f.lower()
                    if f_lower in p_lower or Path(f).name.lower() in p_lower:
                        targets.append(f)

                if not targets:
                    if any(w in p_lower for w in ("style", "css", "color", "layout", "design", "background", "font", "theme")):
                        css_files = [f for f in ws_files if f.endswith(".css")]
                        if css_files:
                            targets.extend(css_files)
                    if any(w in p_lower for w in ("html", "button", "input", "ui", "element", "page", "structure")):
                        html_files = [f for f in ws_files if f.endswith((".html", ".htm"))]
                        if html_files:
                            targets.extend(html_files)
                    if any(w in p_lower for w in ("js", "javascript", "script", "logic", "function", "click", "event", "calculate", "math", "add", "subtract")):
                        js_files = [f for f in ws_files if f.endswith((".js", ".ts"))]
                        if js_files:
                            targets.extend(js_files)
                    if any(w in p_lower for w in ("python", "py", "class", "def ", "test", "backend")):
                        py_files = [f for f in ws_files if f.endswith(".py") and not Path(f).name.startswith("test_")]
                        if py_files:
                            targets.extend(py_files)

                if not targets:
                    targets = list(ws_files.keys())

            self._publish(
                r_id,
                "stage",
                {"stage": "editing", "status": "started", "file_count": len(targets), "files": targets},
            )

            edited_files: List[str] = []
            for f_path in targets:
                if self._is_cancelled(r_id):
                    update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                    self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                    return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled")

                self._publish(r_id, "stage", {"stage": "editing", "file": f_path, "status": "started"})
                self._publish(r_id, "file", {"path": f_path, "action": "editing", "status": "started"})

                f_start = time.time()
                other_context = "\n\n".join(
                    f"### {fp}\n```\n{code}\n```"
                    for fp, code in ws_files.items()
                    if fp != f_path
                )
                gen_file = agent.edit_file(
                    file_path=f_path,
                    current_code=ws_files[f_path],
                    user_request=prompt,
                    other_files_context=other_context,
                    max_retries=2,
                    related_files=dict(ws_files),
                )
                duration_ms = int((time.time() - f_start) * 1000)

                write_file(project_id, f_path, gen_file.content)
                ws_files[f_path] = gen_file.content
                edited_files.append(f_path)

                check_status = "ast_ok" if gen_file.check_result.passed else "check_failed"
                self._publish(
                    r_id,
                    "stage",
                    {"stage": "editing", "file": f_path, "status": "completed", "check_status": check_status},
                )
                self._publish(
                    r_id,
                    "file",
                    {
                        "path": f_path,
                        "action": "edited",
                        "status": check_status,
                        "retries": gen_file.retry_count,
                        "issues": [i.model_dump() for i in gen_file.check_result.issues],
                    },
                )

            metrics.record_stage("editing", time.time() - start_time)
            metrics.finalize("completed")
            update_run(r_id, status="completed", completed_at=_now_iso())
            self._publish(r_id, "stage", {"stage": "editing", "status": "completed"})
            self._publish(
                r_id,
                "done",
                {"status": "completed", "stop_reason": "completed", "files_generated": edited_files},
            )

            return RunResult(
                run_id=r_id,
                success=True,
                status="completed",
                message=f"Edited {len(edited_files)} file(s) successfully: {', '.join(edited_files)}",
                files_generated=edited_files,
            )

        except Exception as exc:
            logger.exception("run_edit failed for run %s: %s", r_id, exc)
            metrics.record_stage("editing", time.time() - start_time)
            metrics.finalize("failed")
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            self._publish(r_id, "error", {"message": f"Edit failed: {exc}"})
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(run_id=r_id, success=False, status="failed", message=str(exc), errors=[str(exc)])

    # -----------------------------------------------------------------------
    # 7. MCP Tool-Calling ReAct Agent Loop
    # -----------------------------------------------------------------------

    def run_mcp_agent(
        self,
        project_id: str,
        prompt: str,
        run_id: Optional[str] = None,
        max_steps: int = 10,
        chat_history: Optional[List[Dict[str, str]]] = None,
    ) -> RunResult:
        """
        Execute an Antigravity-style ReAct tool-calling loop powered by built-in
        workspace tools and connected external MCP servers.
        """
        from pathlib import Path
        from backend.app.config import get_settings
        from backend.app.mcp.router import ToolRegistry

        now = _now_iso()
        existing = get_run(run_id) if run_id else None
        if not existing:
            saved = save_run(
                project_id=project_id,
                run_type="mcp_agent",
                prompt=prompt,
                status="running",
                run_id=run_id,
                iteration_limit=max_steps,
            )
            r_id = saved["id"]
        else:
            r_id = existing["id"]
            update_run(r_id, status="running", started_at=now)

        logger.info("Starting run_mcp_agent for project %s (run_id: %s)", project_id, r_id)
        start_time = time.time()
        metrics = RunMetrics(run_id=r_id, project_id=project_id)

        try:
            llm = self._get_llm_client()
            cfg = get_settings()
            registry = ToolRegistry(
                project_id=project_id,
                search_engine=self.search_engine,
                mcp_manager=self.mcp_manager,
            )
            openai_tools = registry.get_openai_tools()

            ws_files = get_all_workspace_files(project_id)
            ws_file_names = sorted(ws_files.keys())
            ws_folders = get_workspace_folders(project_id)
            if len(ws_file_names) > 60:
                ws_summary = ", ".join(ws_file_names[:60]) + f", ... (+{len(ws_file_names) - 60} more; use list_files/search_files)"
            else:
                ws_summary = ", ".join(ws_file_names) if ws_file_names else "(empty workspace)"
            folders_summary = ", ".join(f"{d}/" for d in ws_folders[:40]) if ws_folders else "(none)"

            # Fast conversational path for simple greetings / small-talk (avoids 60s tool-schema overhead)
            cleaned_prompt = prompt.strip().lower()
            is_simple_chat = bool(
                re.fullmatch(
                    r"(hi+|hello+|hey+|hii+|good\s+(morning|afternoon|evening)|how\s+are\s+you\??|who\s+are\s+you\??|thanks?|thank\s+you|ok|okay)[!.\s]*",
                    cleaned_prompt,
                )
            )
            if is_simple_chat:
                chat_sys = (
                    "You are Ojas, an offline AI software engineering assistant inside an IDE. "
                    f"Current workspace files: {ws_summary}. "
                    "Reply warmly, concisely, and naturally, and let the user know you can inspect, build, edit, test, or delete files in this project."
                )
                streamed_parts: List[str] = []
                for tok in llm.stream_with_system(chat_sys, prompt, max_tokens=256, temperature=0.3):
                    if self._is_cancelled(r_id):
                        update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                        self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                        return RunResult(run_id=r_id, success=False, status="cancelled", stop_reason="user_cancelled")
                    streamed_parts.append(tok)
                    self._publish(r_id, "token", {"token": tok})
                reply_text = "".join(streamed_parts).strip() or f"Hello! I'm Ojas. Current files in this project: {ws_summary}. How can I help?"
                if not streamed_parts:
                    self._publish(r_id, "token", {"token": reply_text})
                metrics.record_stage("mcp_agent", time.time() - start_time)
                metrics.finalize("completed")
                update_run(r_id, status="completed", completed_at=_now_iso(), stop_reason="completed")
                self._publish(r_id, "done", {"status": "completed", "stop_reason": "completed", "message": reply_text})
                return RunResult(run_id=r_id, success=True, status="completed", stop_reason="completed", message=reply_text)

            prompt_path = Path(__file__).resolve().parent / "agents" / "prompts" / "react_agent.txt"
            system_prompt = (
                prompt_path.read_text(encoding="utf-8")
                if prompt_path.is_file()
                else "You are Ojas, an autonomous software agent with workspace and MCP tools."
            )
            system_prompt = (
                f"{system_prompt}\n\n"
                f"Current folders in workspace: {folders_summary}\n"
                f"Current files in workspace: {ws_summary}"
            )

            # Smart file retrieval: preload explicitly referenced files, all files for small
            # workspaces (<=4500 chars), or top keyword-ranked files for larger multi-folder projects.
            p_lower = prompt.lower()
            explicit_files: List[str] = [
                fp for fp in ws_file_names
                if fp.lower() in p_lower or Path(fp).name.lower() in p_lower
            ]
            total_chars = sum(len(ws_files[fp]) for fp in ws_file_names)
            if total_chars <= 4500 and not explicit_files:
                preloaded_files = list(ws_file_names)
            elif explicit_files:
                preloaded_files = list(explicit_files)
            elif ws_file_names:
                _stop_words = {
                    "the", "and", "for", "with", "this", "that", "from", "into", "your",
                    "please", "make", "create", "build", "builed", "update", "edit",
                    "change", "fix", "add", "remove", "delete", "file", "files", "folder",
                    "code", "project", "app", "application", "using", "what", "how", "why",
                }
                keywords = [
                    kw for kw in re.findall(r"[a-zA-Z0-9_]{3,}", p_lower)
                    if kw not in _stop_words
                ]
                scored: List[tuple[int, str]] = []
                entry_names = {"index.html", "main.py", "app.py", "script.js", "style.css", "styles.css", "app.tsx"}
                for fp in ws_file_names:
                    fp_lower = fp.lower()
                    content_lower = ws_files.get(fp, "").lower()
                    score = 8 if Path(fp).name.lower() in entry_names else 0
                    for kw in keywords:
                        if kw in fp_lower:
                            score += 30
                        hits = content_lower.count(kw)
                        if hits:
                            score += min(25, hits * 5)
                    scored.append((score, fp))
                scored.sort(key=lambda item: (-item[0], len(ws_files.get(item[1], "")), item[1]))
                preloaded_files = [fp for sc, fp in scored if sc > 0][:5] or [fp for _, fp in scored[:3]]
            else:
                preloaded_files = []

            preloaded_context = ""
            if preloaded_files:
                chunks = []
                used_chars = 0
                for fp in preloaded_files:
                    content = ws_files.get(fp, "")
                    if used_chars + len(content) > 4500:
                        content = content[: max(0, 4500 - used_chars)] + "\n... [truncated]"
                    chunks.append(f"### {fp}\n```\n{content}\n```")
                    used_chars += len(content)
                    if used_chars >= 4500:
                        break
                extra_note = (
                    "\n(Other workspace files exist; call `read_file` or `search_files` if needed.)"
                    if len(preloaded_files) < len(ws_file_names)
                    else ""
                )
                preloaded_context = "\n\n### Current Workspace File Contents\n" + "\n\n".join(chunks) + extra_note

            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": f"{system_prompt}{preloaded_context}"},
            ]
            if chat_history:
                for turn_msg in chat_history[-8:]:
                    role = str(turn_msg.get("role") or "")
                    content = str(turn_msg.get("content") or "").strip()
                    if role in ("user", "assistant") and content:
                        messages.append({"role": role, "content": content[:2000]})
            messages.append({"role": "user", "content": prompt})

            self._publish(
                r_id,
                "stage",
                {
                    "stage": "mcp_agent",
                    "status": "started",
                    "message": f"MCP Agent started with {len(openai_tools)} available tool(s).",
                },
            )

            files_modified: List[str] = []
            tests_verified_clean = False
            final_summary = ""
            step_idx = 0
            has_write_intent = bool(
                re.search(
                    r"\b(add|edit|modify|update|change|fix|create|buil[dt]|develop|generat\w*|design|delete|remove|feature|implement|make|style|refactor|write|button|function|missing|broken|not\s+there|doesn.?t\s+work|put|include|need|want|app|application|website|page|calculator|calculater|todo|game|system)\b",
                    prompt,
                    re.IGNORECASE,
                )
            )
            if has_write_intent and ws_file_names:
                messages[0]["content"] = (
                    f"{messages[0]['content']}\n\n"
                    "EDITING RULE: Existing files are already present. Use `edit_file(file_path, old_text, new_text)` "
                    "to patch ONLY the specific lines that need to change — do NOT rewrite entire files or unchanged code."
                )
            nudged_for_tool = False
            has_streamed_any_step = False

            def _extract_labeled_file_blocks(text: str, known_files: List[str]) -> List[tuple[str, str]]:
                """Extract filename->code pairs when an LLM outputs markdown code blocks instead of <tool_call>."""
                extracted_map: Dict[str, str] = {}
                known_lower = {Path(kf).name.lower(): kf for kf in known_files}
                ext_re = r"[a-zA-Z0-9_\-./\\]+\.(?:html?|css|jsx?|tsx?|py|json|md)"

                # 1. Filename on heading/sentence line right before (or 1 line before) fenced code block
                pattern = re.compile(
                    rf"(?:^|\n)[^\n]*?({ext_re})[^\n]*\r?\n+(?:[^\n`]*\r?\n)?```[a-zA-Z0-9_\-\+]*\r?\n(.*?)```",
                    re.DOTALL | re.IGNORECASE,
                )
                for m in pattern.finditer(text):
                    raw_name = m.group(1).strip().replace("\\", "/")
                    code_body = m.group(2).strip()
                    if not code_body:
                        continue
                    resolved = known_lower.get(Path(raw_name).name.lower(), raw_name)
                    extracted_map[resolved] = code_body

                # 2. Filename in a comment on the first line inside the code block (e.g. <!-- index.html -->, // script.js)
                if not extracted_map:
                    comment_pattern = re.compile(
                        rf"```[a-zA-Z0-9_\-\+]*\r?\n\s*(?:<!--|//|/\*|#)\s*({ext_re})[^\n]*\r?\n(.*?)```",
                        re.DOTALL | re.IGNORECASE,
                    )
                    for m in comment_pattern.finditer(text):
                        raw_name = m.group(1).strip().replace("\\", "/")
                        code_body = m.group(2).strip()
                        if not code_body:
                            continue
                        resolved = known_lower.get(Path(raw_name).name.lower(), raw_name)
                        extracted_map[resolved] = code_body

                # 3. Unlabeled html/css/js fenced blocks in a new workspace -> infer index.html / style.css / script.js
                if not extracted_map and not known_files:
                    lang_map = {"html": "index.html", "css": "style.css", "javascript": "script.js", "js": "script.js"}
                    fence_pattern = re.compile(r"```(html|css|javascript|js)\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)
                    for m in fence_pattern.finditer(text):
                        lang = m.group(1).lower()
                        code_body = m.group(2).strip()
                        if not code_body:
                            continue
                        extracted_map[lang_map[lang]] = code_body

                return list(extracted_map.items())

            def _build_file_diff_payload(fp: str) -> Dict[str, Any]:
                if fp not in ws_files:
                    return {}
                try:
                    current_content = read_file(project_id, fp).content
                except Exception:
                    return {}
                original_content = ws_files[fp]
                if (
                    original_content != current_content
                    and len(original_content) <= 100_000
                    and len(current_content) <= 100_000
                ):
                    return {"original": original_content, "modified": current_content}
                return {}

            def _apply_labeled_file_blocks(blocks: List[tuple[str, str]], step_num: int) -> None:
                nonlocal tests_verified_clean
                for fp, code_body in blocks:
                    self._publish(
                        r_id,
                        "tool_call",
                        {"step": step_num, "tool": "write_file", "arguments": {"file_path": fp}},
                    )
                    res = registry.execute_tool("write_file", {"file_path": fp, "content": code_body})
                    if fp not in files_modified:
                        files_modified.append(fp)
                    tests_verified_clean = False
                    self._publish(
                        r_id,
                        "file",
                        {
                            "path": fp,
                            "action": "edited" if fp in ws_files else "created",
                            "status": "ast_ok" if res.success else "check_failed",
                            **_build_file_diff_payload(fp),
                        },
                    )
                    self._publish(
                        r_id,
                        "tool_result",
                        {
                            "step": step_num,
                            "tool": "write_file",
                            "success": res.success,
                            "output": res.output[:1200],
                        },
                    )

            for step in range(1, max_steps + 1):
                if self._is_cancelled(r_id):
                    update_run(r_id, status="cancelled", stop_reason="user_cancelled", completed_at=_now_iso())
                    self._publish(r_id, "done", {"status": "cancelled", "stop_reason": "user_cancelled"})
                    return RunResult(
                        run_id=r_id,
                        success=False,
                        status="cancelled",
                        stop_reason="user_cancelled",
                        files_generated=files_modified,
                    )

                self._publish(r_id, "iteration", {"iteration": step, "limit": max_steps})
                self._publish(
                    r_id,
                    "stage",
                    {"stage": "mcp_agent", "status": "thinking", "message": f"Thinking (Step {step}/{max_steps})..."},
                )
                streamed_any = False

                def _emit_token(tok: str) -> None:
                    nonlocal streamed_any, has_streamed_any_step
                    if not streamed_any and has_streamed_any_step and tok and not tok.startswith("\n"):
                        self._publish(r_id, "token", {"token": "\n\n"})
                    streamed_any = True
                    has_streamed_any_step = True
                    self._publish(r_id, "token", {"token": tok})

                try:
                    turn = llm.generate_with_tools(
                        messages=messages,
                        tools=openai_tools,
                        max_tokens=cfg.max_tokens,
                        temperature=cfg.temperature,
                        on_token=_emit_token,
                    )
                except TypeError:
                    # Compatibility for simple mock subclasses without on_token
                    turn = llm.generate_with_tools(
                        messages=messages,
                        tools=openai_tools,
                        max_tokens=cfg.max_tokens,
                        temperature=cfg.temperature,
                    )

                if turn.content:
                    if not streamed_any:
                        prefix = "\n\n" if has_streamed_any_step else ""
                        self._publish(r_id, "token", {"token": f"{prefix}{turn.content}\n"})
                        has_streamed_any_step = True
                    final_summary = turn.content

                # Apply labeled markdown file blocks whenever the model outputs code blocks instead of
                # write_file/edit_file tool calls — even if it also emitted run_tests at the end.
                explicit_write_targets = {
                    str(tc.arguments.get("file_path") or "").strip()
                    for tc in turn.tool_calls
                    if tc.name in ("write_file", "edit_file") and isinstance(tc.arguments, dict)
                }
                if has_write_intent and turn.content:
                    labeled_blocks = [
                        (fp, code_body)
                        for fp, code_body in _extract_labeled_file_blocks(turn.content, ws_file_names)
                        if fp not in explicit_write_targets
                    ]
                    if labeled_blocks:
                        _apply_labeled_file_blocks(labeled_blocks, step)

                if not turn.tool_calls:
                    # If the model was cut off mid-code-block (odd number of ``` fences), ask it to complete remaining files
                    fence_count = (turn.content or "").count("```")
                    if fence_count % 2 == 1 and step < max_steps:
                        already_written = ", ".join(files_modified) if files_modified else "none"
                        messages.append({"role": "assistant", "content": turn.content})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    f"Your response was cut off mid-file (files already saved: {already_written}). "
                                    "Write the complete remaining/incomplete file(s) now using `write_file` "
                                    "(do not repeat files already saved), then call `run_tests`."
                                ),
                            }
                        )
                        continue

                    if has_write_intent and not files_modified and not nudged_for_tool and step < max_steps:
                        nudged_for_tool = True
                        messages.append({"role": "assistant", "content": turn.content})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "You did not modify any workspace file yet. "
                                    'Call `edit_file` or `write_file` now using <tool_call>{"name": "edit_file", "arguments": {"file_path": "...", "old_text": "...", "new_text": "..."}}</tool_call> '
                                    "to apply the requested changes directly to the project files."
                                ),
                            }
                        )
                        continue

                    # Guard: if files were written/modified without running tests afterward, verify now
                    if files_modified and not tests_verified_clean and step < max_steps:
                        auto_test = registry.execute_tool("run_tests", {})
                        self._publish(
                            r_id,
                            "tool_call",
                            {"step": step, "tool": "run_tests", "arguments": {}},
                        )
                        self._publish(
                            r_id,
                            "tool_result",
                            {
                                "step": step,
                                "tool": "run_tests",
                                "success": auto_test.success,
                                "output": auto_test.output[:1200],
                            },
                        )
                        if auto_test.success:
                            tests_verified_clean = True
                            break
                        messages.append({"role": "assistant", "content": turn.content or "Finished initial edits."})
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "Automated verification `run_tests` failed:\n"
                                    f"{auto_test.output}\n\n"
                                    "Please inspect and fix the failing file(s) using `write_file`, then re-run `run_tests`."
                                ),
                            }
                        )
                        continue
                    break

                # Record assistant tool-call turn
                messages.append(
                    {
                        "role": "assistant",
                        "content": turn.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments),
                                },
                            }
                            for tc in turn.tool_calls
                        ],
                    }
                )

                for tc in turn.tool_calls:
                    self._publish(
                        r_id,
                        "tool_call",
                        {"step": step, "tool": tc.name, "arguments": tc.arguments},
                    )
                    res = registry.execute_tool(tc.name, tc.arguments)

                    if tc.name in ("write_file", "edit_file") and isinstance(tc.arguments, dict):
                        fp = str(tc.arguments.get("file_path") or "").strip()
                        if fp:
                            if fp not in files_modified:
                                files_modified.append(fp)
                            tests_verified_clean = False
                            self._publish(
                                r_id,
                                "file",
                                {
                                    "path": fp,
                                    "action": "edited" if (tc.name == "edit_file" or fp in ws_files) else "created",
                                    "status": "ast_ok" if res.success else "check_failed",
                                    **_build_file_diff_payload(fp),
                                },
                            )
                    elif tc.name == "delete_file" and isinstance(tc.arguments, dict):
                        fp = str(tc.arguments.get("file_path") or "").strip()
                        if fp:
                            tests_verified_clean = False
                            self._publish(
                                r_id,
                                "file",
                                {
                                    "path": fp,
                                    "action": "deleted",
                                    "status": "deleted" if res.success else "error",
                                },
                            )
                    elif tc.name == "run_tests":
                        tests_verified_clean = res.success
                        self._publish(
                            r_id,
                            "test",
                            {
                                "tc_id": f"STEP-{step}",
                                "name": "mcp_run_tests",
                                "result": "passed" if res.success else "failed",
                                "error_message": None if res.success else res.output[:500],
                            },
                        )

                    truncated_out = res.output if len(res.output) <= 2500 else f"{res.output[:2500]}\n... [truncated]"
                    self._publish(
                        r_id,
                        "tool_result",
                        {
                            "step": step,
                            "tool": tc.name,
                            "success": res.success,
                            "output": truncated_out[:1200],
                        },
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": truncated_out,
                        }
                    )
                    step_idx += 1
                    save_run_step(
                        r_id,
                        step_index=step_idx,
                        stage="mcp_agent",
                        status="completed" if res.success else "failed",
                        message=f"Tool {tc.name}: {'ok' if res.success else 'error'}",
                    )

            metrics.record_stage("mcp_agent", time.time() - start_time)
            metrics.finalize("completed")
            update_run(r_id, status="completed", completed_at=_now_iso(), stop_reason="completed")
            self._publish(r_id, "stage", {"stage": "mcp_agent", "status": "completed"})
            self._publish(
                r_id,
                "done",
                {
                    "status": "completed",
                    "stop_reason": "completed",
                    "files_generated": files_modified,
                    "message": final_summary or f"MCP Agent completed ({len(files_modified)} file(s) updated).",
                },
            )
            return RunResult(
                run_id=r_id,
                success=True,
                status="completed",
                stop_reason="completed",
                message=final_summary or f"MCP Agent completed ({len(files_modified)} file(s) updated).",
                files_generated=files_modified,
            )

        except Exception as exc:
            logger.exception("run_mcp_agent failed for run %s: %s", r_id, exc)
            metrics.record_stage("mcp_agent", time.time() - start_time)
            metrics.finalize("failed")
            update_run(r_id, status="failed", error_message=str(exc), completed_at=_now_iso())
            self._publish(r_id, "error", {"message": f"MCP Agent failed: {exc}"})
            self._publish(r_id, "done", {"status": "failed", "error": str(exc)})
            return RunResult(
                run_id=r_id,
                success=False,
                status="failed",
                message=str(exc),
                errors=[str(exc)],
            )

    # -----------------------------------------------------------------------
    # Helper: Plan Parsing
    # -----------------------------------------------------------------------

    def _parse_plan_object(self, plan_text: str, fallback_prompt: str = "") -> DevelopmentPlan:
        """Parse raw plan JSON or markdown into a structured DevelopmentPlan."""
        try:
            # Try raw json
            data = json.loads(plan_text)
            return DevelopmentPlan(**data)
        except Exception:
            pass

        # Try extracting ```json block
        from backend.app.agents.development_agent import DevelopmentAgent

        dummy_agent = DevelopmentAgent(llm_client=None)  # type: ignore
        extracted = dummy_agent._extract_json_block(plan_text)
        try:
            data = json.loads(extracted)
            return DevelopmentPlan(**data)
        except Exception:
            pass

        # Fallback to single file plan
        default_file = FileSpec(
            file_path="main.py",
            description="Core implementation file",
            classes=[],
            functions=["main"],
            dependencies=[],
            order=1,
        )
        return DevelopmentPlan(
            project_name="OjasProject",
            plan_summary=fallback_prompt or "Default plan",
            files=[default_file],
        )
