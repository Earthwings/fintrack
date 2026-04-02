import sys
from pathlib import Path
from fintrack.receipts.processor import parse_ikea_receipt

def test_ikea():
    sample_file = Path("data/receipts/ikea/Kassenbon 9900224005500043140226.pdf")
    if not sample_file.exists():
        print(f"File not found: {sample_file}")
        return

    parsed = parse_ikea_receipt(sample_file)
    if not parsed:
        print("Failed to parse IKEA receipt")
        return

    print(f"Retailer: {parsed.retailer}")
    print(f"Date: {parsed.date}")
    print(f"Total: {parsed.total_amount:.2f}")
    print(f"Payment: {parsed.payment_method}")
    print("\nItems:")
    for item in parsed.items:
        qty_str = f"{item.quantity:.0f}" if item.quantity == int(item.quantity) else f"{item.quantity:.3f}"
        norm_str = f" (Norm: {item.normalized_price:.2f})" if item.normalized_price is not None else ""
        print(f"- {item.name}: {qty_str} x {item.unit_price:.2f} = {item.total_price:.2f}{norm_str}")

if __name__ == "__main__":
    test_ikea()
