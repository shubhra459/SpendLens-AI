from datetime import date
from decimal import Decimal
import requests


def convert_currency(
    amount,
    source_currency,
    target_currency,
    receipt_date
):
    source = (source_currency or "").strip().upper()
    target = (target_currency or "").strip().upper()

    # Validate currency codes
    if not all(
        len(c) == 3 and c.isascii() and c.isalpha()
        for c in (source, target)
    ):
        raise ValueError(
            "Confirm both currency codes before conversion."
        )

    value = Decimal(str(amount))

    if not value.is_finite():
        raise ValueError("Amount must be finite.")

    requested = date.fromisoformat(receipt_date)

    if requested > date.today():
        raise ValueError(
            "Receipt date cannot be in the future."
        )

    # No conversion needed for identical currencies
    if source == target:
        rate = Decimal("1")
        rate_date = requested

    else:
        response = requests.get(
            "https://api.frankfurter.dev/v2/rates",
            params={
                "base": source,
                "quotes": target,
                "date": requested.isoformat()
            },
            timeout=15
        )

        response.raise_for_status()

        rows = response.json(parse_float=Decimal)

        row = next(
            (
                r for r in rows
                if r["base"] == source
                and r["quote"] == target
            ),
            None
        )

        if row is None:
            raise ValueError(
                "Historical exchange rate unavailable."
            )

        rate = Decimal(str(row["rate"]))
        rate_date = date.fromisoformat(row["date"])

        if (
            not rate.is_finite()
            or rate <= 0
            or not 0 <= (requested - rate_date).days <= 14
        ):
            raise ValueError(
                "Invalid or stale historical exchange rate."
            )

    return {
        "source_currency": source,
        "target_currency": target,
        "original_amount": value,
        "converted_amount": value * rate,
        "rate": rate,
        "receipt_date": requested.isoformat(),
        "rate_date": rate_date.isoformat(),
        "provider": (
            "Identity (no conversion)"
            if source == target
            else "Frankfurter v2"
        )
    }