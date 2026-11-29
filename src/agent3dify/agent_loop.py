"""A minimal tool-calling agent loop.

Each agent sends its conversation to the chat model, runs the tools the model
asks for, sends the results back, and repeats until the model answers without
asking for a tool.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from .config import model_settings
from .execution_guard import StopRunRequested

if TYPE_CHECKING:
    from .progress import ProgressReporter


@dataclass(frozen=True, slots=True)
class ImageContent:
    """Returned by a tool when the model should see an image."""

    path: str
    mime_type: str
    data: bytes


class StepLimitReached(RuntimeError):
    pass


class Agent:
    def __init__(
        self,
        *,
        name: str,
        model: str,
        system_prompt: str,
        tools: list[BaseTool],
        reporter: ProgressReporter | None = None,
        max_steps: int = 40,
    ) -> None:
        self.name = name
        self.system_prompt = system_prompt
        self.tools = {tool.name: tool for tool in tools}
        self.reporter = reporter
        self.max_steps = max_steps
        chat_model = init_chat_model(model, **model_settings(model))
        self.llm = chat_model.bind_tools(tools) if tools else chat_model

    def run(self, task: str) -> str:
        messages: list[BaseMessage] = [SystemMessage(self.system_prompt), HumanMessage(task)]

        for _ in range(self.max_steps):
            reply = self.llm.invoke(messages)
            messages.append(reply)

            if not reply.tool_calls:
                return _message_text(reply.content)

            images: list[ImageContent] = []
            for index, call in enumerate(reply.tool_calls):
                output = self._call_tool(call["name"], call.get("args") or {})
                if isinstance(output, ImageContent):
                    images.append(output)
                    content = f"Image {output.path} is attached in the next message."
                elif isinstance(output, str):
                    content = output
                else:
                    content = json.dumps(output, ensure_ascii=False, default=str)
                messages.append(
                    ToolMessage(
                        content=content,
                        tool_call_id=call.get("id") or f"call_{index}",
                        name=call["name"],
                    )
                )

            # Chat APIs only accept images in user messages, so images from
            # read_file follow the tool results as one user message.
            if images:
                blocks: list[dict[str, Any]] = []
                for image in images:
                    encoded = base64.b64encode(image.data).decode("ascii")
                    blocks.append({"type": "text", "text": f"Image: {image.path}"})
                    blocks.append(
                        {"type": "image_url", "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"}}
                    )
                messages.append(HumanMessage(content=blocks))

        raise StepLimitReached(f"{self.name} used all {self.max_steps} steps without finishing")

    def _call_tool(self, name: str, args: dict[str, Any]) -> Any:
        tool = self.tools.get(name)
        if tool is None:
            available = ", ".join(sorted(self.tools))
            return f"Error: unknown tool {name!r}. Available tools: {available}."

        if self.reporter is not None:
            self.reporter.tool_started(self.name, name, args)
        try:
            output = tool.invoke(args)
        except StopRunRequested:
            raise
        except Exception as exc:  # noqa: BLE001 - report every tool failure back to the model
            if self.reporter is not None:
                self.reporter.tool_failed(self.name, name, exc)
            return f"Error: {type(exc).__name__}: {exc}"
        if self.reporter is not None:
            self.reporter.tool_finished(self.name, name, output)
        return output


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        ]
        return "\n".join(part for part in parts if part)
    return str(content)
