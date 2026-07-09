import sys
import os
from datetime import datetime, timedelta

# Add fastapi-backend to path and remove script directory to avoid shadowing standard 'email' module
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, project_root)
script_dir = os.path.dirname(os.path.abspath(__file__))
if script_dir in sys.path:
    sys.path.remove(script_dir)

from app.core.license import sign_license

def main():
    expiry = datetime.now() + timedelta(days=30)
    # Mock admin password hash (bcrypt hash for "admin123")
    # Using a typical bcrypt hash for testing
    admin_password_hash = "$2b$12$R9h/lIPzNgbpcG4dy5wLFuG.F6mUe4lq.eN07XnF0i2d8Vpyz/GFe" 
    
    payload = {
        "company_id": 100,
        "company_name": "Antigravity offline Cafe",
        "company_email": "pos@antigravity.com",
        "expiry_date": expiry.isoformat(),
        "subscription_plan": "enterprise",
        "mode": "hybrid",
        "subscription_price": 500.0,
        "admin_email": "admin@antigravity.com",
        "admin_username": "admin",
        "admin_password_hash": admin_password_hash
    }
    
    token = sign_license(payload)
    print("----------------------------------------------------------------------")
    print("GENERATED OFFLINE LICENSE KEY (Copy this whole string):")
    print("----------------------------------------------------------------------")
    print(token)
    print("----------------------------------------------------------------------")

if __name__ == "__main__":
    main()
