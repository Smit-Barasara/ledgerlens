import pytest

from app.validation.gstin import compute_gstin_check_char, is_valid_gstin, normalise_gstin


def test_prd_test_vector_passes() -> None:
    assert is_valid_gstin("27AAPFU0939F1ZV") is True


def test_prd_test_vector_with_wrong_check_char_fails() -> None:
    assert is_valid_gstin("27AAPFU0939F1ZW") is False


def test_normalises_spaces_and_case() -> None:
    assert normalise_gstin(" 27 aapfu0939f1zv ") == "27AAPFU0939F1ZV"
    assert is_valid_gstin("27 aapfu 0939f1zv") is True


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "27AAPFU0939F1Z",  # too short
        "27AAPFU0939F1ZVX",  # too long
        "99AAPFU0939F1Z5",  # invalid state code
        "27AAPFU0939F1AV",  # missing Z at pos 14
        "00AAPFU0939F1Z5",  # state code 00
    ],
)
def test_invalid_gstins_fail(invalid: str) -> None:
    assert is_valid_gstin(invalid) is False


@pytest.mark.parametrize("state_code", ["25", "26", "28", "37", "38", "97"])
def test_supported_and_legacy_state_codes_accepted(state_code: str) -> None:
    prefix = f"{state_code}AAPFU0939F1Z"
    gstin = prefix + compute_gstin_check_char(prefix)
    assert is_valid_gstin(gstin) is True
