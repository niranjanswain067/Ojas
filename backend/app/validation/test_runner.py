"""
Test runner for Ojas projects.
Executes pytest in a project workspace subprocess and parses JUnit XML results.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from backend.app.validation.static_check import extract_html_contract

logger = logging.getLogger(__name__)

# Base workspace directory (relative to project root)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_DEFAULT_WORKSPACE_DIR = _PROJECT_ROOT / "workspace"


@dataclass
class TestCaseResult:
    """Individual test execution result parsed from pytest/JUnit."""

    __test__ = False

    name: str
    classname: str = ""
    file_path: str = ""
    tc_id: str = ""
    result: str = "passed"  # "passed" | "failed" | "error" | "skipped"
    duration_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    error_message: Optional[str] = None


@dataclass
class TestRunResult:
    """Consolidated results of a pytest execution run."""

    __test__ = False

    success: bool
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    duration_ms: int = 0
    results: List[TestCaseResult] = field(default_factory=list)
    summary: str = ""


class TestRunner:
    """
    Subprocess runner for pytest inside project workspace directories.
    Produces structured test results and JUnit XML breakdown.
    """

    __test__ = False

    def __init__(self, workspace_base: Optional[Path] = None) -> None:
        self.workspace_base = workspace_base or _DEFAULT_WORKSPACE_DIR

    def get_workspace_path(self, project_id: str) -> Path:
        """Resolve workspace directory path for a project."""
        return self.workspace_base / project_id

    def find_test_files(self, workspace_path: Path) -> List[Path]:
        """Scan workspace for test files (test_*.py or *_test.py)."""
        if not workspace_path.exists():
            return []
        test_files = list(workspace_path.glob("**/test_*.py"))
        test_files.extend([f for f in workspace_path.glob("**/*_test.py") if f not in test_files])
        return test_files

    def parse_junit_xml(self, xml_path: Path) -> List[TestCaseResult]:
        """
        Parse JUnit XML report produced by `pytest --junitxml=...`.
        Extracts test case names, durations, failure/error messages.
        """
        results: List[TestCaseResult] = []
        if not xml_path.exists():
            return results

        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()

            # Root can be <testsuites> or <testsuite>
            testcases = root.findall(".//testcase")
            for tc in testcases:
                name = tc.get("name", "unknown")
                classname = tc.get("classname", "")
                time_sec = float(tc.get("time", "0.0") or 0.0)
                duration_ms = int(time_sec * 1000)
                file_attr = tc.get("file", "")

                failure = tc.find("failure")
                error = tc.find("error")
                skipped = tc.find("skipped")
                system_out = tc.find("system-out")
                system_err = tc.find("system-err")

                stdout_text = system_out.text if system_out is not None and system_out.text else ""
                stderr_text = system_err.text if system_err is not None and system_err.text else ""

                if failure is not None:
                    status = "failed"
                    err_msg = failure.get("message") or failure.text or "Assertion failed"
                elif error is not None:
                    status = "error"
                    err_msg = error.get("message") or error.text or "Execution error"
                elif skipped is not None:
                    status = "skipped"
                    err_msg = skipped.get("message") or "Test skipped"
                else:
                    status = "passed"
                    err_msg = None

                results.append(
                    TestCaseResult(
                        name=name,
                        classname=classname,
                        file_path=file_attr,
                        result=status,
                        duration_ms=duration_ms,
                        stdout=stdout_text.strip(),
                        stderr=stderr_text.strip(),
                        error_message=err_msg.strip() if err_msg else None,
                    )
                )
        except Exception as exc:
            logger.warning("Failed to parse JUnit XML %s: %s", xml_path, exc)

        return results

    def run_tests(
        self,
        project_id: str,
        test_timeout: int = 60,
        test_file: Optional[str] = None,
    ) -> TestRunResult:
        """
        Execute pytest in the project workspace directory.
        Returns a structured TestRunResult.
        """
        workspace_path = self.get_workspace_path(project_id)
        if not workspace_path.exists():
            return TestRunResult(
                success=False,
                summary=f"Workspace for project {project_id} does not exist.",
            )

        test_files = self.find_test_files(workspace_path)
        if not test_files and not test_file:
            html_files = list(workspace_path.glob("**/*.html")) + list(workspace_path.glob("**/*.htm"))
            js_files = list(workspace_path.glob("**/*.js"))
            if html_files and js_files:
                return self.run_web_tests(workspace_path, html_files, js_files, test_timeout=test_timeout)
            return TestRunResult(
                success=True,
                total=0,
                summary="No test files found in project workspace.",
            )

        xml_report_path = workspace_path / "result.xml"
        if xml_report_path.exists():
            try:
                xml_report_path.unlink()
            except OSError:
                pass

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "--tb=short",
            f"--junitxml={xml_report_path.name}",
            "-v",
        ]
        if test_file:
            cmd.append(test_file)

        env = os.environ.copy()
        # Set PYTHONPATH so workspace code imports cleanly
        pythonpath = str(workspace_path)
        if "PYTHONPATH" in env:
            pythonpath = f"{pythonpath}{os.pathsep}{env['PYTHONPATH']}"
        env["PYTHONPATH"] = pythonpath

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(workspace_path),
                env=env,
                timeout=test_timeout,
                capture_output=True,
                text=True,
            )
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired:
            return TestRunResult(
                success=False,
                summary=f"Test execution timed out after {test_timeout} seconds.",
            )
        except Exception as exc:
            return TestRunResult(
                success=False,
                summary=f"Failed to execute pytest subprocess: {exc}",
            )

        # Parse the generated JUnit XML
        results = self.parse_junit_xml(xml_report_path)

        # Clean up result.xml if created
        if xml_report_path.exists():
            try:
                xml_report_path.unlink()
            except OSError:
                pass

        # If JUnit XML could not be parsed but tests were executed, fallback to stdout parsing
        if not results and proc.returncode != 0:
            fallback_res = TestCaseResult(
                name="test_execution_failure",
                result="failed" if proc.returncode in (1, 2) else "error",
                stdout=stdout,
                stderr=stderr,
                error_message=stderr or stdout or f"pytest exited with code {proc.returncode}",
            )
            results.append(fallback_res)

        passed = sum(1 for r in results if r.result == "passed")
        failed = sum(1 for r in results if r.result == "failed")
        errors = sum(1 for r in results if r.result == "error")
        skipped = sum(1 for r in results if r.result == "skipped")
        total = len(results)
        total_duration = sum(r.duration_ms for r in results)

        success = (failed == 0 and errors == 0 and total > 0) or (total == 0 and proc.returncode == 0)
        summary = f"{passed} passed, {failed} failed, {errors} errors, {skipped} skipped in {total_duration}ms"

        return TestRunResult(
            success=success,
            total=total,
            passed=passed,
            failed=failed,
            errors=errors,
            skipped=skipped,
            duration_ms=total_duration,
            results=results,
            summary=summary,
        )

    def run_web_tests(
        self,
        workspace_path: Path,
        html_files: List[Path],
        js_files: List[Path],
        test_timeout: int = 30,
    ) -> TestRunResult:
        """
        Execute automated verification for HTML + JavaScript projects using Node.js:
          1. Verify JS syntax & runtime initialization (DOMContentLoaded + HTML IDs).
          2. Verify every HTML inline event handler (onclick/etc.) exists globally in JS.
          3. If HTML defines a calculator button grid with onclick handlers, simulate
             arithmetic (+, -, *, /, div-by-zero, clear) and verify display output.
        """
        node_path = shutil.which("node")
        primary_js = js_files[0].relative_to(workspace_path).as_posix()

        html_payload = []
        all_ids: List[str] = []
        all_handlers: List[str] = []
        onclick_buttons: List[dict] = []

        for hf in sorted(html_files):
            content = hf.read_text(encoding="utf-8", errors="replace")
            contract = extract_html_contract(content)
            for eid in contract["ids"]:
                if eid not in all_ids:
                    all_ids.append(eid)
            for h in contract["handlers"]:
                if h not in all_handlers:
                    all_handlers.append(h)

            for m in re.finditer(
                r'<button\b([^>]*)>(.*?)</button>',
                content,
                re.IGNORECASE | re.DOTALL,
            ):
                attrs, label = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip()
                oc = re.search(r'\bonclick\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', attrs, re.IGNORECASE)
                if oc:
                    oc_val = (oc.group(1) if oc.group(1) is not None else oc.group(2) or "").strip()
                    if oc_val:
                        onclick_buttons.append({"label": label, "onclick": oc_val})

            html_payload.append({"path": hf.relative_to(workspace_path).as_posix(), "content": content})

        js_payload = [
            {
                "path": jf.relative_to(workspace_path).as_posix(),
                "content": jf.read_text(encoding="utf-8", errors="replace"),
            }
            for jf in sorted(js_files)
        ]

        if not node_path:
            return TestRunResult(
                success=True,
                total=0,
                summary="Node.js not available; skipped automated web DOM tests.",
            )

        harness_js = r"""
