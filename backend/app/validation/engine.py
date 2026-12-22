"""Pure validation engine runner."""

from app.validation.rules import ALL_RULES
from app.validation.types import InvoiceData, Issue, ValidationContext


def validate_invoice(invoice: InvoiceData, context: ValidationContext) -> list[Issue]:
    issues: list[Issue] = []
    for rule in ALL_RULES:
        issues.extend(rule(invoice, context))
    return issues


def has_open_errors(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)


def has_escalation_trigger(issues: list[Issue]) -> bool:
    """Escalate once if a required field is missing (V0) or V1-V5 fail."""
    trigger_rules = {"V0", "V1", "V2", "V3", "V4", "V5"}
    return any(i.severity == "error" and i.rule_id in trigger_rules for i in issues)
