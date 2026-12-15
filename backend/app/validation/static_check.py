"""
Static code analysis for Ojas: AST syntax validation and Ruff lint checking.
"""

import ast
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Set

from backend.app.schemas.development import CheckIssue, CheckResult

logger = logging.getLogger(__name__)


def _find_ruff_executable() -> Optional[list[str]]:
    """Locate the ruff executable or module invocation command."""
    ruff_path = shutil.which("ruff")
    if ruff_path:
        return [ruff_path]

    # Check python -m ruff
    try:
        res = subprocess.run(
            [sys.executable, "-m", "ruff", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return [sys.executable, "-m", "ruff"]
    except Exception:
        pass

    return None


def check_syntax(code: str, file_path: str = "") -> CheckResult:
    """
    Validate Python syntax using ast.parse.

    Returns CheckResult with passed=True if valid,
    or passed=False with specific line, column, and error details.
    """
    display_path = file_path or "<string>"
    try:
        ast.parse(code, filename=display_path)
        return CheckResult(passed=True, issues=[])
    except (SyntaxError, IndentationError) as exc:
        lineno = getattr(exc, "lineno", 1) or 1
        offset = getattr(exc, "offset", 1) or 1
        msg = getattr(exc, "msg", str(exc)) or str(exc)
        code_str = "E998" if isinstance(exc, IndentationError) else "E999"
        return CheckResult(
            passed=False,
            issues=[
                CheckIssue(
                    line=lineno,
                    col=offset,
                    code=code_str,
                    message=msg,
                )
            ],
        )
    except Exception as exc:
        return CheckResult(
            passed=False,
            issues=[
                CheckIssue(
                    line=1,
                    col=1,
                    code="PARSE_ERR",
                    message=f"Failed to parse AST: {exc}",
                )
            ],
        )


def check_lint(file_path: str) -> CheckResult:
    """
    Run ruff check as a subprocess on the target file.

    Parses JSON output for issues. If ruff is not installed or available,
    logs a debug notice and returns passed=True.
    """
    ruff_cmd = _find_ruff_executable()
    if not ruff_cmd:
        logger.debug("Ruff linter not available in environment; skipping lint check.")
        return CheckResult(passed=True, issues=[])

    target = Path(file_path).resolve()
    if not target.is_file():
        logger.warning("Target file %s does not exist on disk for linting.", file_path)
        return CheckResult(passed=True, issues=[])

    cmd = ruff_cmd + ["check", "--output-format=json", str(target)]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        logger.warning("Ruff lint check timed out for %s", file_path)
        return CheckResult(
            passed=False,
            issues=[CheckIssue(line=1, col=1, code="TIMEOUT", message="Ruff check timed out")],
        )
    except Exception as exc:
        logger.warning("Error running ruff lint: %s", exc)
        return CheckResult(passed=True, issues=[])

    stdout = proc.stdout.strip()
    if proc.returncode == 0 and not stdout:
        return CheckResult(passed=True, issues=[])

    issues = []
    if stdout:
        try:
            entries = json.loads(stdout)
            for item in entries:
                location = item.get("location", {})
                row = location.get("row", 1)
                column = location.get("column", 1)
                rule_code = item.get("code") or "LINT"
                msg = item.get("message") or "Lint issue"
                issues.append(
                    CheckIssue(
                        line=row,
                        col=column,
                        code=rule_code,
                        message=msg,
                    )
                )
        except json.JSONDecodeError:
            # Fallback text regex parsing
            for line in stdout.splitlines():
                match = re.match(r"^.+?:(\d+):(\d+):\s*([A-Z0-9]+)\s*(.+)$", line)
                if match:
                    issues.append(
                        CheckIssue(
                            line=int(match.group(1)),
                            col=int(match.group(2)),
                            code=match.group(3),
                            message=match.group(4).strip(),
                        )
                    )

    passed = len(issues) == 0
    return CheckResult(passed=passed, issues=issues)


def check_html_syntax(
    code: str,
    file_path: str = "",
    related_files: Optional[Dict[str, str]] = None,
) -> CheckResult:
    """Validate HTML markup for basic balance, Python leakage, and JS handler wiring."""
    issues = []
    if re.search(r"^\s*def\s+[a-zA-Z0-9_]+\s*\(", code, re.MULTILINE):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="HTML_PYTHON_DEF",
                message="File contains Python 'def' function syntax instead of HTML markup.",
            )
        )
    if "```" in code:
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="RAW_MARKDOWN",
                message="File contains unextracted markdown code fence backticks.",
            )
        )
    if code.strip() and not ("<" in code and ">" in code):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="HTML_NO_TAGS",
                message="HTML file does not contain any HTML tags.",
            )
        )

    if related_files and not issues:
        js_contents = [
            content
            for path, content in related_files.items()
            if path.lower().endswith((".js", ".jsx", ".ts", ".tsx")) and content
        ]
        if js_contents:
            contract = extract_html_contract(code)
            if contract["handlers"]:
                defined_funcs: Set[str] = set()
                for js_code in js_contents:
                    defined_funcs.update(_extract_defined_js_functions(js_code))
                missing = [h for h in contract["handlers"] if h not in defined_funcs]
                if missing:
                    issues.append(
                        CheckIssue(
                            line=1,
                            col=1,
                            code="HTML_MISSING_JS_HANDLER",
                            message=(
                                "HTML calls onclick/event handler(s) not defined in workspace JS: "
                                f"{', '.join(missing)}."
                            ),
                        )
                    )

    return CheckResult(passed=len(issues) == 0, issues=issues)


