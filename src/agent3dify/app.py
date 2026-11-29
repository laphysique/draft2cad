from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

from .agent_factory import build_agent
from .agent_loop import StepLimitReached
from .config import AgentModels
from .execution_guard import ExecutionGuard, StopRunRequested
from .progress import ProgressReporter
from .prompts import MAIN_USER_PROMPT
from .workspace import Workspace, default_workspace, prepare_local_workspace


def run(
    reference_image: Path,
    *,
    workspace: Workspace | None = None,
    models: AgentModels | None = None,
    debug: bool = True,
) -> int:
    load_dotenv()

    reference_image = reference_image.expanduser().resolve()
    if not reference_image.exists():
        raise FileNotFoundError(reference_image)

    workspace = workspace or default_workspace()
    prepare_local_workspace(workspace, reference_image)
    models = models or AgentModels.from_env()

    reporter = ProgressReporter(workspace=workspace, models=models) if debug else None
    guard = ExecutionGuard(workspace=workspace)
    agent = build_agent(workspace, models=models, guard=guard, reporter=reporter)

    if reporter is not None:
        reporter.run_started()
    try:
        final_message = agent.run(MAIN_USER_PROMPT)
    except (StopRunRequested, StepLimitReached) as stop:
        if reporter is not None:
            reporter.report_stop(str(stop))
        final_message = guard.build_stop_message(str(stop))
    except Exception as exc:
        if reporter is not None:
            reporter.report_exception(exc)
        raise
    else:
        if reporter is not None:
            reporter.run_finished()

    print("\n=== FINAL ANSWER ===")
    print(final_message)

    print("\n=== GENERATED FILES ===")
    for path in workspace.list_interesting_files():
        print(path.relative_to(workspace.root))

    print(f"\nWorkspace: {workspace.root}")
    return 0
