import sys
from pathlib import Path

script_dir = Path(__file__).resolve().parent
sys.path.append(str(script_dir.parent))

from sqlalchemy import case, select
from app.models.orders import Order

try:
    # Option 1: Tuple in list
    q1 = select(case([(Order.paymentMethod == 'credit', Order.finalTotal)], else_=0))
    print("Option 1 works")
except Exception as e:
    print("Option 1 failed:", e)

try:
    # Option 2: Dict
    q2 = select(case({Order.paymentMethod == 'credit': Order.finalTotal}, else_=0))
    print("Option 2 works")
except Exception as e:
    print("Option 2 failed:", e)

try:
    # Option 3: Positional arguments (SQLAlchemy 2.0 style)
    q3 = select(case((Order.paymentMethod == 'credit', Order.finalTotal), else_=0))
    print("Option 3 works")
except Exception as e:
    print("Option 3 failed:", e)
