import urllib.request
import urllib.error
import json

base_url = "http://localhost:8081"

endpoints = [
    {
        "name": "Root Check",
        "method": "GET",
        "url": f"{base_url}/",
        "payload": None
    },
    {
        "name": "Activation Status Check",
        "method": "GET",
        "url": f"{base_url}/api/companies/activation-status",
        "payload": None
    },
    {
        "name": "Auth Login Attempt",
        "method": "POST",
        "url": f"{base_url}/api/auth/login",
        "payload": {"email": "rasheedusama805@gmail.com", "password": "invalid-password"}
    },
    {
        "name": "Auth Forgot Password Check",
        "method": "POST",
        "url": f"{base_url}/api/auth/forgot-password",
        "payload": {"email": "rasheedusama805@gmail.com"}
    },
    {
        "name": "Get Products (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/products/",
        "payload": None
    },
    {
        "name": "Get Tables (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/tables/",
        "payload": None
    },
    {
        "name": "Get Inventory (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/inventory/",
        "payload": None
    },
    {
        "name": "Get Inventory Categories (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/inventory/categories",
        "payload": None
    },
    {
        "name": "Get Recipes (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/recipes/",
        "payload": None
    },
    {
        "name": "Get Active Register Session (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/register/active",
        "payload": None
    },
    {
        "name": "Get Expenses (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/expenses/",
        "payload": None
    },
    {
        "name": "Get Customers (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/customers/?page=1&limit=10&search=",
        "payload": None
    },
    {
        "name": "Get Dashboard Stats (Auth Protected)",
        "method": "GET",
        "url": f"{base_url}/api/dashboard/stats?timeframe=daily",
        "payload": None
    }
]

print("| Endpoint Name | Method | URL | Status Code | Result |")
print("|---|---|---|---|---|")

for ep in endpoints:
    method = ep["method"]
    url = ep["url"]
    name = ep["name"]
    payload = ep["payload"]
    
    try:
        req = urllib.request.Request(url, method=method)
        if payload is not None:
            req.add_header('Content-Type', 'application/json')
            data = json.dumps(payload).encode('utf-8')
            req.data = data
            
        with urllib.request.urlopen(req, timeout=5) as response:
            status = response.status
            result = "OK"
            print(f"| {name} | {method} | {url} | {status} | {result} |")
            
    except urllib.error.HTTPError as e:
        status = e.code
        if status == 500:
            result = "FAIL (500 Error)"
        elif status == 404:
            result = "NOT FOUND (404)"
        elif status in [400, 401, 422]:
            result = "OK (Auth/Validation Handled)"
        else:
            result = f"Response Status {status}"
        print(f"| {name} | {method} | {url} | {status} | {result} |")
        
    except Exception as e:
        print(f"| {name} | {method} | {url} | Connection Failed | Offline |")
