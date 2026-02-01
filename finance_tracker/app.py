import gradio as gr
import gspread
import pandas as pd
import matplotlib.pyplot as plt
from oauth2client.service_account import ServiceAccountCredentials
from datetime import date
from pyngrok import ngrok

# -----------------------------
# NGROK SETUP
# -----------------------------
# PORT = 7860
# public_url = ngrok.connect(PORT).public_url
# print(f"🌍 Public URL: {public_url}")

# -----------------------------
# GOOGLE SHEET SETUP
# -----------------------------
SHEET_NAME = "MonthlyFinanceTracker"

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/drive"
]

creds = ServiceAccountCredentials.from_json_keyfile_name(
    "finance_tracker/credentials.json", scope
)
client = gspread.authorize(creds)
sheet = client.open(SHEET_NAME).sheet1


# -----------------------------
# DATA HELPERS
# -----------------------------
def add_entry(d, t, amount, category, nature, reason, notes):
    d = pd.to_datetime(d, errors="coerce")
    if pd.isna(d):
        return "❌ Invalid date format. Use YYYY-MM-DD"
    year = d.year
    month = d.strftime("%B")
    week = f"Week-{d.week}"

    sheet.append_row([
        year,
        month,
        week,
        str(d.date()),
        t,
        float(amount),
        category,
        nature,
        reason,
        notes
    ])
    return "✅ Entry saved successfully"


def load_data():
    return pd.DataFrame(sheet.get_all_records())


def filter_data(year=None, month=None, week=None):
    df = load_data()
    if year:
        df = df[df["Year"] == year]
    if month:
        df = df[df["Month"] == month]
    if week:
        df = df[df["Week"] == week]
    return df


def summary_metrics(df):
    if df.empty:
        return {}, None

    income = df[df["Type"] == "Income"]["Amount"].sum()
    exp = df[df["Type"] == "Expense"]

    total = exp["Amount"].sum()
    wasted = exp[exp["Nature"] == "Wastage"]["Amount"].sum()
    invest = exp[exp["Nature"] == "Investment"]["Amount"].sum()

    summary = {
        "Income (₹)": income,
        "Expense (₹)": total,
        "Savings (₹)": income - total,
        "Investment %": round((invest / income) * 100, 2) if income else 0,
        "Wastage %": round((wasted / income) * 100, 2) if income else 0,
        "Utilised %": round((total / income) * 100, 2) if income else 0
    }

    if summary["Wastage %"] > 30:
        summary["⚠ Warning"] = "High wastage detected!"

    return summary, exp


def expense_chart(exp_df):
    colors = {
        "Investment": "green",
        "Normal": "lightgrey",
        "Wastage": "red"
    }

    grouped = exp_df.groupby("Nature")["Amount"].sum()

    plt.figure(figsize=(5,5))
    plt.pie(
        grouped,
        labels=grouped.index,
        colors=[colors[x] for x in grouped.index],
        autopct="%1.1f%%"
    )
    plt.title("Expense Distribution")
    return plt


def highlight_reasons(df):
    hot = (
        df[df["Nature"] == "Wastage"]
        .groupby("Reason")["Amount"]
        .sum()
        .sort_values(ascending=False)
        .head(5)
    )

    return hot.reset_index().rename(
        columns={"Reason": "High Wastage Reason", "Amount": "Amount (₹)"}
    )


# -----------------------------
# GRADIO UI
# -----------------------------
with gr.Blocks(title="Hierarchical Finance Manager") as app:

    gr.Markdown(
        """
        ## 💰 Hierarchical Finance Manager  
        **Year → Month → Week → Day**  
        🟢 Investment | ⚪ Normal | 🔴 Wastage
        """
    )

    # ---------------- ADD ENTRY ----------------
    with gr.Tab("➕ Add Entry"):
        d = gr.Textbox(label="Date (YYYY-MM-DD)", value=str(date.today()))
        t = gr.Radio(["Income", "Expense"], value="Expense")
        amount = gr.Number(label="Amount (₹)")
        category = gr.Textbox(label="Category")
        nature = gr.Radio(["Investment", "Normal", "Wastage"], value="Normal")
        reason = gr.Textbox(label="Reason (highlighted)")
        notes = gr.Textbox(label="Notes", lines=2)
        btn = gr.Button("Save")
        msg = gr.Textbox(interactive=False)

        btn.click(
            add_entry,
            inputs=[d, t, amount, category, nature, reason, notes],
            outputs=msg
        )

    # ---------------- ANALYSIS ----------------
    with gr.Tab("📊 Analysis (Drill Down)"):

        year = gr.Number(label="Year (e.g. 2026)", precision=0)
        month = gr.Dropdown(
            ["January","February","March","April","May","June",
             "July","August","September","October","November","December"],
            label="Month", value=None
        )
        week = gr.Textbox(label="Week (Week-1, Week-2...)")

        run = gr.Button("Analyze")
        summary = gr.JSON()
        chart = gr.Plot()
        reason_table = gr.Dataframe()

        def analyze(y, m, w):
            df = filter_data(y, m, w)
            s, exp = summary_metrics(df)
            c = expense_chart(exp) if exp is not None else None
            r = highlight_reasons(exp) if exp is not None else None
            return s, c, r

        run.click(analyze, inputs=[year, month, week],
                  outputs=[summary, chart, reason_table])

    # ---------------- RAW DATA ----------------
    with gr.Tab("📋 All Records"):
        load = gr.Button("Load Data")
        table = gr.Dataframe()
        load.click(load_data, outputs=table)


# app.launch(server_name="0.0.0.0", server_port=PORT)

if __name__ == "__main__":
    app.launch()
