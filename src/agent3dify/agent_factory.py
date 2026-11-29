from __future__ import annotations

from langchain.tools import tool

from .agent_loop import Agent, StepLimitReached
from .config import AgentModels
from .execution_guard import ExecutionGuard
from .progress import ProgressReporter
from .prompts import BUILDER_SYSTEM_PROMPT, SUPERVISOR_PROMPT, VERIFIER_SYSTEM_PROMPT
from .tools import (
    make_compare_projection_pair_tool,
    make_edit_file_tool,
    make_image_editor_tool,
    make_read_file_tool,
    make_run_model_tool,
    make_write_file_tool,
)
from .workspace import Workspace, load_resource_text

SUPERVISOR_NAME = "supervisor"
BUILDER_NAME = "cadquery-builder"
VERIFIER_NAME = "render-verifier"


def _skill_text(relative_path: str) -> str:
    """Load a SKILL.md and drop its front matter."""
    text = load_resource_text(relative_path)
    if text.startswith("---"):
        _, _, rest = text[3:].partition("---")
        text = rest
    return text.strip()


def build_agent(
    workspace: Workspace,
    *,
    models: AgentModels,
    guard: ExecutionGuard,
    reporter: ProgressReporter | None = None,
) -> Agent:
    read_file = make_read_file_tool(workspace)
    write_file = make_write_file_tool(workspace)
    edit_file = make_edit_file_tool(workspace)
    run_model = make_run_model_tool(workspace)
    image_editor = make_image_editor_tool(
        workspace,
        view_detector_model=models.view_detector_model(),
    )
    compare_projection_pair = make_compare_projection_pair_tool(workspace)

    builder = Agent(
        name=BUILDER_NAME,
        model=models.builder_model(),
        system_prompt=BUILDER_SYSTEM_PROMPT + "\n\n" + _skill_text("skills/builder/SKILL.md"),
        tools=[read_file, write_file, edit_file, run_model],
        reporter=reporter,
        max_steps=40,
    )
    verifier = Agent(
        name=VERIFIER_NAME,
        model=models.verifier_model(),
        system_prompt=VERIFIER_SYSTEM_PROMPT + "\n\n" + _skill_text("skills/verifier/SKILL.md"),
        tools=[read_file, write_file, image_editor, compare_projection_pair],
        reporter=reporter,
        max_steps=30,
    )

    def run_subagent(agent: Agent, task: str) -> str:
        guard.before_subagent()
        if reporter is not None:
            reporter.subagent_started(agent.name, task)
        try:
            report = agent.run(task)
        except StepLimitReached as exc:
            report = f"Stopped: {exc}."
        guard.after_subagent(agent.name)
        if reporter is not None:
            reporter.subagent_finished(agent.name, report)
        return report

    @tool(parse_docstring=True)
    def run_builder(task: str) -> str:
        """Ask the cadquery-builder to build or revise generated/model.py, run it, and export artifacts.

        Args:
            task: Short description of what to build or fix, naming the workspace files to read.
        """
        return run_subagent(builder, task)

    @tool(parse_docstring=True)
    def run_verifier(task: str) -> str:
        """Ask the render-verifier to compare rendered projections with the drawing and write review/compare_report.json and review/fix_plan.json.

        Args:
            task: Short description of what to check, naming the workspace files to compare.
        """
        return run_subagent(verifier, task)

    return Agent(
        name=SUPERVISOR_NAME,
        model=models.supervisor,
        system_prompt=SUPERVISOR_PROMPT,
        tools=[read_file, image_editor, run_builder, run_verifier],
        reporter=reporter,
        max_steps=30,
    )
