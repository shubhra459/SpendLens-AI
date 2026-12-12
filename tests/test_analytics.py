from decimal import Decimal
import pytest

from src.analytics import summarize_expenses


def row(i, amount, category='Food', day='2026-12-07', currency='INR'):
    return dict(receipt_id=i, converted_total=str(amount), category=category,
                receipt_date=day, target_currency=currency)


def test_fixture_totals():
    result = summarize_expenses([row('R001', 525), row('R002', 1260, 'Transport'), row('R003', 420, 'food')], 'INR')
    assert result['total'] == Decimal('2205')
    assert result['count'] == 3
    assert {r['group']: r['amount'] for r in result['categories']} == {'Food': Decimal(945), 'Transport': Decimal(1260)}
    assert result['weeks'][0]['amount'] == Decimal(2205)
    assert result['categories'][1]['receipt_ids'] == 'R001, R003'


def test_week_boundary():
    result = summarize_expenses([row('A', 10, day='2026-12-06'), row('B', 20, day='2026-12-07')], 'INR')
    assert [r['group'] for r in result['weeks']] == ['2026-11-30', '2026-12-07']


def test_unknowns():
    result = summarize_expenses([row('A', 10, category=None, day=None)], 'INR')
    assert result['weeks'][0]['group'] == 'Unknown date'
    assert result['categories'][0]['group'] == 'Uncategorized'


def test_decimal_and_refund():
    result = summarize_expenses([row('A', '0.10'), row('B', '0.20'), row('C', '-0.05')], 'INR')
    assert result['total'] == Decimal('0.25')


def test_empty():
    assert summarize_expenses([], 'INR') == {'total': Decimal(0), 'count': 0, 'categories': [], 'weeks': []}


def test_mixed_currency():
    with pytest.raises(ValueError):
        summarize_expenses([row('A', 10, currency='USD')], 'INR')


def test_duplicate_id():
    with pytest.raises(ValueError):
        summarize_expenses([row('A', 10), row('A', 10)], 'INR')


def test_nonfinite():
    with pytest.raises(ValueError):
        summarize_expenses([row('A', 'NaN')], 'INR')


def test_invalid_date():
    with pytest.raises(ValueError):
        summarize_expenses([row('A', 10, day='bad')], 'INR')
