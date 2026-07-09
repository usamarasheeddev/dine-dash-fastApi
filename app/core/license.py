import hmac
import hashlib
import json
import base64
from datetime import datetime
from typing import Optional, Dict, Any
from app.core.config import settings

SECRET_KEY = getattr(settings, "LICENSE_SECRET_KEY", "dinedash-pos-licensing-cryptographic-secret-key-2026")

def sign_license(payload: Dict[str, Any]) -> str:
    """
    Generates a cryptographically signed license string (payload + signature).
    This function runs in the Cloud backend / Super Admin portal.
    """
    payload_json = json.dumps(payload, sort_keys=True)
    payload_b64 = base64.urlsafe_b64encode(payload_json.encode('utf-8')).decode('utf-8')
    
    sig = hmac.new(
        SECRET_KEY.encode('utf-8'),
        payload_b64.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    
    return f"{payload_b64}.{sig}"

def verify_and_parse_license(license_str: str) -> Optional[Dict[str, Any]]:
    """
    Verifies the signature of the license string and parses the payload.
    Returns the payload if signature is valid and license is not expired, otherwise None.
    """
    try:
        parts = license_str.strip().split(".")
        if len(parts) != 2:
            return None
        
        payload_b64, signature = parts
        
        expected_sig = hmac.new(
            SECRET_KEY.encode('utf-8'),
            payload_b64.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        
        if not hmac.compare_digest(expected_sig, signature):
            return None
        
        # Pad base64url payload if missing trailing '='
        rem = len(payload_b64) % 4
        if rem > 0:
            payload_b64_padded = payload_b64 + '=' * (4 - rem)
        else:
            payload_b64_padded = payload_b64

        payload_json = base64.urlsafe_b64decode(payload_b64_padded.encode('utf-8')).decode('utf-8')
        payload = json.loads(payload_json)
        
        expiry_str = payload.get("expiry_date")
        if not expiry_str:
            return None
            
        # Clean 'Z' suffix to parse as naive UTC
        if expiry_str.endswith('Z'):
            expiry_str = expiry_str[:-1]
        if '+' in expiry_str:
            # Drop timezone offset for simple comparison
            expiry_str = expiry_str.split('+')[0]
            
        expiry_date = datetime.fromisoformat(expiry_str)
        if expiry_date < datetime.utcnow():
            return None
            
        return payload
    except Exception as e:
        import logging
        logging.getLogger("uvicorn").error(f"License parse error: {str(e)}")
        return None
