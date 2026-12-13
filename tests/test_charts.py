from decimal import Decimal
from src.analytics import chart_range, build_chart


def group(name, amount):
    return dict(group=name, amount=Decimal(amount), count=1, receipt_ids='R001')


def test_positive_axis():
    assert chart_range([22000])[0] == 0
    assert chart_range([22000])[1] > 22000


def test_refunds():
    assert chart_range([-10, 50])[0] < -10
    assert chart_range([-10, 50])[1] > 50
    assert chart_range([-10])[1] == 0


def test_zero():
    assert chart_range([0]) == [0, 1]


def test_category_chart():
    fig = build_chart([group('Food', '945.00')], 'INR')
    assert fig.data[0].orientation == 'h'
    assert fig.data[0].text[0] == '945.00'
    assert fig.layout.xaxis.range[0] == 0
    assert fig.data[0].customdata[0][0] == 'R001'
    assert fig.data[0].width == .46
    assert fig.to_json()


def test_week_chart():
    fig = build_chart([group('2026-12-07','-35'), group('Unknown date','0')], 'INR', weekly=True)
    assert fig.layout.yaxis.range[0] < -35
    assert fig.data[0].text[0] == '-35.00'
    assert fig.data[0].marker.color[0] == '#F97373'
    assert fig.layout.xaxis.type == 'category'
    assert fig.to_json()


def test_jpy_label():
    fig = build_chart([group('Travel','2000')], 'JPY')
    assert fig.data[0].text[0] == '2,000'
