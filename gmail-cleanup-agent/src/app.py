# app.py
"""
Gradio UI for the Agentic Gmail Cleanup Tool.

Features:
- Enter date range (YYYY/MM/DD).
- Choose AI mode: Easy / Moderate / Hard.
- Scan Gmail for that period, group by sender, and run AI classification.
- See table with:
    sender, counts, size, AI decision, confidence, reason.
- Check senders to delete, then click "Delete selected".

Run:
    python app.py

Then open:
    http://127.0.0.1:7860
"""

from __future__ import annotations

import gradio as gr

from auth import get_gmail_service
from gmail_agent import build_sender_summary, delete_for_senders
from ai_agent import classify_sender_with_escalation


def scan_and_analyze(start_date: str, end_date: str, difficulty: str):
    """
    1) Build Gmail sender summary.
    2) Run AI classification per sender based on difficulty.
    3) Return:
       - table rows for display
       - preselected sender list for deletion (where AI says 'delete')
       - full summary with AI data stored in State
    """
    print("\n==================")
    print("SCAN START")
    print("Start:", start_date)
    print("End:", end_date)
    print("Mode:", difficulty)
    print("==================\n")
    start_date = start_date.strip()
    end_date = end_date.strip()

    if not start_date or not end_date:
        raise gr.Error("Please enter both start and end dates (format: YYYY/MM/DD).")

    if difficulty not in ("easy", "moderate", "hard"):
        raise gr.Error("Invalid difficulty mode. Choose easy, moderate, or hard.")

    service = get_gmail_service()

    # 1) Build Gmail summary per sender
    summary = build_sender_summary(service, start_date, end_date)

    print("DEBUG: Sender Summary Count:", len(summary))

    # 2) Run AI classification for each sender
    enhanced_summary = []
    delete_senders_default = []

    for row in summary:
        ai_result = classify_sender_with_escalation(row, mode=difficulty)
        row_with_ai = {
            **row,
            "ai_decision": ai_result["decision"],
            "ai_confidence": ai_result["confidence"],
            "ai_reason": ai_result["reason"],
            "ai_mode_used": ai_result["mode_used"],
        }
        enhanced_summary.append(row_with_ai)

        if ai_result["decision"] == "delete":
            delete_senders_default.append(row["sender"])

    # 3) Build table rows for Gradio display
    table_rows = [
        [
            row["sender"],
            row["email_count"],
            row["first_email"],
            row["last_email"],
            row["total_size_kb"],
            row["ai_decision"],
            round(row["ai_confidence"], 2),
            row["ai_mode_used"],
            row["ai_reason"],
        ]
        for row in enhanced_summary
    ]

    # Sender list for checkbox
    all_senders = [row["sender"] for row in enhanced_summary]

    return table_rows, gr.update(choices=all_senders, value=delete_senders_default), enhanced_summary


def delete_selected_senders(selected_senders, enhanced_summary_state):
    """
    Deletes all emails in the date range for the chosen senders.

    :param selected_senders: list of sender email strings chosen by the user.
    :param enhanced_summary_state: list with AI-enhanced summary rows.
    """
    if not selected_senders:
        return "⚠️ No senders selected for deletion."

    if not enhanced_summary_state:
        return "⚠️ No summary available. Please run Scan & Analyze first."

    # Extract original summary shape for delete_for_senders()
    summary_for_delete = [
        {
            "sender": row["sender"],
            "ids": row["ids"],
        }
        for row in enhanced_summary_state
    ]

    # Build a lookup: sender -> ids
    from collections import defaultdict

    combined = defaultdict(list)
    for row in summary_for_delete:
        combined[row["sender"]].extend(row["ids"])

    # Convert back into list for delete_for_senders()
    compact_summary = [
        {"sender": sender, "ids": ids}
        for sender, ids in combined.items()
    ]

    service = get_gmail_service()
    total_deleted = delete_for_senders(service, compact_summary, selected_senders)

    return f"✅ Deleted approximately {total_deleted} message(s) from {len(selected_senders)} sender(s)."


# ===== Gradio UI Definition =====

with gr.Blocks() as demo:
    gr.Markdown(
        "# 📬 Agentic Gmail Cleanup\n"
        "AI-assisted Gmail cleaner with Easy / Moderate / Hard modes.\n"
        "- **Easy**: metadata only (cheapest)\n"
        "- **Moderate**: metadata + some subject lines\n"
        "- **Hard**: richer subject patterns + escalation to content snippets on low confidence\n"
    )

    with gr.Row():
        start_date = gr.Textbox(
            label="Start date (YYYY/MM/DD)",
            placeholder="2024/01/01",
        )
        end_date = gr.Textbox(
            label="End date (YYYY/MM/DD)",
            placeholder="2024/12/31",
        )

    difficulty = gr.Radio(
        choices=["easy", "moderate", "hard"],
        value="easy",
        label="AI difficulty / cost level",
        info=(
            "easy -> metadata only, cheapest\n"
            "moderate -> add some subjects\n"
            "hard -> richer subject info, best quality"
        ),
    )

    scan_button = gr.Button("🔍 Scan & Analyze")

    summary_table = gr.Dataframe(
        headers=[
            "Sender",
            "Email count",
            "First email",
            "Last email",
            "Total size (KB)",
            "AI decision",
            "Confidence",
            "Mode used",
            "AI reason",
        ],
        interactive=False,
        wrap=True,
        label="Sender Summary (with AI suggestions)",
    )

    senders_checkbox = gr.CheckboxGroup(
        label=(
            "Senders to delete (preselected where AI recommends DELETE). "
            "You can adjust before submitting."
        ),
        choices=[],
        value=[],
    )

    delete_button = gr.Button("🗑️ Delete selected senders")
    status_box = gr.Markdown()

    # Internal state so we can reuse the summary on delete
    enhanced_summary_state = gr.State([])

    # Wiring
    scan_button.click(
        fn=scan_and_analyze,
        inputs=[start_date, end_date, difficulty],
        outputs=[summary_table, senders_checkbox, enhanced_summary_state],
    )

    delete_button.click(
        fn=delete_selected_senders,
        inputs=[senders_checkbox, enhanced_summary_state],
        outputs=status_box,
    )

if __name__ == "__main__":
    demo.launch()
