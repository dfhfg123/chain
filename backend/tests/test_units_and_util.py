"""Unit conversion and shared parsing helpers."""
from __future__ import annotations

from datetime import date

from backend.app import db
from backend.app.services.analytics import agg_quantities, ratio_agg
from backend.app.services.etl import convert_quantity, normalize_unit, unit_factor
from backend.app.util import parse_bool, parse_date, parse_number, round_qty


def test_parse_number_handles_na_and_thousands():
    assert parse_number("N/A") is None
    assert parse_number("") is None
    assert parse_number("—") is None
    assert parse_number("1,234.5") == 1234.5
    assert parse_number("12%") == 12.0
    assert parse_number("abc") is None
    assert parse_bool("是", False) is True
    assert parse_bool("0", True) is False


def test_parse_date_formats():
    assert parse_date("2026-12-23") == date(2026, 12, 23)
    assert parse_date("2026/12/23") == date(2026, 12, 23)
    assert parse_date("2026年12月23日") == date(2026, 12, 23)
    assert parse_date("2026-12-23 10:20:30") == date(2026, 12, 23)
    assert parse_date("2026-13-40") is None


def test_unit_conversion_and_incompatible_unit(isolated_data):
    assert normalize_unit("KG") == "kg"
    assert normalize_unit("千克") == "kg"
    with db.connect() as conn:
        assert unit_factor(conn, "kg", "kg") == 1.0
        assert unit_factor(conn, "吨", "kg") == 1000.0
        assert unit_factor(conn, "箱", "件") == 12.0
        qty, warn = convert_quantity(conn, 2, "吨", "kg")
        assert qty == 2000.0 and warn is None
        qty, warn = convert_quantity(conn, 3, "件", "kg")
        assert qty is None and warn and "无法换算" in warn


def test_quantity_aggregation_groups_by_unit_and_marks_missing():
    grouped = agg_quantities([(10, "kg"), (5, "kg"), (2, "件"), (None, "kg")])
    assert grouped["value"] is None
    assert grouped["missing_count"] == 1
    assert "无法直接汇总" in grouped["unavailable_reason"]
    assert {g["unit"]: g["value"] for g in grouped["groups"]} == {"kg": 15.0, "件": 2.0}

    single = agg_quantities([(10, "kg"), (5.5, "kg")])
    assert single["value"] == 15.5 and single["unit"] == "kg"

    empty = agg_quantities([(None, "kg")])
    assert empty["value"] is None and "缺少" in empty["unavailable_reason"]

    ratio = ratio_agg([(4, 5, "件"), (1, 2, "件")])
    assert ratio["value"] == round_qty(5 / 7)
    mixed = ratio_agg([(4, 5, "件"), (1, 2, "kg")])
    assert mixed["value"] is None and len(mixed["groups"]) == 2