const fs = require('fs');
const vm = require('vm');

const payload = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const results = [];

function record(name, passed, errorMessage, durationMs) {
    results.push({
        name,
        result: passed ? 'passed' : 'failed',
        error_message: errorMessage || null,
        duration_ms: durationMs || 1,
    });
}

// Build DOM mock populated with all HTML element IDs
const elements = {};
for (const id of payload.ids) {
    const listeners = {};
    elements[id] = {
        id,
        value: '',
        textContent: '',
        innerHTML: '',
        disabled: false,
        style: {},
        classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
        addEventListener(ev, fn) {
            listeners[ev] = listeners[ev] || [];
            listeners[ev].push(fn);
        },
        click() {
            for (const fn of (listeners.click || [])) fn({ target: this, preventDefault() {} });
        },
        focus() {},
        blur() {},
    };
}

const docListeners = {};
const mockDocument = {
    getElementById(id) {
        return elements[id] || null;
    },
    querySelector(sel) {
        if (typeof sel === 'string' && sel.startsWith('#')) {
            return elements[sel.slice(1)] || null;
        }
        return null;
    },
    querySelectorAll() { return []; },
    addEventListener(ev, fn) {
        docListeners[ev] = docListeners[ev] || [];
        docListeners[ev].push(fn);
    },
    createElement(tag) {
        return { tagName: tag, value: '', textContent: '', innerHTML: '', style: {}, classList: { add() {}, remove() {} }, appendChild() {}, addEventListener() {} };
    },
};

