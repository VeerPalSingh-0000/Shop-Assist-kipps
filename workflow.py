from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# Demo order table used by the ACTION step (swap with Shopify/Sheets/DB in production)
ORDERS = {
    "SA10001": {"status": "Processing, not yet shipped", "cancellable_by_human": True},
    "SA10002": {"status": "Shipped, in transit", "cancellable_by_human": False},
    "SA10003": {"status": "Out for delivery", "cancellable_by_human": False},
    "SA10004": {"status": "Delivered", "cancellable_by_human": False},
}


def load_env(path: str = ".env") -> None:
    env_file = Path(path)
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BASE_URL = os.getenv("KIPPS_BASE_URL", "https://backend.kipps.ai").rstrip("/")
CONTACTS_URL = f"{BASE_URL}/api/v1/contacts/contacts/"
API_KEY = os.getenv("KIPPS_API_KEY", "").strip()
AUTH_PREFIX = os.getenv("KIPPS_AUTH_PREFIX", "").strip()
DEMO_MODE = os.getenv("DEMO_MODE", "true").lower() == "true"
SEND_CUSTOM_FIELDS = os.getenv("SEND_CUSTOM_FIELDS", "false").lower() == "true"
FOLLOWUP_1_DELAY = int(os.getenv("FOLLOWUP_1_DELAY_SEC", "5"))
FOLLOWUP_2_DELAY = int(os.getenv("FOLLOWUP_2_DELAY_SEC", "8"))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_headers() -> dict[str, str]:
    auth_value = f"{AUTH_PREFIX} {API_KEY}".strip() if AUTH_PREFIX else API_KEY
    return {
        "Authorization": auth_value,
        "Content-Type": "application/json",
    }


def check_response(resp: requests.Response, label: str) -> dict | list:
    if not resp.ok:
        raise RuntimeError(f"[{label}] HTTP {resp.status_code}: {resp.text[:500]}")
    return resp.json() if resp.text.strip() else {}


def find_contact_id(search_term: str) -> str | None:
    resp = requests.get(
        CONTACTS_URL,
        headers=get_headers(),
        params={"search": search_term},
        timeout=15,
    )
    data = check_response(resp, "GET contacts search")
    items = data.get("results", []) if isinstance(data, dict) else data
    if items and isinstance(items, list):
        return items[0].get("id") or items[0].get("uuid")
    return None


def build_contact_payload(
    first_name: str,
    last_name: str,
    country_code: str,
    national_number: str,
    email: str,
    tags: list[str],
    meta: dict,
) -> dict:
    payload: dict = {
        "first_name": first_name,
        "last_name": last_name,
        "phone_number": f"{country_code}{national_number}",
        "country_code": country_code,
        "national_number": national_number,
        "email": email,
        "tags": tags,
    }
    if SEND_CUSTOM_FIELDS:
        payload["custom_fields"] = json.dumps(meta)
    return payload


def save_contact_kipps(payload: dict, search_term: str) -> str:
    if DEMO_MODE:
        print(f"[DRY-RUN SAVE -> POST {CONTACTS_URL}]\n{json.dumps(payload, indent=2)}")
        return "dry-run-uuid-0001"

    if not API_KEY or API_KEY == "PASTE_YOUR_REAL_KEY_HERE":
        raise RuntimeError("Put your real Kipps API key in .env (KIPPS_API_KEY).")

    existing_id = find_contact_id(search_term)
    if existing_id:
        print(f"[KIPPS] Found existing contact {existing_id}, updating via PATCH...")
        return update_contact_kipps(existing_id, payload)

    resp = requests.post(CONTACTS_URL, headers=get_headers(), json=payload, timeout=15)
    data = check_response(resp, "POST create contact")
    contact_id = (
        (data.get("id") or data.get("uuid")) if isinstance(data, dict) else None
    )
    if not contact_id:
        contact_id = find_contact_id(search_term)
    if not contact_id:
        raise RuntimeError(
            f"Contact was created (HTTP {resp.status_code}), but no id/uuid was found in response or search."
        )
    print(f"[KIPPS SAVED] HTTP {resp.status_code} | contact_id={contact_id}")
    return str(contact_id)


