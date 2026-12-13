"""Deterministic analytics for included, converted expense report rows."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal


def summarize_expenses(rows, currency):
    """Group signed net spending by category and Monday-starting week.

    Unknown dates stay in a separate bucket. No AI or network calls.
    """
    categories = defaultdict(lambda: {"amount": Decimal(0), "receipt_ids": []})
    weeks = defaultdict(lambda: {"amount": Decimal(0), "receipt_ids": []})
    labels = {}
    seen = set()
    total = Decimal(0)
    for row in rows:
        if row["target_currency"] != currency:
            raise ValueError("Analytics requires one reporting currency.")
        rid = row["receipt_id"]
        if rid in seen:
            raise ValueError("Repeated receipt ID in report.")
        seen.add(rid)
        amount = Decimal(str(row["converted_total"]))
        if not amount.is_finite():
            raise ValueError("Invalid report amount.")
        label = " ".join(str(row.get("category") or "").split()) or "Uncategorized"
        key = label.casefold()
        labels.setdefault(key, label)
        raw_date = row.get("receipt_date")
        if raw_date:
            day = date.fromisoformat(raw_date)
            week = (day - timedelta(days=day.weekday())).isoformat()
        else:
            week = "Unknown date"
        for group in (categories[key], weeks[week]):
            group["amount"] += amount
            group["receipt_ids"].append(rid)
        total += amount

    def entry(label, group):
        return {"group": label, "amount": group["amount"],
                "count": len(group["receipt_ids"]),
                "receipt_ids": ", ".join(group["receipt_ids"])}

    return {"total": total, "count": len(seen),
            "categories": [entry(labels[k], v) for k, v in sorted(categories.items(), key=lambda kv: (-kv[1]["amount"], kv[0]))],
            "weeks": [entry(k, v) for k, v in sorted(weeks.items(), key=lambda kv: (kv[0] == "Unknown date", kv[0]))]}



def chart_range(amounts):
    """A zero-based range for positive-only data, including signed refunds."""
    low = min([0.0, *amounts])
    high = max([0.0, *amounts])
    if low == high:
        return [0.0, 1.0]
    pad = (high - low) * 0.28
    return [low - pad if low < 0 else 0.0, high + pad if high > 0 else 0.0]


def build_chart(groups, currency, *, weekly=False):
    import plotly.graph_objects as go
    from html import escape

    names = [escape(g['group']) for g in groups]
    amounts = [float(g['amount']) for g in groups]
    # Exact Decimal strings for tooltips and labels; floats only for geometry.
    labels = [f"{g['amount']:,.0f}" if currency == 'JPY' else f"{g['amount']:,.2f}" for g in groups]
    details = [[escape(g['receipt_ids']), label, g['count']] for g, label in zip(groups, labels)]
    trace = dict(marker_color=['#F97373' if v < 0 else ('#60A5FA' if weekly else '#14B8A6') for v in amounts],
                 width=0.46, text=labels, textposition='outside', cliponaxis=False,
                 customdata=details, hovertemplate=f"%{{{'x' if weekly else 'y'}}}<br>{escape(currency)} %{{customdata[1]}}<br>Receipts (%{{customdata[2]}}): %{{customdata[0]}}<extra></extra>")
    # Make singleton bars narrow even when there is only one category/week.
    ordinal = dict(type='category', categoryorder='array', categoryarray=names,
                   automargin=True, range=[-0.65, max(0.65, len(names)-0.35)])
    numeric = dict(range=chart_range(amounts), zeroline=True, showgrid=True,
                   tickformat=',.0f' if currency == 'JPY' else ',.2~f', title=currency,
                   automargin=True)
    if weekly:
        fig = go.Figure(go.Bar(x=names, y=amounts, **trace))
        fig.update_xaxes(**ordinal, tickangle=0 if len(names) <= 4 else -30)
        fig.update_yaxes(**numeric)
    else:
        fig = go.Figure(go.Bar(x=amounts, y=names, orientation='h', **trace))
        ordinal['range'] = list(reversed(ordinal['range']))
        fig.update_yaxes(**ordinal)
        fig.update_xaxes(**numeric)
    fig.update_layout(height=320 if weekly else max(290, 65*len(names)+60),
                      margin=dict(l=12,r=28,t=18,b=22), showlegend=False,
                      paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
                      hoverlabel=dict(namelength=-1), bargap=.45)
    return fig


def render_analytics(st, pd, rows, currency, report_total):
    st.subheader('Spending analytics')
    st.caption(f'Approved and included expenses only · {currency} · refunds reduce totals.')
    try:
        summary = summarize_expenses(rows, currency)
        if summary['total'] != report_total:
            raise ValueError('Analytics and report totals do not reconcile.')
    except (ValueError, ArithmeticError, KeyError) as exc:
        st.error(f'Analytics unavailable: {exc}')
        return
    n, c = summary['count'], len(summary['categories'])
    stats = st.columns(3)
    stats[0].metric('Net spending', f'{currency} {summary["total"]:,.0f}' if currency == 'JPY' else f'{currency} {summary["total"]:,.2f}')
    stats[1].metric('Included receipts', n)
    stats[2].metric('Categories', c)
    st.caption(f'{n} included {"receipt" if n == 1 else "receipts"} across {c} {"category" if c == 1 else "categories"}.')
    left, right = st.columns(2)
    for column, heading, groups, axis, weekly in (
        (left, 'By category', summary['categories'], 'Category', False),
        (right, 'By week', summary['weeks'], 'Week starting Monday', True),
    ):
        with column:
            st.markdown(f'**{heading}**')
            if groups:
                try:
                    st.plotly_chart(build_chart(groups, currency, weekly=weekly), theme='streamlit', config={'displaylogo':False, 'responsive':True}, key=f'analytics_{axis}')
                except ImportError:
                    st.info('Interactive charts require Plotly; exact totals remain available below.')
            with st.expander('View exact amounts and receipt references'):
                st.dataframe(pd.DataFrame([{axis: g['group'], f'Net amount ({currency})': format(g['amount'], 'f'), 'Receipts': g['count'], 'Receipt IDs': g['receipt_ids']} for g in groups]), hide_index=True)
    st.caption('Undated expenses are grouped as Unknown date. Exact Decimal values remain in the report and tables.')
