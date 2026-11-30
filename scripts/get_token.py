"""Get a Supabase JWT for testing. Run with: python scripts/get_token.py"""
import os, json, urllib.request, getpass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
ANON_KEY     = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")

print("Kairos — get a test JWT")
print(f"Project: {SUPABASE_URL}")
print()

email    = input("Email: ").strip()
password = getpass.getpass("Password: ")

payload = json.dumps({"email": email, "password": password}).encode()
req = urllib.request.Request(
    f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
    data=payload,
    headers={
        "apikey": ANON_KEY,
        "Content-Type": "application/json",
    },
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    token = data.get("access_token", "")
    print()
    print("✅ Sign-in successful!")
    print()
    print("Your JWT (copy this):")
    print(token)
    print()
    print("Set it with:")
    print(f'$env:KAIROS_TEST_USER_TOKEN = "{token[:40]}..."')
    # Write to .token file for scripts to pick up
    token_file = Path(__file__).parent.parent / ".token"
    token_file.write_text(token)
    print(f"\nAlso saved to .token (auto-read by connect_postgres_source.py)")
except urllib.error.HTTPError as e:
    body = e.read().decode()
    print(f"❌ Sign-in failed ({e.code}): {body}")
    print()
    print("If you don't have an account yet, run: python scripts/create_test_user.py")
