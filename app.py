"""SpendLens AI: receipt review and expense reporting interface."""
import csv
import io
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from src.batch import process_batch
from src.currency import convert_currency
from src.schemas import Receipt, LineItem
from src.validation import validate_receipt
from src.duplicates import duplicate_reason
from src.expense_qa import interpret_question, execute_plan
from src.analytics import render_analytics
from src.ui import apply_style, render_brand, render_empty_state

TEXT_FIELDS = ("merchant", "date", "receipt_number", "currency", "category", "payment_method")
AMOUNT_FIELDS = ("subtotal", "tax", "discount", "total")
ITEM_FIELDS = ("description", "quantity", "unit_price", "amount")
TARGETS = ("INR", "USD", "EUR", "GBP", "JPY", "AUD", "CAD", "SGD", "AED")


def text_value(value):
    return "" if value is None else str(value)


def read_amount(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).strip())
        result = float(number)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("Amounts must be numbers or blank.") from None
    if not number.is_finite() or not math.isfinite(result):
        raise ValueError("Amounts must be finite.")
    return result


def corrected_receipt(original, fields, item_rows):
    values = original.model_dump()
    for field in TEXT_FIELDS:
        values[field] = str(fields.get(field) or "").strip() or None
    if values["currency"]:
        values["currency"] = values["currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", values["currency"]):
            raise ValueError("Use a three-letter currency code, such as INR.")
    if values["date"]:
        try:
            parsed = date.fromisoformat(values["date"])
            if parsed.isoformat() != values["date"] or parsed > date.today():
                raise ValueError
        except ValueError:
            raise ValueError("Enter a valid, non-future date in YYYY-MM-DD format.") from None
    for field in AMOUNT_FIELDS:
        values[field] = read_amount(fields.get(field))
    items = []
    for row in item_rows:
        description = str(row.get("description") or "").strip()
        numbers = {f: read_amount(row.get(f)) for f in ITEM_FIELDS[1:]}
        if not description and all(v is None for v in numbers.values()):
            continue
        if not description:
            raise ValueError("Each nonempty item needs a description.")
        items.append(LineItem(description=description, **numbers))
    values["items"] = items
    # AI estimates stay in the original record; they are not user confidence scores.
    values["warnings"] = []
    return Receipt.model_validate(values)


def review_warnings(receipt, currency_confirmed=False):
    warnings = validate_receipt(receipt)
    if currency_confirmed and receipt.currency:
        warnings = [w for w in warnings if w != "Currency requires confirmation."]
    return warnings


def same_document(a, b):
    return bool((a.get("file_hash") and a["file_hash"] == b.get("file_hash")) or
                (a.get("image_hash") and a["image_hash"] == b.get("image_hash")))


def possible_duplicates(record, candidate, records):
    matches = []
    for other in records:
        if other is record or other.get("current") is None:
            continue
        # Exact/pixel duplicates and weaker metadata matches are distinct.
        if same_document(record, other):
            reason = "Same file or image pixels"
        else:
            reason = duplicate_reason(candidate, other["current"], record["file_hash"], other["file_hash"])
        if reason:
            matches.append(f"{other['id']}: {reason}")
    return matches


def approval_error(record, candidate, records, confirmed, acknowledged, note):
    if not confirmed:
        return "Confirm that you checked the receipt and its currency."
    if any(getattr(candidate, f) in (None, "") for f in ("currency", "total")):
        return "Confirmed currency and total are required for approval."
    for other in records:
        if other is not record and other.get("approved") and same_document(record, other):
            return f"{other['id']} is already approved for the same document."
    if (review_warnings(candidate, True) or possible_duplicates(record, candidate, records)) and (not acknowledged or not note.strip()):
        return "Acknowledge remaining warnings and explain your decision in the review note."
    return None


def money(value, currency):
    quantum = Decimal("1") if currency == "JPY" else Decimal("0.01")
    return Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)