def update_contact_kipps(contact_id: str, payload: dict) -> str:
    url = f"{CONTACTS_URL}{contact_id}/"
    if DEMO_MODE:
        print(f"[DRY-RUN UPDATE -> PATCH {url}]\n{json.dumps(payload, indent=2)}")
        return contact_id

    resp = requests.patch(url, headers=get_headers(), json=payload, timeout=15)
    check_response(resp, "PATCH update contact")
    print(f"[KIPPS UPDATED] HTTP {resp.status_code} | contact_id={contact_id}")
    return contact_id


def normalize_order_id(raw: str) -> str | None:
    cleaned = re.sub(r"\s+", "", raw.upper())
    return cleaned if re.fullmatch(r"SA\d{5}", cleaned) else None


def detect_language(text: str) -> str:
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    hinglish_markers = {"mera", "kya", "hai", "nahi", "karna", "kab", "aayega", "chahiye"}
    if any(word in hinglish_markers for word in re.findall(r"[a-z]+", text.lower())):
        return "hinglish"
    return "en"


def classify_and_act(order_id: str | None, issue_category: str, message: str) -> dict:
    if re.search(r"\b(otp|cvv|upi\s*pin|password)\b", message.lower()):
        return {
            "priority": "high",
            "stage": "escalated_human",
            "action_summary": "Sensitive credential mention detected; warned user not to share OTP/CVV/PIN and redirected to support.",
        }

    if issue_category in {"payment_issue", "damaged_wrong"}:
        return {
            "priority": "high",
            "stage": "escalated_human",
            "action_summary": f"High-priority {issue_category}; routed to human support.",
        }

    if not order_id:
        return {
            "priority": "medium",
            "stage": "awaiting_customer",
            "action_summary": "Invalid or missing Order ID (expected SA + 5 digits). Requested valid ID.",
        }

    order = ORDERS.get(order_id)
    if not order:
        return {
            "priority": "medium",
            "stage": "awaiting_customer",
            "action_summary": f"Order {order_id} not found. Asked customer to recheck ID.",
        }

    if issue_category == "cancellation":
        note = (
            "Eligible for human-assisted cancellation."
            if order["cancellable_by_human"]
            else "Already shipped/delivered; cannot cancel—shared return policy from KB."
        )
        return {
            "priority": "medium",
            "stage": "escalated_human" if order["cancellable_by_human"] else "awaiting_customer",
            "action_summary": f"{order_id}: {order['status']}. {note}",
        }

    return {
        "priority": "low",
        "stage": "awaiting_customer",
        "action_summary": f"{order_id}: {order['status']}. Shared status and asked Resolved? Yes/No/Menu.",
    }


