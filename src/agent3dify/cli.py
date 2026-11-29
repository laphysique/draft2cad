from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from dotenv import load_dotenv

from .app import run
from .config import DEFAULT_BUILDER_MODEL, DEFAULT_SUPERVISOR_MODEL, DEFAULT_VERIFIER_MODEL, AgentModels


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        epilog=(
            "Model names take a provider prefix: openai:, google_genai:, anthropic: or ollama:, "
            "for example ollama:qwen3.5:27b. Extra settings per provider or model go in the "
            "MODEL_SETTINGS environment variable (JSON), for example "
            '{"ollama": {"num_ctx": 32768}}.'
        ),
    )
    parser.add_argument("--drawing", required=True, help="Path to the source drawing image")
    parser.add_argument(
        "--model",
        "--supervisor-model",
        dest="supervisor_model",
        help=f"Model for the supervisor agent. Overrides SUPERVISOR_MODEL or AGENT_MODEL. Defaults to {DEFAULT_SUPERVISOR_MODEL}.",
    )
    parser.add_argument(
        "--view-detector-model",
        help="Vision model that finds views for extract_view. Overrides VIEW_DETECTOR_MODEL. Defaults to the supervisor model.",
    )
    parser.add_argument(
        "--builder-model",
        "--modeler-model",
        dest="builder_model",
        help=f"Model for the cadquery-builder subagent. Overrides BUILDER_MODEL. Defaults to {DEFAULT_BUILDER_MODEL}.",
    )
    parser.add_argument(
        "--verifier-model",
        help=f"Model for the render-verifier subagent. Overrides VERIFIER_MODEL. Defaults to {DEFAULT_VERIFIER_MODEL}.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    load_dotenv()
    models = AgentModels.from_env().with_overrides(
        supervisor=args.supervisor_model,
        view_detector=args.view_detector_model,
        builder=args.builder_model,
        verifier=args.verifier_model,
    )
    return run(Path(args.drawing), models=models)
