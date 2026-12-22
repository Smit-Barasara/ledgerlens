import pytest

from app.core.errors import AppError
from app.documents.state import (
    DocumentStatus,
    assert_transition,
    can_delete,
    can_transition,
)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        ("UPLOADED", "QUEUED"),
        ("UPLOADED", "PROCESSING"),
        ("QUEUED", "PROCESSING"),
        ("PROCESSING", "READY"),
        ("PROCESSING", "NEEDS_REVIEW"),
        ("PROCESSING", "QUEUED"),
        ("PROCESSING", "FAILED"),
        ("FAILED", "QUEUED"),
        ("FAILED", "REJECTED"),
        ("READY", "READY"),
        ("READY", "NEEDS_REVIEW"),
        ("READY", "APPROVED"),
        ("READY", "REJECTED"),
        ("NEEDS_REVIEW", "READY"),
        ("NEEDS_REVIEW", "NEEDS_REVIEW"),
        ("NEEDS_REVIEW", "APPROVED"),
        ("NEEDS_REVIEW", "REJECTED"),
    ],
)
def test_allowed_transitions(src: str, dst: str) -> None:
    assert can_transition(src, dst) is True
    assert_transition(src, dst)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        ("UPLOADED", "APPROVED"),
        ("UPLOADED", "READY"),
        ("QUEUED", "APPROVED"),
        ("QUEUED", "REJECTED"),
        ("PROCESSING", "APPROVED"),
        ("FAILED", "APPROVED"),
        ("FAILED", "READY"),
        ("APPROVED", "REJECTED"),
        ("APPROVED", "NEEDS_REVIEW"),
        ("APPROVED", "QUEUED"),
        ("REJECTED", "APPROVED"),
        ("REJECTED", "QUEUED"),
        ("READY", "QUEUED"),
        ("READY", "FAILED"),
    ],
)
def test_forbidden_transitions_raise_invalid_state(src: str, dst: str) -> None:
    assert can_transition(src, dst) is False
    with pytest.raises(AppError) as exc_info:
        assert_transition(src, dst)
    assert exc_info.value.status == 409
    assert exc_info.value.code == "INVALID_STATE"


def test_delete_forbidden_only_while_processing() -> None:
    for status in DocumentStatus:
        if status == DocumentStatus.PROCESSING:
            assert can_delete(status.value) is False
        else:
            assert can_delete(status.value) is True
