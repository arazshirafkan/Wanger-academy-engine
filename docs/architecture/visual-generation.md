# Phase 17: Visual Generation

## Scope and implementation

Phase 17 adds a provider-neutral visual-generation foundation while preserving
the existing storyboard, project-scoped asset registry, and rights-review gate.

- Architecture and documentary image prompts are built from an explicit
  category, subject, context, language, aspect ratio, and named visual style.
- Four named styles are included: documentary realism, architectural
  visualization, technical editorial, and minimal editorial.
- Raster generation is supported through a local ComfyUI API adapter. The
  operator supplies a ComfyUI API-format workflow and selects its positive
  prompt node. The adapter only accepts loopback HTTP URLs, applies the prompt,
  waits for a saved image, validates PNG/JPEG signatures, and caps returned
  image size at 30 MB.
- Technical flow diagrams and fact-card infographics can be rendered as
  deterministic SVG using the Python standard library. The authenticated Media
  workspace exposes forms and API endpoints for both graphic types. SVG text is escaped.
- The existing visual asset registry remains the source of truth for creator,
  rights holder, source URI, license, attribution, SHA-256, and human-reviewed
  rights status. New generated assets must be registered there and start with
  pending rights until a person checks the model/workflow license and usage.
- The authenticated Media workspace exposes separate forms for raster images
  and SVG graphics. Forms collect creator/model, source URI, rights holder,
  license name and URL, attribution, and review notes. The project workspace
  displays this provenance and offers authenticated previews for managed PNG,
  JPEG, and SVG files. Preview reads remain confined to the configured managed
  FileStore and support encrypted storage.

## Local ComfyUI setup

1. Install ComfyUI locally and download a model whose license permits the
   intended use.
2. Export a workflow using ComfyUI's API format.
3. Identify the positive text-encoder node ID. Its inputs must include text.
4. Configure the environment:

~~~bash
WANGER_COMFYUI_URL=http://127.0.0.1:8188
WANGER_COMFYUI_WORKFLOW=/absolute/path/to/workflow_api.json
WANGER_COMFYUI_PROMPT_NODE=6
WANGER_COMFYUI_NEGATIVE_PROMPT_NODE=7
~~~

The optional negative prompt node ID points to the negative text-encoder node
in the API workflow. Both selected nodes must expose inputs.text. The positive
prompt node receives the complete generated prompt. Workflows with a different
graph shape need a small adapter mapping.

The authenticated web API exposes POST /api/projects/{project_id}/visuals/generate-image
and POST /api/projects/{project_id}/visuals/generate-graphic. The Media workspace
contains the corresponding generation forms. The Python API also includes
ComfyUIProvider.generate(VisualPrompt) and generate_and_register_image(...).
Generated raster bytes are written through
the existing root-confined FileStore, hashed with SHA-256, and registered as a
project-scoped image asset with creator/model, license, attribution, and pending
rights state. Use register_generated_svg(...) for locally generated diagrams
and infographics.

## Python API examples

~~~python
from pathlib import Path
from wanger_academy_engine.visual_generation import (
    ComfyUIProvider,
    build_visual_prompt,
    render_infographic,
    render_technical_diagram,
)

prompt = build_visual_prompt(
    category="architecture",
    subject="reinforced-concrete pedestrian bridge",
    context="urban river crossing, realistic structural proportions",
    style_id="architectural",
)
image_bytes = ComfyUIProvider().generate(prompt)
Path("bridge-concept.png").write_bytes(image_bytes)

diagram = render_technical_diagram(
    title="Bridge load path",
    nodes=["Deck", "Girders", "Piers", "Foundations"],
    connections=[(0, 1), (1, 2), (2, 3)],
)
Path("load-path.svg").write_text(diagram, encoding="utf-8")

infographic = render_infographic(
    title="Bridge facts",
    facts=[("Span", "120 m"), ("Material", "Reinforced concrete")],
)
Path("bridge-facts.svg").write_text(infographic, encoding="utf-8")
~~~

## Rights, factual review, and limitations

- Image generation is local and does not require a paid API or hosted provider.
- The engine does not download model weights or ComfyUI workflows. Model and
  custom-node installation, workflow configuration, and model license review
  remain operator responsibilities.
- AI-generated architecture can contain structurally impossible details.
  Technical diagrams and numerical infographics must be checked against
  evidence and reviewed by an editor or subject-matter expert.
- The adapter intentionally rejects non-loopback URLs to avoid turning the
  application into a general-purpose network fetcher.
- Generated image and SVG helper functions persist bytes and register provenance
  in the existing visual asset registry. Rights remain pending until human review.
- There is no built-in stock-photo crawler, rights inference, automatic
  attribution, or legal determination. Existing asset rights default to
  pending; do not clear them without a documented human review.
