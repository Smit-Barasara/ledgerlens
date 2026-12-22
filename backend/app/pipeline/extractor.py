"""Extractor interface with deterministic FakeExtractor and ClaudeExtractor."""

import base64
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol, cast

from app.core.config import Settings
from app.pipeline.schema import ExtractionResult, Invoice, LineItem, PageInput

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


class ExtractionError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class Extractor(Protocol):
    def extract(
        self,
        pages: list[PageInput],
        failures: list[str] | None,
        model: str,
    ) -> ExtractionResult: ...


def load_prompt(failures: list[str] | None) -> tuple[str, str]:
    if failures:
        template = (PROMPTS_DIR / "repair_v1.txt").read_text(encoding="utf-8")
        return template.format(failures="; ".join(failures)), "repair_v1"
    return (PROMPTS_DIR / "extract_v1.txt").read_text(encoding="utf-8"), "extract_v1"


class FakeExtractor:
    """Deterministic local extractor requiring no API key."""

    def __init__(
        self,
        *,
        organisation_gstin: str = "27AAPFU0939F1ZV",
        canned: Invoice | None = None,
        fail_with: ExtractionError | None = None,
    ) -> None:
        self._org_gstin = organisation_gstin
        self._canned = canned
        self._fail_with = fail_with
        self.calls: list[tuple[str, list[str] | None]] = []

    def extract(
        self,
        pages: list[PageInput],
        failures: list[str] | None,
        model: str,
    ) -> ExtractionResult:
        t0 = time.monotonic()
        self.calls.append((model, failures))
        _, prompt_version = load_prompt(failures)

        if self._fail_with is not None:
            raise self._fail_with

        invoice = self._canned or Invoice(
            is_tax_invoice=True,
            supplier_name="Bharat Components Pvt Ltd",
            supplier_address="Plot 12, MIDC, Pune 411018",
            supplier_gstin="27AABCU9603R1ZN",
            buyer_name="Acme Textiles Pvt Ltd",
            buyer_address="Mumbai 400001",
            buyer_gstin=self._org_gstin,
            invoice_number="BC/2026/001",
            invoice_date=date(2026, 11, 5),
            place_of_supply_code="27",
            reverse_charge=False,
            taxable_total=Decimal("10000.00"),
            cgst_total=Decimal("900.00"),
            sgst_utgst_total=Decimal("900.00"),
            igst_total=Decimal("0.00"),
            cess_total=None,
            round_off=Decimal("0.00"),
            grand_total=Decimal("11800.00"),
            irn=None,
            line_items=[
                LineItem(
                    description="Cotton yarn bales",
                    hsn_sac="5205",
                    quantity=Decimal("10.000"),
                    unit="BAL",
                    unit_rate=Decimal("1000.000"),
                    discount=Decimal("0.00"),
                    taxable_value=Decimal("10000.00"),
                    tax_rate=Decimal("18.000"),
                    cgst=Decimal("900.00"),
                    sgst_utgst=Decimal("900.00"),
                    igst=Decimal("0.00"),
                    cess=None,
                    line_total=Decimal("11800.00"),
                )
            ],
        )
        latency_ms = max(1, int((time.monotonic() - t0) * 1000))
        return ExtractionResult(
            parsed=invoice,
            raw_output=invoice.model_dump(mode="json"),
            input_tokens=0,
            output_tokens=0,
            latency_ms=latency_ms,
            provider="fake",
            model=model,
            prompt_version=prompt_version,
        )


class ClaudeExtractor:
    """Anthropic SDK structured-output extractor using messages.parse()."""

    def __init__(self, api_key: str, timeout_seconds: float = 60.0) -> None:
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout_seconds, max_retries=0)

    def extract(
        self,
        pages: list[PageInput],
        failures: list[str] | None,
        model: str,
    ) -> ExtractionResult:
        system_prompt, prompt_version = load_prompt(failures)
        content: list[dict[str, Any]] = []
        for page in pages:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(page.png_bytes).decode("ascii"),
                    },
                }
            )
            if page.text.strip():
                content.append(
                    {
                        "type": "text",
                        "text": f"--- Page {page.page_number} extracted text ---\n{page.text[:15000]}",
                    }
                )

        t0 = time.monotonic()
        try:
            response = self._client.messages.parse(
                model=model,
                max_tokens=4096,
                system=system_prompt,
                messages=[{"role": "user", "content": cast(Any, content)}],
                output_format=Invoice,
            )
        except self._anthropic.APITimeoutError as exc:
            raise ExtractionError("TIMEOUT", "Model request timed out.", retryable=True) from exc
        except self._anthropic.APIConnectionError as exc:
            raise ExtractionError(
                "CONNECTION_ERROR", "Model connection failed.", retryable=True
            ) from exc
        except self._anthropic.RateLimitError as exc:
            raise ExtractionError(
                "RATE_LIMIT_429", "Model rate limit hit.", retryable=True
            ) from exc
        except self._anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise ExtractionError(
                    "UPSTREAM_5XX", f"Model server error ({exc.status_code}).", retryable=True
                ) from exc
            raise ExtractionError(
                "INVALID_OUTPUT", f"Model request rejected ({exc.status_code}).", retryable=False
            ) from exc

        latency_ms = int((time.monotonic() - t0) * 1000)
        usage = response.usage
        in_tokens = int(getattr(usage, "input_tokens", 0))
        out_tokens = int(getattr(usage, "output_tokens", 0))

        stop_reason = getattr(response, "stop_reason", None)
        if stop_reason == "refusal":
            return ExtractionResult(
                parsed=None,
                raw_output={"stop_reason": "refusal"},
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                latency_ms=latency_ms,
                provider="anthropic",
                model=model,
                prompt_version=prompt_version,
                error_code="MODEL_REFUSAL",
            )
        if stop_reason != "end_turn" or response.parsed_output is None:
            return ExtractionResult(
                parsed=None,
                raw_output={"stop_reason": stop_reason},
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                latency_ms=latency_ms,
                provider="anthropic",
                model=model,
                prompt_version=prompt_version,
                error_code="INVALID_OUTPUT",
            )

        parsed: Invoice = response.parsed_output
        return ExtractionResult(
            parsed=parsed,
            raw_output=parsed.model_dump(mode="json"),
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            latency_ms=latency_ms,
            provider="anthropic",
            model=model,
            prompt_version=prompt_version,
        )


def build_extractor(
    settings: Settings, *, organisation_gstin: str = "27AAPFU0939F1ZV"
) -> Extractor:
    if settings.extractor == "fake":
        return FakeExtractor(organisation_gstin=organisation_gstin)
    return ClaudeExtractor(api_key=settings.anthropic_api_key)
