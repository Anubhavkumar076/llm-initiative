# ai_agent.py
"""
AI layer for classifying senders into KEEP / DELETE / UNSURE.

- Supports three difficulty / cost modes:
    * easy:    Trick 4 -> metadata only
    * moderate:Trick 3 -> metadata + a few subjects
    * hard:    Trick 2 -> richer subject info

- If confidence is low, run a second "escalation" agent:
    * Takes short content previews (Gmail snippets) for that sender.
    * Asks LLM again with more context to get a higher-confidence decision.

The model returns JSON like:
{
  "decision": "delete" | "keep" | "unsure",
  "confidence": 0.85,
  "reason": "Mostly promotional newsletters.",
  "mode_used": "easy" | "moderate" | "hard" | "content_escalation"
}
"""

from __future__ import annotations

import os
from typing import Dict, Any

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(override=True)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY is not set in environment or .env file.")

client = OpenAI(api_key=OPENAI_API_KEY)

# When confidence < this threshold, we escalate to reading snippets
CONFIDENCE_THRESHOLD = 0.7


def _build_metadata_prompt(sender_row: Dict[str, Any], mode: str) -> str:
    """
    Build a textual description of the sender using metadata only
    (and optionally subject info) depending on the selected mode.

    :param sender_row: one element from build_sender_summary().
    :param mode: "easy", "moderate", or "hard".
    """
    sender = sender_row["sender"]
    count = sender_row["email_count"]
    first = sender_row["first_email"]
    last = sender_row["last_email"]
    size_kb = sender_row["total_size_kb"]
    sample_subjects = sender_row.get("sample_subjects", [])
    first_subject = sender_row.get("first_subject", "")
    last_subject = sender_row.get("last_subject", "")

    lines = [
        f"Sender email: {sender}",
        f"Total emails from this sender in the selected date range: {count}",
        f"Total storage used by these emails (KB): {size_kb}",
        f"First email date in range (ISO): {first or 'unknown'}",
        f"Last email date in range  (ISO): {last or 'unknown'}",
    ]

    if mode in ("moderate", "hard"):
        # Add some subject context
        if first_subject:
            lines.append(f"First subject (chronologically): {first_subject}")
        if last_subject:
            lines.append(f"Last subject (chronologically): {last_subject}")
        if sample_subjects:
            lines.append("Most common subjects (deduplicated):")
            for subj in sample_subjects:
                lines.append(f"- {subj}")

    if mode == "hard":
        # Slightly richer explanation
        lines.append(
            "Consider patterns in subject lines: many similar promotional or "
            "notification subjects might indicate that these are safe to bulk-delete."
        )

    return "\n".join(lines)


def _build_escalation_prompt(sender_row: Dict[str, Any], previous_result: Dict[str, Any]) -> str:
    """
    Build a prompt that includes metadata + short content snippets
    to re-evaluate a low-confidence sender.
    """
    base_prompt = _build_metadata_prompt(sender_row, mode="hard")
    snippets = sender_row.get("sample_snippets", [])

    lines = [base_prompt]
    lines.append("")
    lines.append("Short content previews (snippets) from a few emails:")
    if snippets:
        for idx, snip in enumerate(snippets, start=1):
            lines.append(f"Snippet {idx}: {snip}")
    else:
        lines.append("(No snippets available.)")

    # Include previous decision for context
    if previous_result:
        lines.append("")
        lines.append("Previous AI decision (low confidence):")
        lines.append(f"- decision: {previous_result.get('decision')}")
        lines.append(f"- confidence: {previous_result.get('confidence')}")
        lines.append(f"- reason: {previous_result.get('reason')}")

    lines.append(
        "\nNow, with these snippets, re-evaluate whether it is safe and useful "
        "to delete these emails in bulk for this sender."
    )

    return "\n".join(lines)


def _call_llm(prompt: str, mode_used: str) -> Dict[str, Any]:
    """
    Call the OpenAI model with a structured JSON response format.

    :param prompt: Text prompt describing the sender.
    :param mode_used: Label for which mode (easy/moderate/hard/content_escalation).
    :return: Parsed JSON dict.
    """
    # We force the model to return a JSON object with specific keys.
    resp = client.chat.completions.create(
        model="gpt-4o-mini",  # cheap and fast, adjust if you like
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an email cleanup assistant. "
                    "Given metadata (and sometimes snippets) about a sender, "
                    "decide whether emails from this sender can be bulk-deleted "
                    "for the selected date range.\n\n"
                    "Return a JSON object with the following keys:\n"
                    "- decision: 'delete' | 'keep' | 'unsure'\n"
                    "- confidence: a float between 0 and 1\n"
                    "- reason: short natural language explanation\n"
                ),
            },
            {"role": "user", "content": prompt},
        ],
    )

    content = resp.choices[0].message.content
    # content is already JSON due to response_format
    import json

    data = json.loads(content)

    # Enforce some safety defaults
    decision = data.get("decision", "unsure").lower()
    if decision not in ("delete", "keep", "unsure"):
        decision = "unsure"

    try:
        confidence = float(data.get("confidence", 0.0))
    except Exception:
        confidence = 0.0

    reason = data.get("reason", "No reason provided.")

    return {
        "decision": decision,
        "confidence": confidence,
        "reason": reason,
        "mode_used": mode_used,
    }


def classify_sender_with_escalation(sender_row: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """
    Main function to classify a sender with the chosen mode AND
    run escalation using content snippets if the confidence is low.

    :param sender_row: One row from build_sender_summary().
    :param mode: 'easy', 'moderate', or 'hard'.
    :return: Dict with keys:
             decision, confidence, reason, mode_used
    """
    # 1) First pass using metadata (and maybe subjects)
    metadata_prompt = _build_metadata_prompt(sender_row, mode=mode)
    result = _call_llm(metadata_prompt, mode_used=mode)

    if result["confidence"] >= CONFIDENCE_THRESHOLD:
        # High enough confidence -> trust this result
        return result

    # 2) Escalation: use content previews (snippets) for deeper analysis
    escalation_prompt = _build_escalation_prompt(sender_row, previous_result=result)
    escalated_result = _call_llm(escalation_prompt, mode_used="content_escalation")

    # If escalation is still low confidence, we keep it as is (user will see UNSURE)
    return escalated_result
