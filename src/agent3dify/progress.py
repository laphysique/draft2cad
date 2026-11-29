from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .agent_loop import ImageContent
from .config import AgentModels
from .workspace import Workspace


SUBAGENT_LABELS = {
    "cadquery-builder": "builder",
    "render-verifier": "verifier",
}

SUBAGENT_STYLES = {
    "cadquery-builder": "magenta",
    "render-verifier": "yellow",
}


@dataclass(slots=True)
class SubagentState:
    runs: int = 0
    active_runs: int = 0
    status: str = "pending"
    detail: str = "waiting"
    started_at: float | None = None
    finished_at: float | None = None


@dataclass(slots=True)
class Summary:
    status: str
    message: str
    style: str


class ProgressReporter:
    def __init__(
        self,
        *,
        workspace: Workspace,
        models: AgentModels,
        console: Console | None = None,
    ) -> None:
        self.workspace = workspace
        self.models = models
        self.console = console or Console(stderr=True)
        self.started_at = time.monotonic()
        self.subagent_states = {
            name: SubagentState()
            for name in SUBAGENT_LABELS
        }

    def render_run_header(self) -> None:
        table = Table.grid(padding=(0, 2))
        table.add_row("Workspace", str(self.workspace.root))
        table.add_row("Supervisor", self.models.supervisor)
        table.add_row("ViewFinder", self.models.view_detector_model())
        table.add_row("Builder", self.models.builder_model())
        table.add_row("Verifier", self.models.verifier_model())
        self.console.print(Panel(table, title="Agent3dify Run", border_style="blue"))

    def run_started(self) -> None:
        self.render_run_header()
        self._log("supervisor", "started", style="blue")

    def run_finished(self) -> None:
        self._log("supervisor", f"completed in {self._elapsed(self.started_at)}", style="green")

    def subagent_started(self, subagent: str, task: str) -> None:
        state = self.subagent_states.get(subagent)
        if state is None:
            return
        state.runs += 1
        state.active_runs += 1
        state.started_at = time.monotonic()
        state.status = "running"

        if subagent == "cadquery-builder" and state.runs > 1:
            message = f"started revision {state.runs - 1}"
        else:
            message = "started"
        state.detail = message
        self._log(subagent, message, style=SUBAGENT_STYLES[subagent])

        task_text = self._truncate_text(task, max_length=180)
        if task_text:
            self._log(subagent, f"task in: {task_text}", style="dim")

    def subagent_finished(self, subagent: str, report: str) -> None:
        state = self.subagent_states.get(subagent)
        if state is None:
            return
        state.active_runs = max(0, state.active_runs - 1)
        state.finished_at = time.monotonic()

        if report:
            self._log(subagent, f"task out: {self._truncate_text(report, max_length=180)}", style="dim")
        summary = self._summarize_subagent(subagent)
        state.status = summary.status
        state.detail = summary.message
        self._log(subagent, summary.message, style=summary.style)

    def tool_started(self, agent: str, tool_name: str, tool_input: dict[str, Any]) -> None:
        detail = self._summarize_tool_input(tool_name, tool_input)
        self._log(agent, f"tool {tool_name} in: {detail}" if detail else f"tool {tool_name}", style="dim")

    def tool_finished(self, agent: str, tool_name: str, tool_output: Any) -> None:
        detail = self._summarize_tool_output(tool_name, tool_output)
        if detail:
            self._log(agent, f"tool {tool_name} out: {detail}", style="dim")

    def tool_failed(self, agent: str, tool_name: str, error: BaseException) -> None:
        detail = self._truncate_text(str(error), max_length=180) or type(error).__name__
        self._log(agent, f"tool {tool_name} error: {detail}", style="red")

    def report_exception(self, exc: BaseException) -> None:
        self.console.print(f"[bold red]run failed[/bold red] {exc}")

    def report_stop(self, reason: str) -> None:
        self.console.print(f"[bold yellow]run stopped[/bold yellow] {reason}")

    def _summarize_subagent(self, subagent: str) -> Summary:
        if subagent == "cadquery-builder":
            return self._summarize_builder()
        if subagent == "render-verifier":
            return self._summarize_verifier()
        return Summary(status="completed", message="completed", style="green")

    def _summarize_builder(self) -> Summary:
        model_path = self.workspace.root / "generated" / "model.py"
        history_dir = self.workspace.root / "generated" / "history"
        step_path = self.workspace.root / "artifacts" / "model.step"
        stl_path = self.workspace.root / "artifacts" / "model.stl"
        build_report_path = self.workspace.root / "artifacts" / "build_report.json"
        build_report = self._load_json(build_report_path)
        projection_count = len(list((self.workspace.root / "artifacts" / "projections").glob("*.png")))
        history_count = len(list(history_dir.glob("model_r*.py")))

        parts: list[str] = []
        if model_path.exists():
            parts.append("generated model.py")
        if history_count:
            parts.append(f"history={history_count}")
        if step_path.exists():
            parts.append("model.step")
        if stl_path.exists():
            parts.append("model.stl")
        if projection_count:
            parts.append(f"projections={projection_count}")

        summary = build_report.get("summary") if isinstance(build_report, dict) else None
        if isinstance(summary, str) and summary.strip():
            parts.append(summary.strip())

        if step_path.exists():
            return Summary(status="completed", message="completed: " + "; ".join(parts), style="green")
        if model_path.exists():
            return Summary(status="partial", message="partial: " + "; ".join(parts), style="yellow")
        return Summary(status="failed", message="finished without generated/model.py or artifacts", style="red")

    def _summarize_verifier(self) -> Summary:
        compare_report_path = self.workspace.root / "review" / "compare_report.json"
        fix_plan_path = self.workspace.root / "review" / "fix_plan.json"
        compare_report = self._load_json(compare_report_path)
        fix_plan = self._load_json(fix_plan_path)

        if not isinstance(compare_report, dict):
            return Summary(status="failed", message="finished without compare_report.json", style="red")

        status = str(compare_report.get("status", "UNKNOWN"))
        parts = [f"status={status}"]

        overall_score = compare_report.get("overall_score")
        if isinstance(overall_score, int | float):
            parts.append(f"score={overall_score:.3f}")

        views = compare_report.get("views")
        if isinstance(views, dict):
            parts.append(f"views={len(views)}")

        edits = fix_plan.get("edits") if isinstance(fix_plan, dict) else None
        if isinstance(edits, list):
            parts.append(f"edits={len(edits)}")

        if status == "PASS":
            style = "green"
            state = "completed"
        elif status == "WARN":
            style = "yellow"
            state = "warning"
        elif status == "BLOCKED":
            style = "yellow"
            state = "blocked"
        else:
            style = "red"
            state = "failed"

        return Summary(status=state, message="completed: " + "; ".join(parts), style=style)

    def _log(self, source: str, message: str, *, style: str) -> None:
        label = SUBAGENT_LABELS.get(source, source)
        timestamp = time.strftime("%H:%M:%S")
        self.console.print(f"[dim]{timestamp}[/dim] [{style}]{label:>10}[/{style}] {message}")

    def _load_json(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def _truncate_command(self, command: str, max_length: int = 88) -> str:
        compact = " ".join(command.split())
        if len(compact) <= max_length:
            return compact
        return compact[: max_length - 3] + "..."

    def _basename(self, value: Any) -> str | None:
        if not isinstance(value, str) or not value:
            return None
        return Path(value).name

    def _truncate_text(self, text: str, *, max_length: int = 120) -> str:
        compact = " ".join(text.split())
        if len(compact) <= max_length:
            return compact
        return compact[: max_length - 3] + "..."

    def _coerce_text(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            text_value = value.get("text")
            if isinstance(text_value, str):
                return text_value
            content_value = value.get("content")
            if content_value is not None:
                return self._coerce_text(content_value)
        if isinstance(value, dict):
            return json.dumps(value, ensure_ascii=False)
        if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
            parts: list[str] = []
            for item in value:
                text = self._coerce_text(item)
                if text:
                    parts.append(text)
            return " ".join(parts)
        content = getattr(value, "content", None)
        if content is not None:
            return self._coerce_text(content)
        return str(value)

    def _summarize_tool_input(self, tool_name: str, tool_input: dict[str, Any]) -> str | None:
        if tool_name == "image_editor":
            operation = str(tool_input.get("operation", "")).strip() or "edit"
            parts = [operation]
            view_name = tool_input.get("view_name")
            if isinstance(view_name, str) and view_name:
                parts[-1] += f"({view_name})"
            input_path = self._basename(tool_input.get("input_path"))
            if input_path:
                parts.append("from=" + input_path)
            output_path = tool_input.get("output_path")
            if isinstance(output_path, str) and output_path:
                parts.append("to=" + output_path)
            return "; ".join(parts)

        if tool_name == "compare_projection_pair":
            reference = self._basename(tool_input.get("reference_path"))
            candidate = self._basename(tool_input.get("candidate_path"))
            diff = self._basename(tool_input.get("diff_out_path"))
            parts = []
            if reference:
                parts.append(f"ref={reference}")
            if candidate:
                parts.append(f"cand={candidate}")
            if diff:
                parts.append(f"diff={diff}")
            return "; ".join(parts) if parts else None

        if tool_name == "read_file":
            path = tool_input.get("file_path") or tool_input.get("path")
            if isinstance(path, str):
                offset = tool_input.get("offset")
                limit = tool_input.get("limit")
                suffix = []
                if isinstance(offset, int):
                    suffix.append(f"offset={offset}")
                if isinstance(limit, int):
                    suffix.append(f"limit={limit}")
                if suffix:
                    return f"{path}; " + "; ".join(suffix)
                return path

        if tool_name in {"write_file", "edit_file"}:
            path = tool_input.get("file_path") or tool_input.get("path")
            if isinstance(path, str):
                return path

        if not tool_input:
            return None
        return self._truncate_text(self._coerce_text(tool_input), max_length=140)

    def _summarize_tool_output(self, tool_name: str, tool_output: Any) -> str | None:
        if tool_name == "run_model" and isinstance(tool_output, dict):
            if "exit_code" not in tool_output:
                return "failed; " + self._truncate_text(str(tool_output.get("error", "")), max_length=120)
            parts = [f"exit code {tool_output['exit_code']}"]
            artifacts = tool_output.get("artifacts")
            if isinstance(artifacts, list):
                parts.append(f"{len(artifacts)} artifact files")
            if tool_output["exit_code"] != 0:
                error_text = str(tool_output.get("stderr") or tool_output.get("stdout") or "")
                error_lines = [line for line in error_text.splitlines() if line.strip()]
                if error_lines:
                    parts.append(self._truncate_text(error_lines[-1], max_length=120))
            return "; ".join(parts)

        if tool_name == "image_editor" and isinstance(tool_output, dict):
            parts = []
            ok = tool_output.get("ok")
            if ok is False:
                error = tool_output.get("error")
                if isinstance(error, str) and error.strip():
                    parts.append("failed")
                    parts.append(self._truncate_text(error, max_length=120))
                    return "; ".join(parts)
                return "failed"
            output_path = tool_output.get("output_path")
            if isinstance(output_path, str):
                parts.append(output_path)
            size = tool_output.get("size")
            if isinstance(size, list | tuple) and len(size) == 2:
                parts.append(f"size={size[0]}x{size[1]}")
            confidence = tool_output.get("confidence")
            if isinstance(confidence, int | float):
                parts.append(f"confidence={confidence:.2f}")
            reason = tool_output.get("reason")
            if isinstance(reason, str) and reason.strip():
                parts.append("reason=" + self._truncate_text(reason, max_length=80))
            return "; ".join(parts) if parts else "completed"

        if tool_name == "compare_projection_pair" and isinstance(tool_output, dict):
            parts = []
            status = tool_output.get("status")
            if isinstance(status, str):
                parts.append(f"status={status}")
            score = tool_output.get("score")
            if isinstance(score, int | float):
                parts.append(f"score={score:.3f}")
            diff_path = tool_output.get("diff_path")
            if isinstance(diff_path, str):
                parts.append(diff_path)
            return "; ".join(parts) if parts else "completed"

        if tool_name == "read_file" and isinstance(tool_output, ImageContent):
            return f"image, {len(tool_output.data):,} bytes"

        if tool_name == "read_file":
            text = self._coerce_text(tool_output)
            if not text:
                return "empty"
            line_count = len(text.splitlines())
            preview = self._truncate_text(text, max_length=100)
            return f"{line_count} lines; {preview}"

        if tool_name in {"write_file", "edit_file"}:
            text = self._coerce_text(tool_output)
            if not text:
                return "completed"
            line_count = len([line for line in text.splitlines() if line.strip()])
            preview = self._truncate_text(text, max_length=100)
            if line_count > 1:
                return f"{line_count} lines; {preview}"
            return preview

        text = self._coerce_text(tool_output)
        if not text:
            return None
        return self._truncate_text(text, max_length=140)

    def _elapsed(self, started_at: float) -> str:
        total_seconds = max(0, int(time.monotonic() - started_at))
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours:d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"
