"""A fresh database with known orders (ORD-5001..5008). Dates are relative to today."""

from datetime import date, timedelta
from pathlib import Path

from app.db.models import Base, Order
from app.db.session import get_session, init_db

# id, customer, item, amount, status, expected (days from today), delivered (days from today)
ORDERS = [
    ("5001", "CUST-1", "Ceramic Mug Set", 799, "delivered", -2, -2),
    ("5002", "CUST-1", "Headphones", 2499, "delivered", -3, -3),
    ("5003", "CUST-1", "Phone Cover", 499, "shipped", -5, None),
    ("5004", "CUST-1", "Mixer Grinder", 3500, "shipped", -6, None),
    ("5005", "CUST-1", "Water Bottle", 599, "shipped", 3, None),
    ("5006", "CUST-1", "Table Lamp", 899, "delivered", -60, -60),
    ("5007", "CUST-1", "Notebook Pack", 299, "processing", 5, None),
    ("5008", "CUST-2", "Blue Kurta", 6543, "delivered", -1, -1),
]


def use_eval_db(path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = init_db(f"sqlite:///{path.as_posix()}")
    Base.metadata.drop_all(engine)  # every run starts from the same state
    Base.metadata.create_all(engine)
    today = date.today()
    with get_session() as s:
        for num, cust, item, amount, status, expected, delivered in ORDERS:
            s.add(Order(
                order_id=f"ORD-{num}", customer_id=cust, item=item, total_amount_inr=amount,
                status=status, expected_delivery=today + timedelta(days=expected),
                delivered_on=None if delivered is None else today + timedelta(days=delivered),
                carrier=None if status == "processing" else "Delhivery",
                last_scan=None if status == "processing" else "Hub scan",
            ))