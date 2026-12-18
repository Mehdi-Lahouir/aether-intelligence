"""Optional local smoke test. Creates one random Keycloak user and Mailpit message."""
import base64
import hashlib
import html
import re
import secrets
import time
from urllib.parse import parse_qs, urlparse

import httpx

kc = "http://keycloak:8080/realms/aether/protocol/openid-connect"
mail = "http://mailpit:8025/api/v1"
client = httpx.Client(timeout=12)
name = "test" + secrets.token_hex(8)
email = name + "@example.test"
password = secrets.token_urlsafe(24)
verifier = secrets.token_urlsafe(48)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
common = dict(client_id="aether-web", redirect_uri="http://localhost:8000/docs/oauth2-redirect")


def internal(url):
    if url.startswith("/realms/"):
        return "http://keycloak:8080" + html.unescape(url)
    assert url.startswith("http://localhost:8080/"), urlparse(url).netloc
    return html.unescape(url).replace("localhost:8080", "keycloak:8080", 1)


def follow(response):
    for _ in range(8):
        if not response.is_redirect or response.headers["location"].startswith(common["redirect_uri"]):
            return response
        response = client.get(internal(response.headers["location"]))
    raise RuntimeError("Too many redirects")


page = client.get(kc + "/auth", params=dict(**common, response_type="code", scope="openid email",
                  code_challenge_method="S256", code_challenge=challenge))
registration = re.search(r'href="([^"]+/login-actions/registration[^"]*)"', page.text)
assert registration, "Registration link missing"
form = client.get(internal(registration[1]))
action = re.search(r'<form[^>]+action="([^"]+)"', form.text)
assert action, "Registration form missing"
result = follow(client.post(internal(action[1]), data={
    "username": name, "email": email, "firstName": "Local", "lastName": "Test",
    "password": password, "password-confirm": password,
}))
for _ in range(15):
    messages = httpx.get(mail + "/messages").json()["messages"]
    message = next((m for m in messages if m["To"][0]["Address"] == email), None)
    if message:
        break
    time.sleep(1)
assert message, "No verification email received"
body = httpx.get(mail + "/message/" + message["ID"]).json()["Text"]
link = re.search(r'http://localhost:8080/[^\s]+', body)
assert link, "Verification link missing"
redirect = follow(client.get(internal(link[0])))
assert redirect.is_redirect, "Verification did not complete"
code = parse_qs(urlparse(redirect.headers["location"]).query)["code"][0]
exchange = client.post(kc + "/token", data=dict(**common, grant_type="authorization_code",
                       code=code, code_verifier=verifier))
token = exchange.raise_for_status().json()["access_token"]
me = client.get("http://api:8000/api/v1/me", headers={"Authorization": "Bearer " + token})
assert me.raise_for_status().json()["user_id"]
print("Registration, email verification, PKCE and authenticated API access passed.")
