"""GPT models (GPT-6.1 Terra / GPT-6 Luna) and the administrator's switch.

The GPT models are called through the OpenAI Responses API on bedrock-runtime,
which only real AWS can confirm (the unit and API tests mock the model). The
local user is an administrator: the switch is turned on for these tests and put
back to the value it had at the end.

Skipped where the app cannot offer the GPT models (the settings screen has no
「GPT モデル」 section): start the app with ``ENABLE_ADDITIONAL_PERSONA_MODELS=true``
and the global inference scope.
"""

from typing import Generator

import pytest
from playwright.sync_api import BrowserContext, Locator, Page, expect

from tests.e2e.conftest import (
    LLM_TIMEOUT_MS,
    CreatedRecords,
    discussion_id_from_url,
    start_discussion,
)

TERRA = "global.openai.gpt-6.1-terra"
LUNA = "global.openai.gpt-6-luna"
SETTINGS_TIMEOUT_MS = 30 * 1000


def _open_section(page: Page) -> Locator:
    page.goto("/settings/")
    section = page.get_by_test_id("persona-models-settings")
    if section.count() == 0:
        pytest.skip(
            "the app does not offer the GPT models"
            " (ENABLE_ADDITIONAL_PERSONA_MODELS is not true)"
        )
    form = page.get_by_test_id("persona-models-form")
    expect(form).to_be_visible(timeout=SETTINGS_TIMEOUT_MS)
    return form


def _is_on(form: Locator) -> bool:
    switch = form.get_by_test_id("persona-models-allow-gpt")
    return switch.get_attribute("aria-checked") == "true"


def _set_switch(page: Page, on: bool) -> None:
    """Save the switch as ``on`` (nothing is saved when it already is)."""
    form = _open_section(page)
    if _is_on(form) == on:
        return
    version = int(form.locator("input[name='version']").input_value())
    form.get_by_test_id("persona-models-allow-gpt").click()
    form.get_by_test_id("persona-models-save").click()
    expect(page.locator("#flash-messages")).to_contain_text(
        "保存しました", timeout=SETTINGS_TIMEOUT_MS
    )
    saved = page.get_by_test_id("persona-models-form")
    assert _is_on(saved) == on
    assert int(saved.locator("input[name='version']").input_value()) == version + 1


@pytest.fixture
def gpt_on(session_context: BrowserContext) -> Generator[Page, None, None]:
    """The switch turned on; the value it had is put back afterwards."""
    page = session_context.new_page()
    before = _is_on(_open_section(page))
    _set_switch(page, True)
    try:
        yield page
    finally:
        _set_switch(page, before)
        page.close()


def _option_values(page: Page) -> list[str]:
    return page.locator('select[name="facilitator_model"] option').evaluate_all(
        "options => options.map(o => o.value)"
    )


def test_the_switch_decides_whether_gpt_is_offered(gpt_on: Page) -> None:
    """ON shows both GPT models in the setup screen; OFF hides them again."""
    page = gpt_on
    page.goto("/discussion/setup")
    values = _option_values(page)
    assert TERRA in values and LUNA in values

    _set_switch(page, False)
    page.goto("/discussion/setup")
    values = _option_values(page)
    assert TERRA not in values and LUNA not in values


def test_agent_discussion_with_gpt_personas_and_facilitator(
    gpt_on: Page,
    session_context: BrowserContext,
    generated_personas: list[dict[str, str]],
    created: CreatedRecords,
    run_tag: str,
) -> None:
    """しっかり議論 (1 round, streaming) with GPT-6.1 Terra / GPT-6 Luna personas
    and a GPT-6 Luna facilitator: every turn is answered by the real models."""
    personas = generated_personas[:2]
    page = session_context.new_page()

    def pick_models(setup: Page) -> None:
        setup.locator(
            f'select[name="persona_models[{personas[0]["id"]}]"]'
        ).select_option(TERRA)
        setup.locator(
            f'select[name="persona_models[{personas[1]["id"]}]"]'
        ).select_option(LUNA)
        setup.locator('select[name="facilitator_model"]').select_option(LUNA)

    def check_live_stream(live: Page) -> None:
        log = live.locator("#streaming-messages")
        for persona in personas:
            turn = log.locator(".message-item").filter(has_text=persona["name"])
            expect(turn.locator(".streaming-content").first).not_to_be_empty(
                timeout=LLM_TIMEOUT_MS
            )
        expect(log.locator(".facilitator-bubble").first).to_be_attached(
            timeout=LLM_TIMEOUT_MS
        )
        expect(log).not_to_contain_text("[応答を取得できませんでした]")

    discussion_id = start_discussion(
        page,
        mode="agent",
        persona_ids=[p["id"] for p in personas],
        topic=f"{run_tag} GPT モデルで話す: 平日の昼食に求めること",
        streaming=True,
        rounds=1,
        before_start=pick_models,
        on_stream=check_live_stream,
    )
    created.discussion_ids.append(discussion_id)

    page.goto(f"/discussion/{discussion_id}")
    body = page.locator("body")
    expect(body).to_contain_text("GPT-6.1 Terra")
    expect(body).to_contain_text("GPT-6 Luna")
    page.close()


def _start_interview(page: Page, persona_id: str, model_id: str) -> None:
    page.goto("/discussion/setup")
    page.locator('label:has(input[name="mode"][value="interview"])').click()
    page.locator(f"#persona-card-{persona_id}").click()
    page.locator(f'select[name="persona_models[{persona_id}]"]').select_option(model_id)
    page.locator('button:has-text("インタビューを開始")').click()
    page.wait_for_url("**/interview/chat/**")


def _send(page: Page, text: str) -> None:
    page.locator("#message-input").fill(text)
    page.locator("#send-button").click()


def test_interview_with_gpt_then_stops_when_turned_off(
    gpt_on: Page,
    session_context: BrowserContext,
    generated_personas: list[dict[str, str]],
    created: CreatedRecords,
    run_tag: str,
) -> None:
    """GPT-6.1 Terra answers in an interview; after the administrator turns GPT off,
    the next send in the same interview is refused with the switch's message."""
    persona = generated_personas[0]
    page = session_context.new_page()
    _start_interview(page, persona["id"], TERRA)

    persona_messages = page.locator("#chat-messages .persona-message")
    before = persona_messages.count()
    _send(page, "普段の昼食で一番大事にしていることは何ですか？")
    reply = persona_messages.nth(before)
    expect(reply).to_be_visible(timeout=LLM_TIMEOUT_MS)
    expect(page.locator("#send-button")).to_be_enabled(timeout=LLM_TIMEOUT_MS)
    expect(reply).not_to_be_empty()

    # Turned off while the interview is open: the next send must not reach GPT
    _set_switch(gpt_on, False)
    after_off = persona_messages.count()
    _send(page, "もう一つ質問です。")
    expect(page.locator("#error-container")).to_contain_text(
        "使えないように設定されています", timeout=SETTINGS_TIMEOUT_MS
    )
    expect(persona_messages).to_have_count(after_off)

    # The conversation so far can still be saved (and is cleaned up by the run)
    page.locator("#save-session-btn").click()
    page.locator("#session-name-input").fill(f"{run_tag} GPT インタビュー")
    page.locator("#confirm-save-btn").click()
    page.wait_for_url("**/discussion/*", timeout=30_000)
    created.discussion_ids.append(discussion_id_from_url(page.url))
    page.close()
