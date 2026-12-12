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


def render_analytics(st, pd, rows, currency, report_total):
    st.subheader("Spending analytics")
    st.caption(f"Approved and included expenses only · {currency} · signed net spending (refunds reduce totals).")
    try:
        summary = summarize_expenses(rows, currency)
        if summary["total"] != report_total:
            raise ValueError("Analytics and report totals do not reconcile.")
    except (ValueError, ArithmeticError, KeyError) as exc:
        st.error(f"Analytics unavailable: {exc}")
        return
    st.write(f"{summary['count']} included receipts across {len(summary['categories'])} categories.")
    left, right = st.columns(2)
    for column, heading, groups, axis in (
        (left, "By category", summary["categories"], "Category"),
        (right, "By week", summary["weeks"], "Week starting Monday"),
    ):
        with column:
            st.markdown(f"**{heading}**")
            chart = pd.DataFrame([{axis: g["group"], currency: float(g["amount"])} for g in groups])
            if not chart.empty:
                st.bar_chart(chart.set_index(axis))
            st.dataframe(pd.DataFrame([{axis: g["group"], f"Net amount ({currency})": format(g["amount"], "f"), "Receipts": g["count"], "Receipt IDs": g["receipt_ids"]} for g in groups]), hide_index=True)
    st.caption("Undated expenses appear in an Unknown date bucket. Charts are visual approximations; tables retain the exact report amounts.")
