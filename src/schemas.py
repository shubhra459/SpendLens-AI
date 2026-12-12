from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class Receipt(BaseModel):
    merchant: str | None = None
    date: str | None = None
    receipt_number: str | None = None
    currency: str | None = None
    category: str | None = None
    payment_method: str | None = None

    subtotal: float | None = None
    tax: float | None = None
    discount: float | None = None
    total: float | None = None

    items: list[LineItem] = Field(default_factory=list)
    field_confidence: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
