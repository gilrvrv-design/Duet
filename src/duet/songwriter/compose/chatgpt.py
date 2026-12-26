"""ChatGPT as the arranger of MIDI files (docs/design/arranging.md, step 2), and the
composer of described songs.

The OpenAI Responses API with a strict JSON schema, so the answer always matches the
draft. Its key is the secret ``CHATGPT_Midi_Converter``; its model ``DUET_CHATGPT_MODEL``.
"""

from __future__ import annotations

import os
from typing import Any, Literal

from duet.songwriter.compose.composer import ComposerError, ComposerRefused, ComposerUnavailable
from duet.songwriter.compose.draft import DRAFT_SCHEMA

KEY = "CHATGPT_Midi_Converter"
DEFAULT_MODEL = "gpt-5.5"
MAX_TOKENS = 32_000  # a duet's JSON fits easily; more means the composer rambled
Effort = Literal["low", "medium", "high"]  # how hard it thinks before it answers


class ChatGPTComposer:
    """Implements the ``Composer`` protocol with the OpenAI SDK."""

    def __init__(
        self, client: Any | None = None, model: str | None = None, effort: Effort | None = None
    ):
        if client is None:
            import openai  # optional dependency: pip install "duet[llm]"

            if not os.environ.get(KEY):
                raise ComposerUnavailable(f"ChatGPT is not set up here (the secret {KEY})")
            client = openai.OpenAI(api_key=os.environ[KEY])
        self.client = client
        self.model = model or os.environ.get("DUET_CHATGPT_MODEL", DEFAULT_MODEL)
        self.effort = effort  # None: the model's own

    def write(self, system: str, messages: list[dict]) -> str:
        import openai

        try:
            response = self.client.responses.create(
                model=self.model,
                instructions=system,
                input=messages,
                max_output_tokens=MAX_TOKENS,
                **({"reasoning": {"effort": self.effort}} if self.effort else {}),
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "duet_draft",
                        "schema": DRAFT_SCHEMA,
                        "strict": True,
                    }
                },
            )
        except openai.APIStatusError as exc:  # the SDK already retried 429 and 5xx
            raise ComposerUnavailable(f"OpenAI API error {exc.status_code}: {exc.message}") from exc
        except openai.APIConnectionError as exc:
            raise ComposerUnavailable("cannot reach the OpenAI API") from exc
        if response.status == "incomplete":
            raise ComposerError(
                f"ChatGPT's answer was cut off ({response.incomplete_details.reason})"
            )
        parts = [
            part for item in response.output if item.type == "message" for part in item.content
        ]
        if refusal := next((p.refusal for p in parts if p.type == "refusal"), None):
            raise ComposerRefused(refusal)
        text = "".join(p.text for p in parts if p.type == "output_text")
        if not text:
            raise ComposerError("ChatGPT returned no text")
        return text
