import sys
from pathlib import Path
from fintrack.receipts.processor import parse_edeka_receipt

def test_edeka():
    sample_file = Path("data/receipts/edeka/Kassenbon_2026-04-02_08.52.pdf")
    if not sample_file.exists():
        print(f"File not found: {sample_file}")
        return

    parsed = parse_edeka_receipt(sample_file)
    if not parsed:
        print("Failed to parse Edeka receipt")
        return

    print(f"Retailer: {parsed.retailer}")
    print(f"Date: {parsed.date}")
    print(f"Total: {parsed.total_amount:.2f}")
    print(f"Payment: {parsed.payment_method}")
    print("\nItems:")
    for item in parsed.items:
        qty_str = f"{item.quantity:.3f}" if item.unit == "g" or item.quantity != 1.0 else f"{item.quantity:.0f}"
        norm_str = f" (Norm: {item.normalized_price:.2f})" if item.normalized_price is not None else ""
        print(f"- {item.name}: {qty_str} x {item.unit_price:.2f} = {item.total_price:.2f}{norm_str}")

if __name__ == "__main__":
    test_edeka()