const ctx = {
    console,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Date,
    RegExp,
    JSON,
    Error,
    TypeError,
    RangeError,
    SyntaxError,
    parseInt,
    parseFloat,
    isNaN,
    isFinite,
    setTimeout,
    clearTimeout,
    document: mockDocument,
    alert() {},
};
ctx.window = ctx;
ctx.globalThis = ctx;
ctx.self = ctx;
vm.createContext(ctx);

// Test 1: Load JS & fire DOMContentLoaded
let loadOk = true;
const t0 = Date.now();
try {
    for (const jf of payload.jsFiles) {
        vm.runInContext(jf.content, ctx, { filename: jf.path });
    }
    for (const fn of (docListeners.DOMContentLoaded || [])) {
        fn({ target: mockDocument });
    }
    record('test_js_load_and_dom_init', true, null, Date.now() - t0);
} catch (err) {
    loadOk = false;
    record('test_js_load_and_dom_init', false, String(err && err.stack ? err.stack : err), Date.now() - t0);
}

// Test 2: Verify HTML inline event handlers are global functions
if (loadOk && payload.handlers.length > 0) {
    const t1 = Date.now();
    const missing = payload.handlers.filter(h => typeof ctx[h] !== 'function');
    if (missing.length > 0) {
        record(
            'test_html_handlers_defined',
            false,
            'Missing global function(s) called by HTML onclick: ' + missing.join(', '),
            Date.now() - t1
        );
    } else {
        record('test_html_handlers_defined', true, null, Date.now() - t1);
    }
}

// Test 3: Simulate calculator operations if onclick calculator buttons are present
function findButton(candidates) {
    for (const c of candidates) {
        const hit = payload.buttons.find(b => b.label === c || b.onclick === c);
        if (hit) return hit.onclick;
    }
    return null;
}

const calc2 = findButton(['2']);
const calc3 = findButton(['3']);
const calc4 = findButton(['4']);
const calc6 = findButton(['6']);
const calc7 = findButton(['7']);
const calc8 = findButton(['8']);
const calc9 = findButton(['9']);
const calc0 = findButton(['0']);
const opPlus = findButton(['+']);
const opMinus = findButton(['-']);
const opMul = findButton(['*', '×', 'x', 'X']);
const opDiv = findButton(['/', '÷']);
const btnEq = findButton(['=']) || (payload.buttons.find(b => /calc/i.test(b.onclick)) || {}).onclick;
const btnClear = findButton(['C', 'AC', 'CE', 'Clear']) || (payload.buttons.find(b => /clear/i.test(b.onclick)) || {}).onclick;
const displayEl = elements.display || elements.result || Object.values(elements)[0];

