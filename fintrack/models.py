"""FinTrack – database models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    recipient: Mapped[str] = mapped_column(String, nullable=False)
    purpose: Mapped[str] = mapped_column(String, nullable=False, default="")
    raw_purpose: Mapped[str | None] = mapped_column(String, nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    account_type: Mapped[str] = mapped_column(String, nullable=False)  # 'joint' | 'individual'
    source_file: Mapped[str] = mapped_column(String, nullable=False)

    # Categorization
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    sub_label: Mapped[str | None] = mapped_column(String, nullable=True)
    account: Mapped[str | None] = mapped_column(String, nullable=True)
    trip_tag: Mapped[str | None] = mapped_column(String, nullable=True)
    context: Mapped[str | None] = mapped_column(String, nullable=True)

    # Review
    is_anomaly: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anomaly_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="needs_review"
    )  # auto_categorized | llm_categorized | manual_correction | needs_review

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    receipt: Mapped[Optional[Receipt]] = relationship("Receipt", back_populates="transaction", uselist=False)

    __table_args__ = (
        UniqueConstraint("date", "recipient", "amount", "account_type", name="uq_transaction"),
    )

    def __repr__(self) -> str:
        return f"<Transaction {self.date} {self.recipient!r} {self.amount}>"


class Statement(Base):
    __tablename__ = "statements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    account: Mapped[str] = mapped_column(String, nullable=False)
    bank: Mapped[str] = mapped_column(String, nullable=True)
    iban: Mapped[str | None] = mapped_column(String, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<Statement {self.filename} ({self.start_date} - {self.end_date})>"


class Receipt(Base):
    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[int] = mapped_column(Integer, ForeignKey("transactions.id"), nullable=False, unique=True)
    
    date: Mapped[date] = mapped_column(Date, nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    retailer: Mapped[str] = mapped_column(String, nullable=False)  # 'dm', 'lidl', etc.
    
    source_file: Mapped[str] = mapped_column(String, nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String, nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    transaction: Mapped[Transaction] = relationship("Transaction", back_populates="receipt")
    items: Mapped[list[ReceiptItem]] = relationship("ReceiptItem", back_populates="receipt", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Receipt {self.date} {self.retailer!r} {self.total_amount}>"


class ReceiptItem(Base):
    __tablename__ = "receipt_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_id: Mapped[int] = mapped_column(Integer, ForeignKey("receipts.id"), nullable=False)
    
    name: Mapped[str] = mapped_column(String, nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=1.0)
    unit_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    total_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    
    # Optional normalization info
    unit: Mapped[str | None] = mapped_column(String, nullable=True)  # 'g', 'ml', 'st'
    normalized_price: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)

    # Relationships
    receipt: Mapped[Receipt] = relationship("Receipt", back_populates="items")

    def __repr__(self) -> str:
        return f"<ReceiptItem {self.name!r} {self.quantity}x{self.unit_price}>"
