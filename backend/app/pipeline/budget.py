"""Global daily LLM budget reservation & reconciliation via atomic Redis Lua."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import redis
import yaml

PRICING_FILE = Path(__file__).resolve().parent / "pricing.yaml"
MICRO_USD = Decimal("1000000")

# Atomically reserve estimated micro-USD if daily spend + est <= cap.
_RESERVE_LUA = """
local key = KEYS[1]
local estimate = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local current = tonumber(redis.call('GET', key) or '0')
if (current + estimate) > cap then
  return 0
end
local updated = redis.call('INCRBY', key, estimate)
if updated == estimate then
  redis.call('EXPIRE', key, ttl)
end
return 1
"""


@dataclass(frozen=True)
class ModelPricing:
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    long_context_threshold_tokens: int | None = None
    long_input_per_mtok: Decimal | None = None
    long_output_per_mtok: Decimal | None = None


def load_pricing(path: Path = PRICING_FILE) -> dict[str, ModelPricing]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    models: dict[str, ModelPricing] = {}
    for name, raw in (data.get("models") or {}).items():
        models[name] = ModelPricing(
            input_per_mtok=Decimal(str(raw["input_per_mtok"])),
            output_per_mtok=Decimal(str(raw["output_per_mtok"])),
            long_context_threshold_tokens=raw.get("long_context_threshold_tokens"),
            long_input_per_mtok=(
                Decimal(str(raw["long_input_per_mtok"]))
                if raw.get("long_input_per_mtok") is not None
                else None
            ),
            long_output_per_mtok=(
                Decimal(str(raw["long_output_per_mtok"]))
                if raw.get("long_output_per_mtok") is not None
                else None
            ),
        )
    return models


def calculate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    pricing_map: dict[str, ModelPricing] | None = None,
) -> Decimal:
    prices = pricing_map if pricing_map is not None else load_pricing()
    rate = prices.get(model)
    if rate is None:
        raise ValueError(f"No pricing configured for model {model!r}.")
    in_price = rate.input_per_mtok
    out_price = rate.output_per_mtok
    if (
        rate.long_context_threshold_tokens is not None
        and input_tokens > rate.long_context_threshold_tokens
        and rate.long_input_per_mtok is not None
        and rate.long_output_per_mtok is not None
    ):
        in_price = rate.long_input_per_mtok
        out_price = rate.long_output_per_mtok
    cost = (Decimal(input_tokens) * in_price + Decimal(output_tokens) * out_price) / MICRO_USD
    return cost.quantize(Decimal("0.000001"))


def budget_key(utc_now: datetime | None = None) -> str:
    now = utc_now or datetime.now(UTC)
    return f"budget:llm:{now.strftime('%Y-%m-%d')}"


class RedisBudgetController:
    def __init__(self, redis_url: str, daily_budget_usd: Decimal) -> None:
        self._client = redis.from_url(redis_url)
        self._cap_micro = int(daily_budget_usd * MICRO_USD)
        self._reserve_script = self._client.register_script(_RESERVE_LUA)
        self._pricing = load_pricing()

    def estimate_max_cost_usd(self, model: str, page_count: int) -> Decimal:
        # Conservative estimate per call: ~2500 input tokens/page + 2500 output tokens.
        est_input = max(1, page_count) * 2500 + 1000
        est_output = 2500
        return calculate_cost_usd(model, est_input, est_output, self._pricing)

    def reserve(self, model: str, page_count: int, utc_now: datetime | None = None) -> int | None:
        """Reserve estimated micro-USD. Returns reserved micro-USD or None if over cap."""
        if model == "fake":
            return 0
        if model not in self._pricing:
            raise ValueError(f"No pricing configured for model {model!r}.")
        if self._pricing[model].input_per_mtok == 0 and self._pricing[model].output_per_mtok == 0:
            return 0
        estimate_micro = int(self.estimate_max_cost_usd(model, page_count) * MICRO_USD)
        key = budget_key(utc_now)
        allowed = int(
            self._reserve_script(keys=[key], args=[estimate_micro, self._cap_micro, 172800])
        )
        return estimate_micro if allowed == 1 else None

    def reconcile(
        self,
        model: str,
        reserved_micro: int,
        input_tokens: int,
        output_tokens: int,
        utc_now: datetime | None = None,
    ) -> Decimal:
        actual = calculate_cost_usd(model, input_tokens, output_tokens, self._pricing)
        if reserved_micro > 0:
            actual_micro = int(actual * MICRO_USD)
            delta = actual_micro - reserved_micro
            if delta != 0:
                self._client.incrby(budget_key(utc_now), delta)
        return actual

    def release(self, reserved_micro: int, utc_now: datetime | None = None) -> None:
        if reserved_micro > 0:
            self._client.incrby(budget_key(utc_now), -reserved_micro)

    def close(self) -> None:
        self._client.close()