def build_report(records, target, converter=convert_currency):
    rows, errors, included = [], [], []
    for r in records:
        if not r.get("approved"):
            continue
        receipt = r["current"]
        if any(same_document(r, other) for other in included):
            errors.append(f"{r['id']}: duplicate excluded from report.")
            continue
        try:
            if not receipt.date:
                if receipt.currency != target:
                    errors.append(f"{r['id']}: transaction date required for historical currency conversion.")
                    continue
                result = {"converted_amount": Decimal(str(receipt.total)), "rate": Decimal("1"), "rate_date": "", "provider": "Identity (no conversion)"}
            else:
                result = converter(receipt.total, receipt.currency, target, receipt.date)
            converted = money(result["converted_amount"], target)
            rows.append({
                "receipt_id": r["id"], "source": r["source"],
                "merchant": receipt.merchant or "", "receipt_date": receipt.date or "",
                "receipt_number": receipt.receipt_number or "", "category": receipt.category or "Uncategorized",
                "original_currency": receipt.currency, "original_total": str(receipt.total),
                "target_currency": target, "converted_total": str(converted),
                "exchange_rate": str(result["rate"]), "rate_date": result["rate_date"],
                "rate_provider": result["provider"], "review_note": r.get("note", ""),
                "warnings": "; ".join(review_warnings(receipt, True)),
            })
            included.append(r)
        except Exception as exc:
            errors.append(f"{r['id']}: conversion unavailable ({type(exc).__name__}).")
    total = sum((Decimal(row["converted_total"]) for row in rows), Decimal("0"))
    return rows, errors, total


def csv_bytes(rows):
    if not rows:
        return b""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    numeric = {"original_total", "converted_total", "exchange_rate"}
    for row in rows:
        safe = {}
        for key, value in row.items():
            value = str(value)
            # Prevent spreadsheet formulas in untrusted text fields.
            if key not in numeric and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            safe[key] = value
        writer.writerow(safe)
    return output.getvalue().encode("utf-8-sig")


