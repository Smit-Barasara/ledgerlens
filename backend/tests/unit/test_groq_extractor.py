import base64
import json
import sys
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import Settings
from app.pipeline.budget import calculate_cost_usd
from app.pipeline.extractor import ExtractionError, GroqExtractor, build_extractor
from app.pipeline.schema import PageInput


class FakeClient:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self.create_completion),
        )

    def create_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def fake_groq_module(client: FakeClient) -> SimpleNamespace:
    return SimpleNamespace(
        Groq=lambda **_: client,
        APITimeoutError=type("APITimeoutError", (Exception,), {}),
        APIConnectionError=type("APIConnectionError", (Exception,), {}),
        RateLimitError=type("RateLimitError", (Exception,), {}),
        APIStatusError=type("APIStatusError", (Exception,), {}),
    )


def response_with(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, refusal=None),
                finish_reason="stop",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=45),
    )


def test_groq_extractor_parses_json_and_sends_only_three_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed_json = json.dumps({"supplier_name": "Acme", "line_items": []})
    client = FakeClient(response=response_with(parsed_json))
    monkeypatch.setitem(sys.modules, "groq", fake_groq_module(client))
    extractor = GroqExtractor(api_key="test-key")
    pages = [
        PageInput(page_number=index, png_bytes=f"page-{index}".encode(), text=f"text-{index}")
        for index in range(1, 5)
    ]

    result = extractor.extract(pages, None, "qwen/qwen3.8-27b")

    request = client.calls[0]
    user_content = request["messages"][1]["content"]
    images = [item for item in user_content if item["type"] == "image_url"]
    texts = [item["text"] for item in user_content if item["type"] == "text"]
    assert len(images) == 3
    assert base64.b64decode(images[0]["image_url"]["url"].split(",", 1)[1]) == b"page-1"
    assert any("Page 4 extracted text" in text for text in texts)
    assert request["response_format"] == {"type": "json_object"}
    assert result.parsed is not None
    assert result.parsed.supplier_name == "Acme"
    assert result.input_tokens == 120
    assert result.output_tokens == 45
    assert result.provider == "groq"


def test_groq_extractor_rejects_unreadable_pages_beyond_vision_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient(response=response_with("{}"))
    monkeypatch.setitem(sys.modules, "groq", fake_groq_module(client))
    extractor = GroqExtractor(api_key="test-key")
    pages = [
        PageInput(page_number=index, png_bytes=b"image", text="" if index == 4 else "text")
        for index in range(1, 5)
    ]

    with pytest.raises(ExtractionError, match="later pages need extractable text") as exc_info:
        extractor.extract(pages, None, "qwen/qwen3.8-27b")

    assert exc_info.value.code == "UNSUPPORTED_PAGE_COUNT"
    assert client.calls == []


def test_groq_extractor_reports_invalid_json_and_maps_rate_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid_client = FakeClient(response=response_with("not-json"))
    monkeypatch.setitem(sys.modules, "groq", fake_groq_module(invalid_client))
    extractor = GroqExtractor(api_key="test-key")
    page = PageInput(page_number=1, png_bytes=b"image", text="invoice")

    invalid_result = extractor.extract([page], None, "qwen/qwen3.8-27b")
    assert invalid_result.parsed is None
    assert invalid_result.error_code == "INVALID_OUTPUT"
    assert invalid_result.input_tokens == 120

    rate_limit_type = type("RateLimitError", (Exception,), {})
    rate_limit = rate_limit_type("limited")
    rate_limited_client = FakeClient(error=rate_limit)
    rate_limited_module = fake_groq_module(rate_limited_client)
    rate_limited_module.RateLimitError = rate_limit_type
    monkeypatch.setitem(sys.modules, "groq", rate_limited_module)
    extractor = GroqExtractor(api_key="test-key")
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract([page], None, "qwen/qwen3.8-27b")
    assert exc_info.value.code == "RATE_LIMIT_429"
    assert exc_info.value.retryable


def test_groq_model_cost_is_priced_and_unknown_models_are_rejected() -> None:
    assert calculate_cost_usd("qwen/qwen3.8-27b", 1000, 1000) == Decimal("0.004800")
    with pytest.raises(ValueError, match="No pricing configured"):
        calculate_cost_usd("unpriced-model", 1000, 1000)


def test_groq_extractor_requires_a_nonempty_api_key() -> None:
    with pytest.raises(ValueError, match="GROQ_API_KEY is required"):
        GroqExtractor(api_key="")


def test_extractor_factory_selects_groq_without_making_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient()
    monkeypatch.setitem(sys.modules, "groq", fake_groq_module(client))

    extractor = build_extractor(Settings(extractor="groq", groq_api_key="test-key"))

    assert isinstance(extractor, GroqExtractor)
    assert client.calls == []
