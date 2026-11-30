"""Create a test Supabase user and get a JWT. Run with: python scripts/create_test_user.py"""
import os, json, urllib.request, getpass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
ANON_KEY     = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")

print("Kairos — create a test user and get a JWT")
print(f"Project: {SUPABASE_URL}")
print()

email    = input("Email (use a real one — Supabase will send a confirmation): ").strip()
password = getpass.getpass("Password (min 6 chars): ")

# Sign up
payload = json.dumps({"email": email, "password": password}).encode()
req = urllib.request.Request(
    f"{SUPABASE_URL}/auth/v1/signup",
    data=payload,
    headers={"apikey": ANON_KEY, "Content-Type": "application/json"},
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())

    token = data.get("access_token", "")
    if token:
        print()
        print("✅ Account created and signed in!")
        Path(__file__).parent.parent.joinpath(".token").write_text(token)
        print(f"\nJWT saved to .token")
        print(f"\nSet it with:")
        print(f'$env:KAIROS_TEST_USER_TOKEN = "{token}"')
    else:
        # Email confirmation required
        print()
        print("📧 Confirmation email sent! Check your inbox and click the link.")
        print("After confirming, run: python scripts/get_token.py")

except urllib.error.HTTPError as e:
    body = e.read().decode()
    if "already registered" in body:
        print("Account already exists. Run: python scripts/get_token.py")
    else:
        print(f"❌ Error ({e.code}): {body}")
