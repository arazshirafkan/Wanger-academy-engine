from wanger_academy_engine.ai_assistant import AIAssistant, AIAssistantError
from wanger_academy_engine.infrastructure import APIKeyStore, UsageLedger


def make_assistant(tmp_path):
    return AIAssistant(
        tmp_path / "ai.sqlite",
        APIKeyStore(service_name="wanger-ai-tests"),
        UsageLedger(tmp_path / "usage.sqlite"),
    )


def test_offline_review_is_deterministic_and_advisory(tmp_path):
    assistant = make_assistant(tmp_path)
    result = assistant.analyze(
        "workspace-a",
        "project-a",
        mode="quality",
        text="Concrete reached 35 MPa at 28 days.",
    )
    assert result["provider_id"] == "local_rules"
    assert result["advisory"] is True
    assert "numeric technical expressions: 1" in result["analysis"]
    assert result["usage"]["cost_usd"] == 0


def test_project_memory_requires_explicit_save_and_is_scoped(tmp_path):
    assistant = make_assistant(tmp_path)
    saved = assistant.remember(
        "workspace-a",
        "project-a",
        content="Use SI units",
        category="preference",
        created_by="user-a",
    )
    assert len(assistant.memories("workspace-a", "project-a")) == 1
    assert assistant.memories("workspace-a", "project-b") == []
    assert assistant.memories("workspace-b", "project-a") == []
    assert assistant.forget("workspace-a", "project-a", saved["memory_id"])
    assert assistant.memories("workspace-a", "project-a") == []


def test_memory_is_included_only_when_requested(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.remember(
        "workspace-a",
        "project-a",
        content="Audience is general public",
        category="fact",
        created_by="user-a",
    )
    without = assistant.analyze(
        "workspace-a",
        "project-a",
        mode="document",
        text="Bridge report",
    )
    with_memory = assistant.analyze(
        "workspace-a",
        "project-a",
        mode="document",
        text="Bridge report",
        include_memory=True,
    )
    assert "1 explicitly saved project memory" not in without["analysis"]
    assert "1 explicitly saved project memory" in with_memory["analysis"]


def test_provider_configuration_rejects_unsafe_endpoint(tmp_path):
    assistant = make_assistant(tmp_path)
    try:
        assistant.configure(
            "workspace-a",
            "project-a",
            provider_id="openai_compatible",
            model_id="vision-model",
            base_url="http://example.com/v1",
        )
    except AIAssistantError as exc:
        assert "HTTPS" in str(exc)
    else:
        raise AssertionError("non-loopback HTTP endpoint was accepted")


def test_offline_provider_cannot_claim_image_understanding(tmp_path):
    assistant = make_assistant(tmp_path)
    try:
        assistant.analyze(
            "workspace-a",
            "project-a",
            mode="image",
            text="",
            image_base64="aGVsbG8=",
            image_mime_type="image/png",
        )
    except AIAssistantError as exc:
        assert "cannot interpret image pixels" in str(exc)
    else:
        raise AssertionError("offline provider pretended to inspect image pixels")