if (loadOk && displayEl && calc2 && calc3 && calc4 && calc6 && calc7 && calc8 && calc9 && calc0 && opPlus && opMinus && opMul && opDiv && btnEq) {
    const t2 = Date.now();
    const getDisp = () => String(displayEl.value !== '' ? displayEl.value : displayEl.textContent).trim();
    const reset = () => {
        if (btnClear) vm.runInContext(btnClear, ctx);
        else { displayEl.value = ''; displayEl.textContent = ''; }
    };
    const clickSeq = (seq) => {
        for (const expr of seq) vm.runInContext(expr, ctx);
    };

    const failures = [];
    try {
        reset();
        clickSeq([calc2, opPlus, calc3, btnEq]);
        if (getDisp() !== '5') failures.push(`2 + 3 expected "5", got "${getDisp()}"`);

        reset();
        clickSeq([calc9, opMinus, calc4, btnEq]);
        if (getDisp() !== '5') failures.push(`9 - 4 expected "5", got "${getDisp()}"`);

        reset();
        clickSeq([calc6, opMul, calc7, btnEq]);
        if (getDisp() !== '42') failures.push(`6 * 7 expected "42", got "${getDisp()}"`);

        reset();
        clickSeq([calc8, opDiv, calc2, btnEq]);
        if (getDisp() !== '4') failures.push(`8 / 2 expected "4", got "${getDisp()}"`);

        reset();
        clickSeq([calc8, opDiv, calc0, btnEq]);
        const divZero = getDisp();
        if (!divZero || divZero === 'undefined' || divZero === 'NaN') {
            failures.push(`8 / 0 returned invalid output "${divZero}"`);
        }

        if (btnClear) {
            vm.runInContext(btnClear, ctx);
            const cleared = getDisp();
            if (cleared !== '' && cleared !== '0') {
                failures.push(`Clear expected "" or "0", got "${cleared}"`);
            }
        }
    } catch (err) {
        failures.push('Runtime error during calculator simulation: ' + (err && err.message ? err.message : String(err)));
    }

    if (failures.length > 0) {
        record('test_calculator_operations', false, failures.join('; '), Date.now() - t2);
    } else {
        record('test_calculator_operations', true, null, Date.now() - t2);
    }
}

console.log(JSON.stringify(results));
"""

        payload_obj = {
            "ids": all_ids,
            "handlers": all_handlers,
            "buttons": onclick_buttons,
            "htmlFiles": html_payload,
            "jsFiles": js_payload,
        }

        t_start = time.time()
        payload_path = None
        harness_path = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=".json", mode="w", encoding="utf-8", delete=False
            ) as pf:
                json.dump(payload_obj, pf)
                payload_path = pf.name

            with tempfile.NamedTemporaryFile(
                suffix=".cjs", mode="w", encoding="utf-8", delete=False
            ) as hf:
                hf.write(harness_js)
                harness_path = hf.name

            proc = subprocess.run(
                [node_path, harness_path, payload_path],
                cwd=str(workspace_path),
                capture_output=True,
                text=True,
                timeout=test_timeout,
                encoding="utf-8",
                errors="replace",
            )

            raw_out = (proc.stdout or "").strip()
            parsed_cases = json.loads(raw_out) if raw_out else []
            tc_results: List[TestCaseResult] = []
            for item in parsed_cases:
                tc_results.append(
                    TestCaseResult(
                        name=item["name"],
                        classname="web_tests",
                        file_path=primary_js,
                        result=item["result"],
                        duration_ms=int(item.get("duration_ms", 1)),
                        stdout=raw_out,
                        stderr=proc.stderr or "",
                        error_message=item.get("error_message"),
                    )
                )

            if not tc_results and proc.returncode != 0:
                tc_results.append(
                    TestCaseResult(
                        name="test_web_execution",
                        classname="web_tests",
                        file_path=primary_js,
                        result="error",
                        stderr=proc.stderr or "",
                        error_message=(proc.stderr or f"Node exited with code {proc.returncode}").strip(),
                    )
                )

            passed = sum(1 for r in tc_results if r.result == "passed")
            failed = sum(1 for r in tc_results if r.result == "failed")
            errors = sum(1 for r in tc_results if r.result == "error")
            total = len(tc_results)
            dur_ms = int((time.time() - t_start) * 1000)
            success = total > 0 and failed == 0 and errors == 0
            summary = f"{passed} passed, {failed} failed, {errors} errors in {dur_ms}ms (web/JS verification)"

            return TestRunResult(
                success=success,
                total=total,
                passed=passed,
                failed=failed,
                errors=errors,
                duration_ms=dur_ms,
                results=tc_results,
                summary=summary,
            )
        except Exception as exc:
            logger.warning("Web test execution failed: %s", exc)
            return TestRunResult(
                success=False,
                total=1,
                errors=1,
                results=[
                    TestCaseResult(
                        name="test_web_execution",
                        file_path=primary_js,
                        result="error",
                        error_message=str(exc),
                    )
                ],
                summary=f"Web test execution failed: {exc}",
            )
        finally:
            for tmp in (payload_path, harness_path):
                if tmp and os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