def check_css_syntax(code: str, file_path: str = "") -> CheckResult:
    """Validate CSS rules: check brace matching and ensure it is not Python code."""
    issues = []
    if re.search(r"^\s*def\s+[a-zA-Z0-9_]+\s*\(", code, re.MULTILINE):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="CSS_PYTHON_DEF",
                message="File contains Python 'def' function syntax instead of CSS rules.",
            )
        )
    if re.search(r"^\s*class\s+[a-zA-Z0-9_]+(?:\([^\)]*\))?:", code, re.MULTILINE):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="CSS_PYTHON_CLASS",
                message="File contains Python 'class Foo:' definition instead of CSS selectors.",
            )
        )
    if "```" in code:
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="RAW_MARKDOWN",
                message="File contains unextracted markdown code fence backticks.",
            )
        )
    opens = code.count("{")
    closes = code.count("}")
    if opens != closes:
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="CSS_UNBALANCED_BRACES",
                message=f"Mismatched braces: {opens} opening '{{' and {closes} closing '}}'.",
            )
        )
    return CheckResult(passed=len(issues) == 0, issues=issues)


_JS_IGNORED_CALLS: Set[str] = {
    "alert",
    "confirm",
    "prompt",
    "parseInt",
    "parseFloat",
    "Number",
    "String",
    "Boolean",
    "Array",
    "Object",
    "Date",
    "Math",
    "if",
    "for",
    "while",
    "switch",
    "return",
    "function",
}


def extract_html_contract(html_code: str) -> Dict[str, List[str]]:
    """
    Extract inline event handler function names, element IDs, and CSS classes
    referenced in an HTML document.
    """
    handlers: List[str] = []
    seen_handlers: Set[str] = set()
    for dq_val, sq_val in re.findall(
        r'\bon[a-z]+\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
        html_code,
        re.IGNORECASE,
    ):
        attr_val = dq_val or sq_val
        for fn_name in re.findall(r'(?<!\.)\b([a-zA-Z_$][a-zA-Z0-9_$]*)\s*\(', attr_val):
            if fn_name not in _JS_IGNORED_CALLS and fn_name not in seen_handlers:
                seen_handlers.add(fn_name)
                handlers.append(fn_name)

    ids: List[str] = []
    seen_ids: Set[str] = set()
    for el_id in re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', html_code, re.IGNORECASE):
        if el_id not in seen_ids:
            seen_ids.add(el_id)
            ids.append(el_id)

    classes: List[str] = []
    seen_classes: Set[str] = set()
    for cls_attr in re.findall(r'\bclass\s*=\s*["\']([^"\']+)["\']', html_code, re.IGNORECASE):
        for cls_name in cls_attr.split():
            if cls_name not in seen_classes:
                seen_classes.add(cls_name)
                classes.append(cls_name)

    return {"handlers": handlers, "ids": ids, "classes": classes}


def _extract_defined_js_functions(code: str) -> Set[str]:
    """Extract function names defined in a JavaScript file."""
    defined: Set[str] = set()
    defined.update(re.findall(r'\bfunction\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*\(', code))
    defined.update(
        re.findall(
            r'\b(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z_$][a-zA-Z0-9_$]*)\s*=>',
            code,
        )
    )
    defined.update(
        re.findall(
            r'\b(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=\s*(?:async\s+)?function\b',
            code,
        )
    )
    defined.update(
        re.findall(
            r'\b(?:window|globalThis|self)\.([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=',
            code,
        )
    )
    return defined


