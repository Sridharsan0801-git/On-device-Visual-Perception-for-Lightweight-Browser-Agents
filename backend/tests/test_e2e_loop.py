from pathlib import Path

import pytest

from backend.app.config import Settings
from backend.app.controller import AgentController
from backend.app.models import AgentStatus
from backend.app.verifier import authentication_required


ROOT = Path(__file__).resolve().parents[2]


async def collect_event(events, event):
    events.append(event)


@pytest.mark.asyncio
async def test_controller_submits_local_travel_form_and_verifies_completion():
    events = []
    controller = AgentController(lambda event: collect_event(events, event), Settings(ocr_backend="opencv", settle_ms=0))

    await controller.run((ROOT / "demo_pages" / "travel_form.html").as_uri(),
                         "Submit the travel registration form", visible=False)

    actions = [event for event in events if event.type == "action"]
    verifications = [event for event in events if event.type == "verification"]
    assert actions and actions[0].action.visual_id.startswith("visual_")
    assert verifications and verifications[0].details["verified"] is True
    assert verifications[0].details["message"] == "Expected completion landmark visible"
    assert events[-1].status == AgentStatus.COMPLETED
    contexts = [event.safe_context for event in events if event.safe_context]
    assert all("alex.morgan@example.test" not in context.model_dump_json() for context in contexts)


@pytest.mark.asyncio
async def test_controller_pauses_on_auth_mock_without_planning_or_typing():
    events = []
    controller = AgentController(lambda event: collect_event(events, event), Settings(ocr_backend="opencv", settle_ms=0))

    await controller.run((ROOT / "demo_pages" / "auth_mock.html").as_uri(),
                         "Continue with the requested task", visible=False)

    assert any(event.status == AgentStatus.PAUSED_AUTH for event in events)
    assert not any(event.type == "action" for event in events)

    @pytest.mark.asyncio
    async def test_controller_enters_and_submits_local_search_query():
        events = []
        controller = AgentController(lambda event: collect_event(events, event), Settings(ocr_backend="opencv", settle_ms=0))

        await controller.run((ROOT / "demo_pages" / "search_mock.html").as_uri(),
                             "Search for coastal rail routes", visible=False)

        actions = [event.action.kind for event in events if event.type == "action"]
        assert actions == ["TYPE", "CLICK"]
        assert events[-1].status == AgentStatus.COMPLETED


def test_credential_controls_trigger_authentication_barrier():
    assert authentication_required("Account verification", "http://localhost", ["credential"])
    assert not authentication_required("Search results", "http://localhost/search", ["button"])