def run_ticket_pipeline(
    first_name: str,
    last_name: str,
    country_code: str,
    national_number: str,
    email: str,
    issue_category: str,
    raw_order_id: str,
    message: str,
    customer_replied: bool = False,
    customer_resolved: bool = False,
) -> None:
    order_id = normalize_order_id(raw_order_id)
    lang = detect_language(message)
    base_tags = [
        f"issue:{issue_category}",
        f"lang:{lang}",
        f"order:{order_id or 'invalid'}",
    ]
    meta = {
        "order_id": order_id or raw_order_id,
        "issue_category": issue_category,
        "language": lang,
        "stage": "open",
        "updated_at": now_iso(),
    }

    # STEP 1: SAVE (Create or fetch contact in Kipps Contacts)
    print("\n=== STEP 1: SAVE (Kipps Contacts) ===")
    step1_payload = build_contact_payload(
        first_name, last_name, country_code, national_number, email,
        base_tags + ["stage:open"], meta,
    )
    contact_id = save_contact_kipps(step1_payload, search_term=email)

    # STEP 2: ACTION (Validate Order ID + triage + update stage/tags)
    print("\n=== STEP 2: ACTION (Order Lookup & Triage) ===")
    decision = classify_and_act(order_id, issue_category, message)
    print(f"[DECISION] {decision['action_summary']}")
    meta.update({
        "priority": decision["priority"],
        "stage": decision["stage"],
        "last_action": decision["action_summary"],
        "updated_at": now_iso(),
    })
    step2_tags = base_tags + [
        f"priority:{decision['priority']}",
        f"stage:{decision['stage']}",
    ]
    step2_payload = build_contact_payload(
        first_name, last_name, country_code, national_number, email,
        step2_tags, meta,
    )
    update_contact_kipps(contact_id, step2_payload)

    # STEP 3A: FOLLOW-UP 1 (Time-based reminder; live WhatsApp send requires linked number)
    print(f"\n=== STEP 3A: FOLLOW-UP 1 (waiting {FOLLOWUP_1_DELAY}s) ===")
    time.sleep(FOLLOWUP_1_DELAY)
    if not customer_replied:
        msg_1 = (
            f"Hi {first_name}, aapke order {order_id or ''} ke baare mein koi update chahiye? Reply Yes/No/Menu."
            if lang == "hinglish"
            else f"Hi {first_name}, checking in on your {issue_category} request ({order_id or 'ID pending'}). Reply Yes, No, or Menu."
        )
        print(f"[FOLLOW-UP 1 QUEUED FOR WHATSAPP] {msg_1}")
        meta["followup_1_sent_at"] = now_iso()
        meta["followup_1_message"] = msg_1
        step3a_payload = build_contact_payload(
            first_name, last_name, country_code, national_number, email,
            step2_tags + ["followup:1-sent"], meta,
        )
        update_contact_kipps(contact_id, step3a_payload)

    # STEP 3B: FOLLOW-UP 2 (Event/time-based closure or internal escalation)
    print(f"\n=== STEP 3B: FOLLOW-UP 2 (waiting {FOLLOWUP_2_DELAY}s) ===")
    time.sleep(FOLLOWUP_2_DELAY)
    if customer_resolved:
        final_stage = "resolved"
        msg_2 = "Glad it's resolved! Thank you for contacting ShopAssist."
    elif decision["stage"] == "escalated_human":
        final_stage = "escalated_human"
        msg_2 = f"Internal handoff reminder: {first_name} ({order_id or 'N/A'}) awaits human review."
    else:
        final_stage = "closed_no_reply"
        msg_2 = "Closing this thread for now since we didn't hear back. Reply Menu anytime to reopen."

    print(f"[FOLLOW-UP 2 QUEUED] {msg_2}")
    meta["stage"] = final_stage
    meta["followup_2_sent_at"] = now_iso()
    meta["followup_2_message"] = msg_2
    meta["updated_at"] = now_iso()
    step3b_tags = base_tags + [
        f"priority:{decision['priority']}",
        f"stage:{final_stage}",
        "followup:1-sent",
        "followup:2-sent",
    ]
    step3b_payload = build_contact_payload(
        first_name, last_name, country_code, national_number, email,
        step3b_tags, meta,
    )
    update_contact_kipps(contact_id, step3b_payload)
    print(f"\n=== DONE: Check Kipps Contacts for {first_name} ({email}) ===")


if __name__ == "__main__":
    run_ticket_pipeline(
        first_name="Aarav",
        last_name="Demo",
        country_code="+91",
        national_number="9999900001",
        email="aarav.demo@shopassist.example",
        issue_category="order_tracking",
        raw_order_id="sa 10002",
        message="Mera order track karna hai, kab tak aayega?",
        customer_replied=False,
        customer_resolved=False,
    )
