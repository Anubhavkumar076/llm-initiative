# gmail_agent.py
"""
Core Gmail logic:

- Fetch all message IDs in a date range.
- For each message, fetch metadata (From, Date, Subject, size, snippet).
- Group by sender.
- Compute summary per sender:
    - sender (email address)
    - email_count
    - first_email, last_email
    - total_size_kb
    - ids (message IDs)
    - sample_subjects (up to N)
    - sample_snippets (up to M, short content previews)
- Delete messages for selected senders.
"""

from __future__ import annotations

from collections import defaultdict, Counter
from typing import List, Dict, Any

from dateutil import parser as date_parser
from email.utils import parseaddr
from googleapiclient.discovery import Resource


def _list_all_message_ids(service: Resource, query: str) -> List[str]:
    """
    List ALL message IDs for a given Gmail search query.

    Handles pagination using nextPageToken.

    :param service: Authenticated Gmail API service.
    :param query: Gmail search query (e.g. 'after:2024/01/01 before:2024/02/01').
    :return: List of message ID strings.
    """


    print("\n==================")
    print("DEBUG: Running message ID fetch")
    print("Gmail Search Query:", query)
    print("==================\n")

    user_id = "me"
    all_ids: List[str] = []
    page_token = None

    page = 1
    while True:
        print(f"DEBUG: Fetching page {page}...")
        resp = (
            service.users()
            .messages()
            .list(userId=user_id, q=query, pageToken=page_token)
            .execute()
        )

        messages = resp.get("messages", [])
        print(f"DEBUG: Page {page} returned {len(messages)} messages")


        all_ids.extend(msg["id"] for msg in messages)

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    page += 1
    print(f"DEBUG: TOTAL MESSAGE IDs FOUND = {len(all_ids)}")

    return all_ids


def build_sender_summary(
    service: Resource,
    start_date: str,
    end_date: str,
    max_subjects_per_sender: int = 10,
    max_snippets_per_sender: int = 3,
) -> List[Dict[str, Any]]:
    """
    Fetch emails for the given date range, group by sender,
    and compute a rich summary per sender.

    :param service: Authenticated Gmail API service.
    :param start_date: String, e.g. '2024/01/01' (Gmail search syntax).
    :param end_date:   String, e.g. '2024/12/31'.
    :param max_subjects_per_sender: Store at most this many subjects per sender.
    :param max_snippets_per_sender: Store at most this many short snippets per sender.
    :return: List of dicts, one per sender.
    """


    print("\n==================")
    print("DEBUG: Building Sender Summary")
    print("Start Date:", start_date)
    print("End Date:", end_date)
    print("==================\n")

    query = f"after:{start_date} before:{end_date}"
    message_ids = _list_all_message_ids(service, query)

    if not message_ids:
        print("DEBUG: No message IDs returned. Ending early.")
        return []


    print("DEBUG: Fetching metadata for first 5 messages...")
    # Temporary structure: sender_email -> list of message info
    grouped = defaultdict(list)

    for idx, msg_id in enumerate(message_ids[:5]):
        print(f"DEBUG: Fetching metadata for sample msg #{idx+1}: {msg_id}")

    for msg_id in message_ids:
        msg = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=msg_id,
                format="metadata",
                metadataHeaders=["From", "Date", "Subject"],
            )
            .execute()
        )
        print(f"DEBUG: Got metadata for {msg_id}")
        print("DEBUG HEADERS:", msg.get("payload", {}).get("headers", []))

        headers = msg.get("payload", {}).get("headers", [])
        size_estimate = msg.get("sizeEstimate", 0)
        snippet = msg.get("snippet", "")  # short preview of content

        from_header = next((h["value"] for h in headers if h["name"] == "From"), "Unknown")
        date_header = next((h["value"] for h in headers if h["name"] == "Date"), None)
        subject_header = next((h["value"] for h in headers if h["name"] == "Subject"), "")

        # Extract clean email address: "Name <email@example.com>" -> "email@example.com"
        _, email_addr = parseaddr(from_header)
        sender_key = email_addr or from_header

        # Parse Date header into datetime, if possible
        dt = None
        if date_header:
            try:
                dt = date_parser.parse(date_header)
            except Exception:
                dt = None

        grouped[sender_key].append(
            {
                "id": msg_id,
                "date": dt,
                "size": size_estimate,
                "subject": subject_header,
                "snippet": snippet,
            }
        )

    summary: List[Dict[str, Any]] = []

    print("DEBUG: Grouping Complete.")
    print("DEBUG: Number of unique senders found:", len(grouped))

    for sender, items in grouped.items():
        dates = [i["date"] for i in items if i["date"] is not None]
        first_date = min(dates) if dates else None
        last_date = max(dates) if dates else None

        total_bytes = sum(i["size"] for i in items)
        total_kb = round(total_bytes / 1024, 1)

        # Collect subjects
        all_subjects = [i["subject"] for i in items if i["subject"]]
        # Pick up to max_subjects_per_sender, but also track frequency
        most_common_subjects = [
            subj for subj, _ in Counter(all_subjects).most_common(max_subjects_per_sender)
        ]
        # Also store first and last subject (by email time order)
        items_sorted_by_date = sorted(
            items,
            key=lambda x: x["date"] or date_parser.parse("1970-01-01"),
        )
        first_subject = items_sorted_by_date[0]["subject"] if items_sorted_by_date else ""
        last_subject = items_sorted_by_date[-1]["subject"] if items_sorted_by_date else ""

        # Sample snippets as "content light"
        snippets = [i["snippet"] for i in items if i["snippet"]]
        sample_snippets = snippets[:max_snippets_per_sender]

        summary.append(
            {
                "sender": sender,
                "email_count": len(items),
                "first_email": first_date.isoformat() if first_date else "",
                "last_email": last_date.isoformat() if last_date else "",
                "total_size_kb": total_kb,
                "ids": [i["id"] for i in items],
                "sample_subjects": most_common_subjects,
                "first_subject": first_subject,
                "last_subject": last_subject,
                "sample_snippets": sample_snippets,
            }
        )
        print(f"DEBUG SAMPLE SENDER: {sender} -> {len(items)} emails")

    # Sort most problematic senders first (by count)
    summary.sort(key=lambda row: row["email_count"], reverse=True)
    return summary


def delete_for_senders(
    service: Resource,
    summary: List[Dict[str, Any]],
    senders_to_delete: List[str],
) -> int:
    """
    Delete all messages for the selected senders.

    :param service: Authenticated Gmail API service.
    :param summary: Output from build_sender_summary.
    :param senders_to_delete: List of sender email strings selected in UI.
    :return: Total number of messages deleted.
    """
    user_id = "me"
    total_deleted = 0

    summary_by_sender = {row["sender"]: row for row in summary}

    for sender in senders_to_delete:
        row = summary_by_sender.get(sender)
        if not row:
            continue

        ids = list(row["ids"])
        total_deleted += len(ids)

        # Chunk to avoid hitting API limits
        chunk_size = 900
        for i in range(0, len(ids), chunk_size):
            chunk = ids[i : i + chunk_size]
            # service.users().messages().batchDelete(
            #     userId=user_id,
            #     body={"ids": chunk},
            # ).execute()

    return total_deleted
