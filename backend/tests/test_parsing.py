from datetime import date
from decimal import Decimal

from ledgerline.parsing import format_quantity, parse_amount, parse_date, parse_decimal, parse_email_sent_date


def test_parse_amount_indian_grouping():
    assert parse_amount("1,23,456.00") == 123456.0


def test_parse_amount_rupee_symbol():
    assert parse_amount("₹ 2,480.00") == 2480.0


def test_parse_amount_rs_prefix_and_slash_dash_suffix():
    assert parse_amount("Rs. 66,375/-") == 66375.0
    assert parse_amount("Rs 56,250.00") == 56250.0


def test_parse_amount_lakh_and_crore_words():
    assert parse_amount("₹1.2 lakh") == 120000.0
    assert parse_decimal("2.5 crore") == Decimal("25000000.00")


def test_parse_amount_usd_symbol():
    assert parse_amount("$1,298.00") == 1298.0


def test_parse_amount_passes_numbers_through():
    assert parse_amount(1789.2) == 1789.2


def test_parse_amount_empty_is_none():
    assert parse_amount("") is None


def test_format_quantity_integers_and_decimals():
    assert format_quantity(12.0) == "12"
    assert format_quantity("500") == "500"
    assert format_quantity("2.5") == "2.5"


def test_parse_date_iso():
    assert parse_date("2026-04-25") == date(2026, 4, 25)


def test_parse_date_indian_day_first_default():
    # Indian vendors print DD/MM/YYYY (AP Policy §1): 03/04/2026 -> 3 April 2026
    assert parse_date("03/04/2026") == date(2026, 4, 3)
    assert parse_date("11-04-2026") == date(2026, 4, 11)
    assert parse_date("05.04.2026") == date(2026, 4, 5)


def test_parse_date_us_month_first():
    # US vendors print MM/DD/YYYY (AP Policy §1): 04/03/2026 -> 3 April 2026
    assert parse_date("04/03/2026", dayfirst=False) == date(2026, 4, 3)


def test_parse_date_day_first_when_unambiguous():
    assert parse_date("25/04/2026") == date(2026, 4, 25)


def test_parse_email_sent_date():
    eml = "From: a@b.com\nDate: Tue, 28 Apr 2026 12:05:00 +0530\n\nBody"
    assert parse_email_sent_date(eml) == date(2026, 4, 28)
