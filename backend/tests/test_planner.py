import pytest

from backend.app.config import Settings
from backend.app.models import ActionKind, SafeAgentContext, SafeVisualElement
from backend.app.planner import DeterministicPlanner, LLMPlanner, PlannerError
from backend.app.privacy import PrivacySummary


def context(goal="Submit the form", role="button", label="Submit"):
    return SafeAgentContext(
        goal=goal,
        privacy=PrivacySummary(masked_count=0),
        elements=(SafeVisualElement(visual_id="visual_1", safe_text=label, role=role, label=label,
                                    confidence=0.99),),
    )


@pytest.mark.asyncio
async def test_deterministic_planner_returns_current_visual_id_offline():
    action = await DeterministicPlanner().plan(context())
    assert action.kind == ActionKind.CLICK
    assert action.visual_id == "visual_1"


@pytest.mark.asyncio
async def test_deterministic_planner_rejects_unsanitized_search_values():
    with pytest.raises(ValueError, match="sensitive value"):
        await DeterministicPlanner().plan(context("search private.person@example.test", "textbox", "Search"))


@pytest.mark.asyncio
async def test_llm_mode_without_server_config_is_explicitly_unavailable():
    planner = LLMPlanner(Settings(llm_base_url="", llm_model=""))
    with pytest.raises(PlannerError, match="unavailable"):
        await planner.plan(context())


def test_llm_action_must_reference_current_observation():
    with pytest.raises(PlannerError, match="unknown visual"):
        LLMPlanner.validate_action(
            {"kind": "CLICK", "visual_id": "visual_8"},  # type: ignore[arg-type]
            context(),
        )