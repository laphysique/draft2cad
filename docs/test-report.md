# draft2cad test run: findings, cost and model options

Nov 28, 2026

## Summary

The draft2cad pipeline produced a correct, valid CadQuery model of the sample drawing `data/b9-1.png`, but with Claude role-playing every agent, not with a real model behind each role. So the test proves the tools, the workflow and the prompts work end to end. It does not yet show how a given model performs.

- **Pipeline:** works. A single valid solid, 40 × 60 × 120 mm, matched both views. The verifier gave WARN for one unclear arc in the drawing, and no revision round was needed.
- **Cost with Claude API (estimate):** about $1–7 per drawing, depending on model mix and the number of revision rounds.
- **Models for restricted drawings:** a local model (Qwen3.5-122B-A10B if hardware allows, 27B as the minimum) or Claude via the company's AWS Bedrock account; pick the models on public drawings first.

## How the test was run

Claude acted as each agent the prompts and templates call for, while every tool ran as the project's own code.

![Test setup: 4 roles played by Claude, 4 tools run as real project code](test-setup.png)

Each role followed its prompt and SKILL.md: the supervisor cropped the views, the builder wrote and ran `generated/model.py`, and the verifier wrote `review/compare_report.json` and `review/fix_plan.json`. What this cannot show: whether a real model would read the drawing as well, stay on task, or hit the step limits.

## Results on b9-1.png

The model matches the drawing in every feature; the only open point is an "R10" arc that no single fillet radius reproduces.

| Feature | From the drawing | In the model |
| --- | --- | --- |
| Plate | 60 wide, 20 thick, R30 rounded bottom | Built as drawn |
| Top steps | Height 120, stepping to 110 and 100 (40 / 10 / 10 wide) | Built as drawn |
| Left U-slot | R5 end, centre 35 below the top, 10 deep | Built as drawn |
| Boss | φ60, 20 long in front of the plate | Built as drawn |
| Hole | φ40 through the full 40 depth | Built as drawn |
| Fillet | R5 where the boss meets the plate | Built as a separate revolved solid (see below) |
| Run-out arc | Labelled R10, from 10 mm out at the centre line to 10 mm up | True R5 run-out: 5 mm out to about 18 mm up |

- **Model check:** one valid solid, bounding box 40 × 60 × 120 mm. Volume without the fillet was 134,772 mm³, matching a hand calculation; 135,215 mm³ with it.
- **Build problems a real builder must handle:** CadQuery's `.fillet()` failed (`BRep_API: command not done`) because the edge ends tangent to the plate sides. The fix was to revolve the R5 profile, trim it to the plate outline and union it. The slot cut then failed in OpenCascade's `clean()` step (`Courbes non jointives`); `cut(..., clean=False)` fixed it.
- **Verifier verdict: WARN, no fix required.** The comparison tool scored the front view 0.48 and the right view 0.51 (FAIL by its thresholds). The score is misleading: the reference crops include centre and extension lines, so the images don't line up. Checked by eye, every feature matches.
- **Outputs:** `generated/model.py`, `artifacts/model.step`, `artifacts/model.stl`, projections and `review/compare_report.json`, in `drawing_to_cad_workspace/`.

## Issues found and fixes made

Five problems blocked or would have blocked a real run; all are fixed and pushed to `laphysique/draft2cad` (commits `82770ee`, `019d05a`), except the cairo path, which is a machine setting.

| Issue | Effect | Fix |
| --- | --- | --- |
| libcairo not on the macOS library path | `tools.py` failed to import, so nothing ran | `export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` in `~/.zshrc` |
| Builder instructions had no `clean=False` hint | A model could loop on OpenCascade's `clean()` error | Rule added to the builder prompt and its SKILL.md |
| Only `langchain-openai` installed | The default Gemini builder and verifier, and any `anthropic:` or `ollama:` model, failed to load | Added `langchain-google-genai`, `langchain-anthropic`, `langchain-ollama` |
| No way to pass per-model settings | Ollama's context length could not be raised | New `MODEL_SETTINGS` JSON variable, keyed by provider or model name |
| Wrong help text and README file name | `--builder-model` and `--verifier-model` help named the wrong default; README said `.env.example` | Help text shows the real defaults; README says `.env.sample` |

The project was also renamed from agent3dify to draft2cad, with a credit section for the original author, neka-nat.

## Bottlenecks a real agent will hit

Reading the drawing is the hardest step, and it is where small models fail first; a local Qwen3.5-9B already failed in an earlier trial.