def _check_js_with_node(code: str) -> List[CheckIssue]:
    """Run `node --check` on JS code if Node.js is available in PATH."""
    node_path = shutil.which("node")
    if not node_path or not code.strip():
        return []

    temp_fd, temp_path = tempfile.mkstemp(suffix=".js", text=True)
    try:
        with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
            f.write(code)
        proc = subprocess.run(
            [node_path, "--check", temp_path],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            err_text = (proc.stderr or proc.stdout or "JavaScript syntax error").strip()
            line_num = 1
            m = re.search(r":(\d+)\b", err_text)
            if m:
                line_num = max(1, int(m.group(1)))
            return [
                CheckIssue(
                    line=line_num,
                    col=1,
                    code="JS_SYNTAX_ERROR",
                    message=err_text.splitlines()[-1] if err_text else "JavaScript syntax error",
                )
            ]
    except Exception as exc:
        logger.debug("Skipping node --check due to error: %s", exc)
    finally:
        try:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        except OSError:
            pass

    return []


def check_js_syntax(
    code: str,
    file_path: str = "",
    related_files: Optional[Dict[str, str]] = None,
) -> CheckResult:
    """
    Validate JavaScript: check braces/parentheses, Python syntax leakage,
    Node.js syntax parsing (if available), and HTML<->JS DOM contract compatibility.
    """
    issues = []
    if re.search(r"^\s*def\s+[a-zA-Z0-9_]+\s*\(", code, re.MULTILINE):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="JS_PYTHON_DEF",
                message="File contains Python 'def' function syntax instead of JavaScript function.",
            )
        )
    if re.search(r"\bself\.[a-zA-Z0-9_]+", code):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="JS_PYTHON_SELF",
                message="File contains Python 'self.' syntax instead of JavaScript 'this.' or variables.",
            )
        )
    if "```" in code:
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="RAW_MARKDOWN",
                message="File contains unextracted markdown code fence backticks.",
            )
        )
    if code.count("{") != code.count("}"):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="JS_UNBALANCED_BRACES",
                message="Mismatched curly braces '{' and '}'.",
            )
        )
    if code.count("(") != code.count(")"):
        issues.append(
            CheckIssue(
                line=1,
                col=1,
                code="JS_UNBALANCED_PARENS",
                message="Mismatched parentheses '(' and ')'.",
            )
        )

    if not issues:
        issues.extend(_check_js_with_node(code))

    # Cross-file HTML <-> JS contract verification
    if related_files:
        html_contents = [
            content
            for path, content in related_files.items()
            if path.lower().endswith((".html", ".htm")) and content
        ]
        if html_contents:
            required_handlers: List[str] = []
            valid_html_ids: Set[str] = set()
            for html in html_contents:
                contract = extract_html_contract(html)
                for h in contract["handlers"]:
                    if h not in required_handlers:
                        required_handlers.append(h)
                valid_html_ids.update(contract["ids"])

            if required_handlers:
                defined_funcs = _extract_defined_js_functions(code)
                missing_handlers = [h for h in required_handlers if h not in defined_funcs]
                if missing_handlers:
                    issues.append(
                        CheckIssue(
                            line=1,
                            col=1,
                            code="JS_MISSING_HTML_HANDLER",
                            message=(
                                "HTML calls onclick/event handler function(s) that are NOT defined in this JS file: "
                                f"{', '.join(missing_handlers)}. You MUST define top-level global functions with these exact names."
                            ),
                        )
                    )

            if valid_html_ids:
                queried_ids = re.findall(
                    r"""document\.getElementById\(\s*["']([^"']+)["']\s*\)""",
                    code,
                )
                unknown_ids = [qid for qid in dict.fromkeys(queried_ids) if qid not in valid_html_ids]
                if unknown_ids:
                    issues.append(
                        CheckIssue(
                            line=1,
                            col=1,
                            code="JS_UNKNOWN_ELEMENT_ID",
                            message=(
                                f"JS references element ID(s) that do NOT exist in HTML: {', '.join(unknown_ids)}. "
                                f"Available HTML element IDs are: {', '.join(sorted(valid_html_ids))}."
                            ),
                        )
                    )

    return CheckResult(passed=len(issues) == 0, issues=issues)


def check_json_syntax(code: str, file_path: str = "") -> CheckResult:
    """Validate JSON format."""
    try:
        json.loads(code)
        return CheckResult(passed=True, issues=[])
    except Exception as exc:
        return CheckResult(
            passed=False,
            issues=[CheckIssue(line=1, col=1, code="JSON_INVALID", message=str(exc))],
        )


def check_file(
    code: str,
    file_path: str = "",
    related_files: Optional[Dict[str, str]] = None,
) -> CheckResult:
    """
    Combined validation: Select appropriate validator by file extension.
    For Python files: runs AST syntax check and Ruff linting.
    For HTML/CSS/JS/JSON: runs format-specific validation (and HTML<->JS contract checks when related_files are supplied).
    """
    ext = Path(file_path).suffix.lower() if file_path else ".py"
    if ext == ".py" or not ext:
        syntax_res = check_syntax(code, file_path=file_path)
        if not syntax_res.passed:
            return syntax_res

        # Syntax passed; perform lint check
        if file_path and Path(file_path).is_file():
            # Target file exists on disk
            return check_lint(file_path)

        # Use a temporary file for linting
        temp_fd, temp_path = tempfile.mkstemp(suffix=".py", text=True)
        try:
            with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
                f.write(code)
            lint_res = check_lint(temp_path)
            return lint_res
        finally:
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except Exception:
                pass
    elif ext in (".html", ".htm"):
        return check_html_syntax(code, file_path=file_path, related_files=related_files)
    elif ext == ".css":
        return check_css_syntax(code, file_path=file_path)
    elif ext in (".js", ".jsx", ".ts", ".tsx"):
        return check_js_syntax(code, file_path=file_path, related_files=related_files)
    elif ext == ".json":
        return check_json_syntax(code, file_path=file_path)

    return CheckResult(passed=True, issues=[])
