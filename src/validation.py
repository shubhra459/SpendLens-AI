from decimal import Decimal
from src.schemas import Receipt


def validate_receipt(receipt: Receipt) -> list[str]:

    warnings = []
    tolerance = Decimal("0.02")

    # 1. Check missing important fields
    for field in ("merchant", "date", "currency", "total"):
        if getattr(receipt, field) is None or getattr(receipt, field) == "":
            warnings.append(f"Missing required field: {field}")

    # 2. Check currency confidence
    if receipt.currency:
        confidence = receipt.field_confidence.get("currency", "")

        if confidence.lower() != "high":
            warnings.append("Currency requires confirmation.")

    # 3. Validate grand total
    if all(v is not None for v in (
        receipt.subtotal,
        receipt.tax,
        receipt.total
    )):
        expected = (
            Decimal(str(receipt.subtotal))
            + Decimal(str(receipt.tax))
            - Decimal(str(receipt.discount or 0))
        )

        difference = abs(
            expected - Decimal(str(receipt.total))
        )

        if difference > tolerance:
            warnings.append(
                f"Total mismatch: difference {difference:.2f}."
            )

    else:
        warnings.append(
            "Cannot verify total: incomplete amounts."
        )

    # 4. Validate individual line items
    if (
        receipt.subtotal is not None
        and receipt.items
        and all(item.amount is not None for item in receipt.items)
    ):
        item_sum = sum(
            (Decimal(str(item.amount)) for item in receipt.items),
            Decimal("0")
        )

        difference = abs(
            item_sum - Decimal(str(receipt.subtotal))
        )

        if difference > tolerance:
            warnings.append(
                f"Line-item subtotal mismatch: difference {difference:.2f}."
            )

    return warnings