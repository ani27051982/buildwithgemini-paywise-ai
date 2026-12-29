"""Another system uses PayWise: it signs in with a secret of its own and has invoices of its own.

    docker compose up --build --detach --wait
    uv run python scripts/demo.py

Author: Animesh Kumar Dubey
"""

import os
import time

import httpx

ADDRESS = os.environ.get("BASE_URL", "http://localhost:8080")
REALM = os.environ.get("REALM_URL", "http://localhost:8082/realms/paywise")
CLIENT = ("demo-robot", os.environ.get("DEMO_ROBOT_SECRET", "local-demo-robot-secret"))
TOUR = [
    "Show my pending invoices",
    "Add invoice inv_200 from Paper Co for 12.50",
    "Mark invoice inv_200 as paid",
    "Show invoice inv_200",
    "Show active subscriptions and flag recurring charges over $20",
]


def sign_in() -> httpx.Client:
    answer = httpx.post(
        f"{REALM}/protocol/openid-connect/token",
        data={"grant_type": "client_credentials"},
        auth=CLIENT,
    )
    token = answer.raise_for_status().json()["access_token"]
    return httpx.Client(base_url=ADDRESS, headers={"Authorization": f"Bearer {token}"}, timeout=130)


def lines(parts: list[dict]) -> list[str]:
    """The text of a reply and of the cards in it."""
    found = []
    for part in parts:
        if part["kind"] == "text":
            found.append(part["text"])
        for component in part.get("data", {}).get("surfaceUpdate", {}).get("components", []):
            if text := component["component"].get("Text"):
                found.append(text["text"]["literalString"])
    return found


def say(robot: httpx.Client, message: str, conversation: str | None) -> dict:
    """One message. When too many came in a minute, it waits and sends it again."""
    body = {"message": message, "conversation": conversation}
    while (answer := robot.post("/api/chat", json=body)).status_code == 429:
        time.sleep(int(answer.headers.get("Retry-After", 5)))
    return answer.raise_for_status().json()


def main() -> None:
    robot = sign_in()
    print("Signed in as", robot.get("/api/me").raise_for_status().json()["name"])
    conversation = None
    for message in TOUR:
        reply = say(robot, message, conversation)
        conversation = reply["conversation"]
        print(f"\n> {message}")
        for line in lines(reply["parts"]):
            print("  " + line)


if __name__ == "__main__":
    main()