1. **Reading the drawing.** Inferring the 3D layout from two views, which side the thin plate sits on, and what the "R10" arc means took the most reasoning in this test.
2. **CadQuery and OpenCascade failures.** Both failures above need known workarounds. A model without them retries the same code until it runs out of steps (40 for the builder).
3. **Context growth.** `agent_loop.py` keeps every image in the conversation and resends it on every step; a verifier round carries about 6 images (8–10k tokens). On Ollama, a too-small context window silently drops the oldest messages, often the reference drawing.
4. **Box format for view splitting.** The prompt asks for Gemini's `[ymin, xmin, ymax, xmax]` on a 0–1000 scale. Qwen vision models are trained on `[x1, y1, x2, y2]`, so crops may come out with x and y swapped; check the first ones.
5. **The comparison score.** It reads FAIL even for a correct model, so the verifier must judge by eye; a weak vision model may trust the number instead.

## Cost estimate with the Claude API

One drawing costs roughly $0.5–7, depending on the model mix; this is an estimate from the workflow's shape, not a measured run.

Assumptions: one build-and-verify round is about 0.3M input and 30–40k output tokens, because the loop resends the growing history and every image on each step; a job takes 1–3 rounds; no prompt caching.

| Setup | Price (input / output per 1M tokens) | Per drawing, 1–3 rounds |
| --- | --- | --- |
| Opus 5.5 for every agent | $4 / $20 | about $2–7 |
| Sonnet 5.5 for every agent | $2 / $10 | about $1–3.5 |
| Sonnet 5.5 builder; Haiku 5.5 supervisor and verifier | Haiku: $0.10 / $0.50 | about $0.5–2 |

Prompt caching could cut the input cost a lot, since every step resends the same history; the loop doesn't use it yet. Prices are Anthropic's list prices as of November 2026; Bedrock and Vertex price separately.

On data use: Anthropic doesn't train on inputs from its commercial products (Team, Enterprise, the API) by default ([source](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training)). The API is billed separately from Team and Enterprise seats ([source](https://support.claude.com/en/articles/9876003-i-have-a-paid-claude-subscription-pro-max-team-or-enterprise-plans-why-do-i-have-to-pay-separately-to-use-the-claude-api-and-console)).

## Model options

For restricted drawings without negotiating zero data retention, the two safe routes are a local model or Claude through the company's AWS Bedrock account.

**Where the data goes**

| Route | Where drawings go | Notes |
| --- | --- | --- |
| Local model (Ollama, or vLLM on a company GPU server) | Nowhere outside company hardware | Quality is the open question |
| AWS Bedrock (Claude, some open models) | Under the company's AWS contract; AWS says prompts aren't stored, used for training or shared with the model provider | Needs `langchain-aws` added (prefix `bedrock_converse:`) |
| Google Vertex AI (Gemini, Claude) | Under the company's Google Cloud contract; no training | Check caching and abuse-logging settings; needs `langchain-google-vertexai` |
| Direct API under a company account | The provider; no training by default, retained for a period unless zero retention is agreed | Security team sign-off |

**Local models worth testing** (memory at 4-bit is my rough estimate, about 0.55–0.6 GB per billion parameters, plus context)

| Model | Type | Memory at 4-bit | Role |
| --- | --- | --- | --- |
| Qwen3.5-397B-A17B | MoE, 17B active | about 230 GB | Flagship; a 512 GB Mac Studio or multi-GPU server |
| Qwen3.5-122B-A10B | MoE, 10B active | about 70 GB | Best realistic builder on a 96–128 GB machine |
| Gemma 4 31B | Dense | about 18 GB | A second family to compare |
| Qwen3.5-27B | Dense | about 17 GB | Minimum to try; supervisor or verifier |
| Qwen3.5-9B | Dense | about 6 GB | Failed in an earlier trial; not usable as builder |

All accept images; Qwen3.5 weights are Apache-2.0. Sources: [Qwen3.5-397B-A17B model card](https://build.nvidia.com/qwen/qwen3.5-397b-a17b/modelcard), [DeepLearning.AI on the Qwen3.5 family](https://www.deeplearning.ai/the-batch/alibabas-latest-flagship-models-are-open-weights-moe-performers-in-sizes-from-less-than-1b-parameters), [Gemma](<https://en.wikipedia.org/wiki/Gemma_(language_model)>).

Whatever the route, set all four models explicitly: an unset role falls back to OpenAI or Gemini defaults and would send the drawing there. Also keep LangSmith tracing off.

## Next steps

- [ ] Ask the security team which route (local, Bedrock, Vertex, direct API) is allowed for patent-restricted drawings
- [ ] Build a test set of 5–10 public or synthetic drawings like b9-1, with known correct dimensions
- [ ] Run draft2cad with real models on that set: Qwen3.5-27B and 122B-A10B locally, and one cloud baseline (Sonnet 5.5 or Gemini) where allowed
- [ ] Record per drawing: passed or not, revision rounds, tokens and time
- [ ] Run only the best one or two setups on the internal drawings, with title blocks and part numbers cropped out first
- [ ] Optional code work: `langchain-aws` for Bedrock, prompt caching for Claude, and a run that refuses to start while any of the four models is unset
