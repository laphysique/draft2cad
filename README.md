# draft2cad

A tool for converting 2D drawings into 3D models using a combination of AI agents.

> **Credit:** draft2cad is a fork of [agent3dify](https://github.com/neka-nat/agent3dify) by [neka-nat](https://github.com/neka-nat), which itself grew out of their [cad3dify](https://github.com/neka-nat/cad3dify). The original design, prompts, CadQuery template and demo are their work. This fork replaces the deepagents dependency with its own agent loop and makes view extraction model-agnostic instead of calling Gemini directly. Released under the MIT License; see [LICENSE](LICENSE).

The root agent uses the following tools and subagents to operate:

- image_editor Tool
- CadQuery Builder
- Render Verifier

The image_editor Tool is an optional preprocessing tool: `extract_outline` makes a black-and-white copy of the drawing with plain image processing, while `extract_view` asks a vision model (`VIEW_DETECTOR_MODEL`, by default the supervisor model) to find a target view and crops it deterministically. The Render Verifier is an optional review subagent.

The CadQuery Builder is the primary subagent. It is responsible for building the 3D model from the drawing image with optional preprocessing views and verifier guidance.

```mermaid
flowchart TD
    U[User] --> S[Supervisor]

    S <-->|optional preprocessing| E[image_editor Tool]
    S <-->|build/revision task| B[CadQuery Builder]
    S <-->|verification| V[Render Verifier]
    V <--> E
```

## Installation

```bash
uv sync
cp .env.sample .env
# Edit .env to set your API keys
```

## Usage

Run the agent with the default models:

```bash
uv run draft2cad --drawing data/b9-1.png
```

Run the agent with custom models:

```bash
uv run draft2cad \
  --drawing data/b9-1.png \
  --model openai:gpt-5 \
  --view-detector-model gemini-3-flash-preview \
  --builder-model google_genai:gemini-3.1-pro-preview \
  --verifier-model google_genai:gemini-3.1-flash-preview
```

### Model backends

Each agent's model is `<provider>:<model>`, set on the command line or in `.env` (`SUPERVISOR_MODEL`, `VIEW_DETECTOR_MODEL`, `BUILDER_MODEL`, `VERIFIER_MODEL`). Command-line flags override `.env`.

| Provider prefix | Example | Key |
|---|---|---|
| `openai:` | `openai:gpt-5` | `OPENAI_API_KEY` |
| `google_genai:` | `google_genai:gemini-3-flash-preview` | `GOOGLE_API_KEY` |
| `anthropic:` | `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `ollama:` | `ollama:qwen3.5:27b` | none (local Ollama server) |

Extra settings go in `MODEL_SETTINGS`, a JSON object keyed by provider or full model name; exact model names override provider settings:

```bash
MODEL_SETTINGS='{"ollama": {"num_ctx": 32768}}'
```

Raise `num_ctx` for Ollama models: the agents keep every image they read in their conversation, and a small context window silently drops the oldest messages.

## Demo

### Input

![Input](data/b9-1.png)

### Output

![Output](assets/result.png)
