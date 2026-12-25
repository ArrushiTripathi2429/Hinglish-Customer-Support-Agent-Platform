"""Puts demo orders ORD-5001..5008 in the app database. Run: python -m data.seed_orders"""

from datetime import date, timedelta

from app.db.models import Order
from app.db.session import get_session, init_db
from evals.fixtures import ORDERS


def seed() -> int:
    init_db()
    today = date.today()
    with get_session() as s:
        for num, cust, item, amount, status, expected, delivered in ORDERS:
            s.merge(Order(
                order_id=f"ORD-{num}", customer_id=cust, item=item, total_amount_inr=amount,
                status=status, expected_delivery=today + timedelta(days=expected),
                delivered_on=None if delivered is None else today + timedelta(days=delivered),
                carrier=None if status == "processing" else "Delhivery",
                last_scan=None if status == "processing" else "Hub scan",
            ))
    return len(ORDERS)


if __name__ == "__main__":
    print(f"Seeded {seed()} orders")