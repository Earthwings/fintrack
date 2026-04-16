import sys
from unittest.mock import MagicMock, patch
from datetime import date

# Use a context manager to mock dependencies only while importing the function
with patch.dict(sys.modules, {
    'ollama': MagicMock(),
    'sqlalchemy': MagicMock(),
    'sqlalchemy.orm': MagicMock()
}):
    from fintrack.anomaly import _build_history_text

class MockTransaction:
    def __init__(self, date, recipient, amount, category):
        self.date = date
        self.recipient = recipient
        self.amount = amount
        self.category = category

def test_build_history_text_empty():
    assert _build_history_text([]) == "  (no similar past transactions found)"

def test_build_history_text_single():
    tx = MockTransaction(
        date=date(2023, 1, 1),
        recipient="Baker",
        amount=-5.50,
        category="Bakery"
    )
    expected = "  2023-01-01 · Baker · -5.5 EUR · Bakery"
    assert _build_history_text([tx]) == expected

def test_build_history_text_multiple():
    txs = [
        MockTransaction(date=date(2023, 1, 1), recipient="Baker", amount=-5.50, category="Bakery"),
        MockTransaction(date=date(2023, 1, 2), recipient="Supermarket", amount=-20.00, category="Groceries"),
    ]
    expected = (
        "  2023-01-01 · Baker · -5.5 EUR · Bakery\n"
        "  2023-01-02 · Supermarket · -20.0 EUR · Groceries"
    )
    assert _build_history_text(txs) == expected

def test_build_history_text_limit():
    txs = [
        MockTransaction(date=date(2023, 1, i+1), recipient=f"Merchant {i+1}", amount=-10.0, category="Test")
        for i in range(6)
    ]
    result = _build_history_text(txs)
    lines = result.splitlines()
    assert len(lines) == 5
    assert "Merchant 1" in lines[0]
    assert "Merchant 5" in lines[4]
    assert "Merchant 6" not in result

if __name__ == "__main__":
    test_build_history_text_empty()
    test_build_history_text_single()
    test_build_history_text_multiple()
    test_build_history_text_limit()
    print("All tests passed!")