def run():
    import pandas as pd
    import streamlit as st
    import pymupdf

    st.set_page_config(page_title="SpendLens AI", page_icon="🧾", layout="wide")
    apply_style(st)
    render_brand(st)
    st.caption("Session only: a new batch replaces the previous batch. Download reports before clearing or closing the session.")
    st.info("Use non-sensitive receipts. Uploaded documents are sent to Gemini for extraction. Review extracted data before reporting.")
    state = st.session_state
    if "records" not in state:
        state.records = []
        state.batch_id = 0
        state.report = None

    with st.sidebar:
        st.caption("WORKSPACE / INBOX")
        st.header("1 · Upload receipts")
        uploads = st.file_uploader("JPG, JPEG, PNG or PDF", type=["jpg", "jpeg", "png", "pdf"], accept_multiple_files=True)
        consent = st.checkbox("I agree to send these files to Gemini.")
        st.caption("Up to 15 files, 30 MB combined; 10 MB and 10 PDF pages per file. One logical receipt per PDF.")
        if st.button("Process / replace batch", disabled=not uploads or not consent, type="primary"):
            if len(uploads) > 15 or sum(u.size for u in uploads) > 30 * 1024 * 1024:
                st.error("Select at most 15 files and 30 MB total.")
            else:
                files = [(Path(u.name).name, u.getvalue()) for u in uploads]
                try:
                    with st.spinner("Extracting and validating receipts…"):
                        results = process_batch(files)
                    new = []
                    for i, (result, (_, data)) in enumerate(zip(results, files), start=1):
                        original = result["receipt"]
                        new.append({**result, "id": f"R{i:03d}", "data": data,
                                    "original": original, "current": original.model_copy(deep=True) if original else None,
                                    "approved": False, "confirmed": False, "note": "", "history": []})
                    state.records = new
                    state.batch_id += 1
                    state.report = None
                except Exception as exc:
                    st.error(f"Batch could not start ({type(exc).__name__}). Check your API configuration.")
        if st.button("Clear session receipts", disabled=not state.records):
            state.records = []
            state.batch_id += 1
            state.report = None
            st.rerun()

    records = state.records
    if not records:
        render_empty_state(st)
        return

    counts = st.columns(3)
    counts[0].metric("Files", len(records))
    counts[1].metric("Approved", sum(bool(r["approved"]) for r in records))
    counts[2].metric("Failed", sum(bool(r["error"]) for r in records))
    st.subheader("2 · Review and correct")
    choices = {r["id"]: r for r in records}
    selected = st.selectbox("Receipt", list(choices), format_func=lambda x: f"{x} · {choices[x]['source']} · {'Approved' if choices[x]['approved'] else 'Failed' if choices[x]['error'] else 'Needs review'}", key=f"selection_{state.batch_id}")
    r = choices[selected]
    if r["error"]:
        st.error(r["error"])
    else:
        prefix = f"review_{state.batch_id}_{selected}_{len(r['history'])}"
        left, right = st.columns([1, 1])
        with left:
            st.markdown("**Source document**")
            try:
                if r["source"].lower().endswith(".pdf"):
                    with pymupdf.open(stream=r["data"], filetype="pdf") as doc:
                        page = doc[0]
                        scale = min(2.0, 1200 / max(page.rect.width, page.rect.height))
                        st.image(page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png"))
                        st.caption(f"Preview: page 1 of {len(doc)}")
                else:
                    st.image(r["data"])
                st.download_button("Open original file", data=r["data"], file_name=r["source"], key=prefix+"_source")
            except Exception:
                st.warning("Preview unavailable. Review the original file separately.")
            with st.expander("Original AI extraction and confidence"):
                st.caption("AI confidence labels are estimates, not calibrated probabilities.")
                st.json(r["original"].model_dump(mode="json"))
            if r["history"]:
                with st.expander("Correction history"):
                    st.json(r["history"])
        with right:
            current = r["current"]
            for warning in review_warnings(current, r["confirmed"]):
                st.warning(warning)
            for warning in possible_duplicates(r, current, records):
                st.warning("Duplicate review: " + warning)
            if r["approved"]:
                st.success("Approved for reporting. Saving edits will require approval again.")
            with st.form(prefix):
                fields = {}
                for section, names in (("Receipt details", TEXT_FIELDS), ("Financial amounts", AMOUNT_FIELDS)):
                    st.markdown(f"**{section}**")
                    columns = st.columns(2)
                    for i, field in enumerate(names):
                        with columns[i % 2]:
                            fields[field] = st.text_input(field.replace("_", " ").title(), value=text_value(getattr(current, field)), help="Original AI confidence: " + str(r["original"].field_confidence.get(field, "not provided")))
                st.markdown("**Purchased items** (edit or add rows)")
                items = pd.DataFrame([{f: text_value(getattr(item, f)) for f in ITEM_FIELDS} for item in current.items], columns=ITEM_FIELDS, dtype=str)
                edited = st.data_editor(items, num_rows="dynamic", hide_index=True, key=prefix+"_items", column_config={f: st.column_config.TextColumn(f.replace("_", " ").title()) for f in ITEM_FIELDS})
                confirmed = st.checkbox("I checked the source values and confirmed the currency.", value=False)
                ack = st.checkbox("I accept any remaining warnings or potential duplicate flags.")
                note = st.text_area("Review note (required to approve with warnings)", value=r["note"])
                save = st.form_submit_button("Save corrections")
                approve = st.form_submit_button("Save and approve", type="primary")
            if save or approve:
                try:
                    candidate = corrected_receipt(r["original"], fields, edited.fillna("").to_dict("records"))
                    error = approval_error(r, candidate, records, confirmed, ack, note) if approve else None
                    if error:
                        st.error(error)
                    else:
                        r["history"].append({"before": current.model_dump(mode="json"), "after": candidate.model_dump(mode="json"), "approved": bool(approve), "note": note})
                        r.update(current=candidate, approved=bool(approve), confirmed=confirmed, note=note)
                        state.report = None
                        st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    st.divider()
    st.subheader("3 · Expense report")
    target = st.selectbox("Reporting currency", TARGETS)
    if st.button("Generate report", disabled=not any(r["approved"] for r in records), type="primary"):
        with st.spinner("Retrieving historical exchange rates…"):
            state.report = (target, *build_report(records, target))
    if state.report and state.report[0] == target:
        _, rows, errors, total = state.report
        for error in errors:
            st.warning(error)
        st.metric("Total of included expenses", f"{target} {total:,.0f}" if target == "JPY" else f"{target} {total:,.2f}")
        st.caption(f"{len(rows)} included; {sum(bool(r['approved']) for r in records)-len(rows)} approved but excluded. Reference FX rates may differ from bank rates.")
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True)
            st.download_button("Download expense CSV", csv_bytes(rows), file_name="spendlens_report.csv", mime="text/csv")
            render_analytics(st, pd, rows, target, total)
    else:
        st.caption("Approve reviewed receipts, then generate a report. Corrections invalidate the previous report.")

    draft_rows = [{"receipt_id": r["id"], "source": r["source"], "status": "Approved" if r["approved"] else "Needs review", "merchant": r["current"].merchant or "", "receipt_date": r["current"].date or "", "original_currency": r["current"].currency or "", "original_total": "" if r["current"].total is None else str(r["current"].total), "warnings": "; ".join(review_warnings(r["current"], r["confirmed"]))} for r in records if r.get("current") is not None]
    if draft_rows:
        st.download_button("Download review records CSV (includes drafts)", csv_bytes(draft_rows), file_name="spendlens_review.csv", mime="text/csv")

    st.divider()
    st.subheader("4 · AI expense assistant")
    st.caption("Spending answers use only the current generated report. Review questions use the whole batch. Gemini interprets the question; Python calculates and cites receipt IDs.")
    st.caption("Examples: How much did I spend? Largest expense? Spending by category? Which receipts have issues? Which are duplicates?")
    report_rows = state.report[1] if state.report and state.report[0] == target else []
    if state.report and state.report[0] == target and state.report[2]:
        st.warning("Some approved expenses are excluded from this report. Spending answers cover included rows only.")
    review_rows = []
    for record in records:
        current = record.get("current")
        review_rows.append({"receipt_id": record["id"],
            "issues": ([record["error"]] if record.get("error") else review_warnings(current, record["confirmed"]) if current else []),
            "duplicates": possible_duplicates(record, current, records) if current else []})
    with st.form("expense_question"):
        question = st.text_input("Ask about your receipts", max_chars=500)
        qa_consent = st.checkbox("Allow Gemini to receive my question and report labels (merchant, category, currency and receipt IDs).")
        ask = st.form_submit_button("Ask SpendLens AI", type="primary")
    if ask:
        if not qa_consent:
            st.warning("Confirm consent before asking the AI.")
        else:
            try:
                with st.spinner("Interpreting question and checking report…"):
                    plan = interpret_question(question, report_rows)
                    answer = execute_plan(plan, report_rows, review_rows)
                st.write(answer["message"])
                with st.expander("Interpreted question — check these filters"):
                    st.json(plan)
                if answer["references"]:
                    st.write("Receipt references: " + ", ".join(answer["references"]))
                    st.dataframe(pd.DataFrame(answer["details"]), hide_index=True)
                    for rid in dict.fromkeys(answer["references"]):
                        source = choices.get(rid)
                        if source:
                            st.download_button(f"Original {rid}", source["data"], file_name=source["source"], key=f"qa_source_{rid}_{state.batch_id}")
            except ValueError as exc:
                st.warning(str(exc))
            except Exception as exc:
                st.error(f"AI assistant unavailable ({type(exc).__name__}). Your report is unchanged. Try again later.")


if __name__ == "__main__":
    run()
