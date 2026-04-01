from pathlib import Path

from fintrack.receipts.processor import parse_dm_receipt


def test_parser():
    sample_files = list(Path("data/receipts/dm").glob("*.pdf"))[:5]
    for sp in sample_files:
        print(f"\n--- Testing {sp.name} ---")
        res = parse_dm_receipt(sp)
        if res:
            print(f"Date: {res.date}, Total: {res.total_amount}, Payment: {res.payment_method}")
            for item in res.items:
                norm = (
                    f" (Norm: {item.normalized_price:.2f}/{item.unit})"
                    if item.normalized_price
                    else ""
                )
                print(
                    f"  {item.quantity}x {item.name[:40]:<40} "
                    f"{item.unit_price:>6.2f} {item.total_price:>6.2f}{norm}"
                )
        else:
            print("Failed to parse.")

if __name__ == "__main__":
    test_parser()
