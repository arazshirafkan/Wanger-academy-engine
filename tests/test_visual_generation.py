import pytest

from wanger_academy_engine.visual_generation import (
    VISUAL_STYLES,
    ComfyUIProvider,
    VisualGenerationError,
    build_visual_prompt,
    render_infographic,
    render_technical_diagram,
)


def test_build_architecture_and_documentary_prompts_with_style():
    architecture = build_visual_prompt(
        category="architecture",
        subject="reinforced concrete pedestrian bridge",
        context="temperate urban river, realistic structural proportions",
        style_id="architectural",
    )
    documentary = build_visual_prompt(
        category="documentary",
        subject="bridge inspection",
        context="engineer examining concrete surface",
        language="fa",
    )
    assert "architectural visualization" in architecture.prompt
    assert "photorealistic documentary" in documentary.prompt
    assert documentary.style_id == "documentary"
    assert "watermark" in documentary.negative_prompt


def test_prompt_rejects_unknown_style_and_unsupported_ratio():
    with pytest.raises(ValueError, match="unknown visual style"):
        build_visual_prompt(
            category="architecture",
            subject="Bridge",
            context="River",
            style_id="unknown",
        )
    with pytest.raises(ValueError, match="aspect ratio"):
        build_visual_prompt(
            category="documentary",
            subject="Bridge",
            context="River",
            aspect_ratio="2:1",
        )


def test_technical_diagram_is_valid_escaped_svg():
    svg = render_technical_diagram(
        title="Bridge load path",
        nodes=["Deck & slab", "Girders", "Piers"],
        connections=[(0, 1), (1, 2)],
    )
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert "Deck &amp; slab" in svg
    assert svg.count("<rect") == 4
    assert "marker-end" in svg


def test_diagram_rejects_invalid_edges_and_excess_nodes():
    with pytest.raises(ValueError, match="connection indexes"):
        render_technical_diagram(title="Bad", nodes=["A", "B"], connections=[(0, 2)])
    with pytest.raises(ValueError, match="between 1 and 12"):
        render_technical_diagram(title="Empty", nodes=[], connections=[])


def test_infographic_escapes_user_supplied_facts():
    svg = render_infographic(
        title="Concrete facts",
        facts=[("Strength", "30 MPa & above"), ("Use", "<bridges>")],
    )
    assert "30 MPa &amp; above" in svg
    assert "&lt;bridges&gt;" in svg
    assert svg.count("<rect") == 3


def test_styles_have_consistent_palette_contract():
    assert {"documentary", "architectural", "technical", "minimal"} == set(
        VISUAL_STYLES
    )
    assert all(len(style.palette) == 3 for style in VISUAL_STYLES.values())


def test_comfyui_refuses_non_loopback_and_requires_workflow(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        ComfyUIProvider(
            base_url="http://example.com:8188",
            workflow_path=tmp_path / "workflow.json",
            prompt_node_id="1",
        )
    with pytest.raises(VisualGenerationError, match="existing API workflow"):
        ComfyUIProvider(
            base_url="http://127.0.0.1:8188",
            workflow_path=tmp_path / "missing.json",
            prompt_node_id="1",
        )
