from hashlib import sha256
from decimal import Decimal
from src.schemas import Receipt


def file_fingerprint(file_bytes: bytes) -> str:
    return sha256(file_bytes).hexdigest()


def normalize(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def duplicate_reason(
    current: Receipt,
    previous: Receipt,
    current_hash: str,
    previous_hash: str
) -> str | None:

    # Check identical file content
    if current_hash and current_hash == previous_hash:
        return "Exact duplicate: identical file content."

    # Check merchant
    merchant = normalize(current.merchant)

    if not merchant or merchant != normalize(previous.merchant):
        return None

    # Check receipt reference number
    reference = normalize(current.receipt_number)

    if reference and reference == normalize(previous.receipt_number):
        return "Possible duplicate: same merchant and receipt number."

    # Check transaction details
    date = normalize(current.date)
    currency = normalize(current.currency)

    if (
        date
        and date == normalize(previous.date)
        and currency
        and currency == normalize(previous.currency)
        and current.total is not None
        and previous.total is not None
        and Decimal(str(current.total))
        == Decimal(str(previous.total))
    ):
        return "Possible duplicate: same merchant, date, currency and total."

    return None