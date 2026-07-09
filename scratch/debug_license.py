import hmac
import hashlib

payload_b64 = "eyJjb21wYW55X2lkIjoyLCJjb21wYW55X25hbWUiOiJBRkMiLCJjb21wYW55X2VtYWlsIjoicmFzaGVlZHVzYW1hODA1QGdtYWlsLmNvbSIsImV4cGlyeV9kYXRlIjoiMjAyNi0wOC0wN1QxNzo0MjoyMi43MjlaIiwic3Vic2NyaXB0aW9uX3BsYW4iOiJ0cmlhbCIsInN1YnNjcmlwdGlvbl9wcmljZSI6MCwiYWRtaW5fZW1haWwiOiJyYXNoZWVkdXNhbWE4MDVAZ21haWwuY29tIiwiYWRtaW5fdXNlcm5hbWUiOiJBZG1pbiIsImFkbWluX3Bhc3N3b3JkX2hhc2giOiIkMmIkMTAkbjVZNUVTSXhkV0lFSUtTM05oU0JFT3VDN2NXQUNTbWs3NGY5TFZ0Smw4TERIQzFJbXZwMC4iLCJtb2RlIjoiaHlicmlkIn0"
SECRET_KEY = "dinedash-pos-licensing-cryptographic-secret-key-2026"

sig_python = hmac.new(
    SECRET_KEY.encode('utf-8'),
    payload_b64.encode('utf-8'),
    hashlib.sha256
).hexdigest()

print("Python expected sig:", sig_python)
print("Node generated sig:", "0179970395efdd20af4821c33c8d2fe822983e973d2087fc2b103e1ec41df67b")
print("Match?", sig_python == "0179970395efdd20af4821c33c8d2fe822983e973d2087fc2b103e1ec41df67b")
