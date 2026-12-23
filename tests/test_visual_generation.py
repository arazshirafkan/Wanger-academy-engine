import pytest

from wanger_academy_engine.infrastructure import FileStore
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.services import ProjectService
from wanger_academy_engine.visual_generation import (
    VISUAL_STYLES,
    ComfyUIProvider,
    VisualGenerationError,
    build_visual_prompt,
    persist_generated_asset,
    register_generated_svg,
    render_infographic,
    render_technical_diagram,
)
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository
from wanger_academy_engine.visual_services import VisualPlanningService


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


def test_generated_image_is_persisted_and_registered_pending_rights(tmp_path):
    project = ProjectService(ProjectRepository(tmp_path / "assets.db")).create_project(
        "Generated assets"
    )
    files = FileStore(tmp_path / "managed")
    service = VisualPlanningService(VisualRepository(tmp_path / "assets.db"))
    asset = persist_generated_asset(
        files=files,
        visual_service=service,
        project_id=project.project_id,
        title="Bridge concept",
        content=b"\x89PNG\r\n\x1a\n" + b"test-image",
        asset_type=VisualAssetType.IMAGE,
        creator="Local model checkpoint",
        notes="Model license pending review",
    )
    assert asset.rights_status is RightsStatus.PENDING
    assert asset.sha256 is not None
    assert asset.local_path is not None
    assert files.read(asset.local_path).startswith(b"\x89PNG\r\n\x1a\n")


def test_generated_svg_is_registered_as_diagram(tmp_path):
    database = tmp_path / "svg-assets.db"
    project = ProjectService(ProjectRepository(database)).create_project("SVG assets")
    files = FileStore(tmp_path / "svg-managed")
    service = VisualPlanningService(VisualRepository(database))
    svg = render_infographic(title="Test", facts=[("Span", "120 m")])
    asset = register_generated_svg(
        files=files,
        visual_service=service,
        project_id=project.project_id,
        title="Span infographic",
        svg=svg,
    )
    assert asset.asset_type is VisualAssetType.DIAGRAM
    assert asset.rights_status is RightsStatus.PENDING
    assert files.read(asset.local_path).startswith(b"<svg")


def test_generated_asset_rejects_mismatched_format(tmp_path):
    database = tmp_path / "bad-assets.db"
    project = ProjectService(ProjectRepository(database)).create_project("Bad assets")
    files = FileStore(tmp_path / "bad-managed")
    service = VisualPlanningService(VisualRepository(database))
    with pytest.raises(ValueError, match="PNG or JPEG"):
        persist_generated_asset(
            files=files,
            visual_service=service,
            project_id=project.project_id,
            title="Bad image",
            content=b"not an image",
            asset_type=VisualAssetType.IMAGE,
            creator="Test provider",
        )


def test_comfyui_redirects_are_refused():
    from wanger_academy_engine.visual_generation import _NoRedirectHandler

    handler = _NoRedirectHandler()
    assert (
        handler.redirect_request(
            None, None, 302, "Found", {}, "https://example.test"
        )
        is None
    )
