"""
Medical Shop - Gradio Offline App (Enhanced)
File: medical_shop_gradio.py

Enhancements in this version:
- Uses a local SQLite database (data/medshop.db) instead of CSV for robust queries.
- Import utility: upload the Hugging Face CSV (or any CSV with required columns) to bulk-populate All Stocks.
- Purchases UI improved: editable DataFrame for multiple line-items (name, qty, unit_price).
- Backup/Restore: export the SQLite DB file and restore (upload .db to replace local DB).
- All previous business rules retained (unique medicine names, in-stock price gap rule, paid vs total check).

Quick start:
1. Place this file somewhere on the machine that will run the shop (offline machine).
2. Install deps: pip install gradio pandas reportlab
3. Run: python medical_shop_gradio.py
4. Use the app locally. You can import your Hugging Face CSV via the "Import CSV to All Stocks" control.

Notes:
- The import expects columns: name, composition, uses, side_effects. If CSV has other names, map them manually.
- Images are omitted by design.

"""

import os
import sqlite3
import json
import math
from datetime import datetime
from io import BytesIO

import pandas as pd
import gradio as gr
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

# ----- Paths -----
DATA_DIR = "data"
DB_PATH = os.path.join(DATA_DIR, "medshop.db")
INVOICES_DIR = os.path.join(DATA_DIR, "invoices")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(INVOICES_DIR, exist_ok=True)

# ----- DB helpers -----

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS all_stocks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE COLLATE NOCASE,
        composition TEXT,
        uses TEXT,
        side_effects TEXT,
        created_at TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS in_stocks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        quantity REAL,
        cost_price REAL,
        selling_price REAL,
        entry_date TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        shop_name TEXT,
        items_json TEXT,
        discount REAL,
        total_amount REAL,
        paid_amount REAL,
        purchase_date TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        phone TEXT,
        address TEXT,
        medicines TEXT,
        date TEXT,
        total_amount REAL,
        discounted_price REAL,
        amount_paid REAL
    )
    """)
    conn.commit()
    conn.close()

init_db()

# ----- Convenience converting DB to DataFrame -----

def df_from_query(query, params=()):
    conn = get_conn()
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()
    return df

# ----- All Stocks -----

def add_all_stock(name, composition, uses, side_effects):
    name = (name or '').strip()
    if not name:
        return False, 'Name is required'
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute('INSERT INTO all_stocks (name, composition, uses, side_effects, created_at) VALUES (?, ?, ?, ?, ?)',
                    (name, composition or '', uses or '', side_effects or '', datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return False, 'Medicine with this name already exists in All Stocks'
    conn.close()
    return True, 'Added successfully'

def import_csv_to_all_stocks(fileobj, mapping=None):
    # fileobj: file-like object from gr.File
    # mapping: optional dict to map columns
    try:
        df = pd.read_csv(fileobj)
    except Exception as e:
        return False, f'Failed to read CSV: {e}'
    # required columns: name, composition, uses, side_effects
    cols = {c.lower(): c for c in df.columns}
    def col_for(key):
        if mapping and key in mapping:
            return mapping[key]
        for k, orig in cols.items():
            if key == k:
                return orig
        return None
    name_col = col_for('name')
    if not name_col:
        return False, 'CSV must have a name column (case-insensitive)'
    comp_col = col_for('composition')
    uses_col = col_for('uses')
    side_col = col_for('side_effects')
    conn = get_conn()
    cur = conn.cursor()
    added = 0
    skipped = 0
    for _, row in df.iterrows():
        n = str(row.get(name_col, '')).strip()
        if not n:
            skipped += 1
            continue
        c = str(row.get(comp_col, '')).strip() if comp_col else ''
        u = str(row.get(uses_col, '')).strip() if uses_col else ''
        s = str(row.get(side_col, '')).strip() if side_col else ''
        try:
            cur.execute('INSERT INTO all_stocks (name, composition, uses, side_effects, created_at) VALUES (?, ?, ?, ?, ?)',
                        (n, c, u, s, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
            added += 1
        except sqlite3.IntegrityError:
            skipped += 1
    conn.commit()
    conn.close()
    return True, f'Import complete. Added {added}, skipped {skipped} (duplicates or empty names)'

# ----- In Stocks -----

def add_in_stock(name, quantity, cost_price, selling_price, entry_date=None):
    name = (name or '').strip()
    if not name:
        return False, 'Name is required'
    try:
        quantity = float(quantity)
        cost_price = float(cost_price)
        selling_price = float(selling_price)
    except Exception:
        return False, 'Quantity, cost price and selling price must be numeric'
    if quantity <= 0:
        return False, 'Quantity must be greater than 0'
    # check exists in all_stocks
    df = df_from_query('SELECT * FROM all_stocks WHERE LOWER(name)=LOWER(?)', (name,))
    if df.empty:
        return False, 'Medicine must exist in All Stocks. Add it first.'
    # business rule: cannot add new stock at higher cost if existing positive qty stock with lower cost exists
    inst = df_from_query('SELECT * FROM in_stocks WHERE LOWER(name)=LOWER(?) AND quantity>0', (name,))
    if not inst.empty:
        min_existing_cost = inst['cost_price'].min()
        if cost_price > min_existing_cost:
            return False, f'Cannot add new stock at higher cost ({cost_price}) while older stock at lower cost ({min_existing_cost}) still exists.'
    ed = entry_date
    try:
        if entry_date:
            # validate
            ed = pd.to_datetime(entry_date).strftime('%Y-%m-%d')
        else:
            ed = datetime.now().strftime('%Y-%m-%d')
    except Exception:
        ed = datetime.now().strftime('%Y-%m-%d')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute('INSERT INTO in_stocks (name, quantity, cost_price, selling_price, entry_date) VALUES (?, ?, ?, ?, ?)',
                (name, quantity, cost_price, selling_price, ed))
    conn.commit()
    conn.close()
    return True, 'In-stock entry added'

# ----- Purchases -----

def add_purchase(shop_name, items_list, discount, paid_amount, purchase_date=None):
    shop_name = (shop_name or '').strip()
    if not shop_name:
        return False, 'Shop name required'
    if not items_list or len(items_list) == 0:
        return False, 'At least one medicine required'
    try:
        discount = float(discount or 0)
        paid_amount = float(paid_amount or 0)
    except Exception:
        return False, 'Discount and paid amount must be numeric'
    total_amount = sum([float(x['qty']) * float(x['unit_price']) for x in items_list])
    total_after_discount = total_amount - discount
    if paid_amount > total_after_discount + 1e-6:
        return False, 'Paid amount cannot be greater than total after discount'
    pdstr = purchase_date
    try:
        if purchase_date:
            pdstr = pd.to_datetime(purchase_date).strftime('%Y-%m-%d')
        else:
            pdstr = datetime.now().strftime('%Y-%m-%d')
    except Exception:
        pdstr = datetime.now().strftime('%Y-%m-%d')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute('INSERT INTO purchases (shop_name, items_json, discount, total_amount, paid_amount, purchase_date) VALUES (?, ?, ?, ?, ?, ?)',
                (shop_name, json.dumps(items_list), discount, total_after_discount, paid_amount, pdstr))
    conn.commit()
    conn.close()
    return True, 'Purchase saved'

# ----- Customers -----

def add_customer(name, phone, address, medicines_str, date_str, total_amount, discounted_price, amount_paid):
    name = (name or '').strip()
    if not name:
        return False, 'Customer name required'
    try:
        total_amount = float(total_amount or 0)
        discounted_price = float(discounted_price or 0)
        amount_paid = float(amount_paid or 0)
    except Exception:
        return False, 'Amount fields must be numeric'
    if amount_paid > discounted_price + 1e-6:
        return False, 'Paid amount cannot be greater than discounted price'
    try:
        date = pd.to_datetime(date_str).strftime('%Y-%m-%d')
    except Exception:
        date = datetime.now().strftime('%Y-%m-%d')
    conn = get_conn()
    cur = conn.cursor()
    cur.execute('INSERT INTO customers (name, phone, address, medicines, date, total_amount, discounted_price, amount_paid) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (name, phone or '', address or '', medicines_str or '', date, total_amount, discounted_price, amount_paid))
    conn.commit()
    cid = cur.lastrowid
    conn.close()
    return True, cid

# ----- Invoice PDF -----

def generate_invoice_pdf_from_customer_row(customer_row):
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    x = 50
    y = height - 50
    c.setFont('Helvetica-Bold', 14)
    c.drawString(x, y, 'Medical Shop Invoice')
    c.setFont('Helvetica', 10)
    y -= 30
    c.drawString(x, y, f"Date: {customer_row.get('date')}")
    y -= 20
    c.drawString(x, y, f"Customer: {customer_row.get('name')} | Phone: {customer_row.get('phone')}")
    y -= 20
    c.drawString(x, y, f"Address: {customer_row.get('address')}")
    y -= 30
    c.drawString(x, y, 'Items:')
    y -= 15
    c.setFont('Helvetica', 9)
    medicines = customer_row.get('medicines', '')
    lines = medicines.split(',') if medicines else []
    c.drawString(x, y, 'Name | Price')
    y -= 15
    for line in lines:
        if ':' in line:
            nm, pr = line.split(':', 1)
        else:
            nm, pr = line, ''
        c.drawString(x, y, f"{nm.strip()} | {pr.strip()}")
        y -= 12
        if y < 80:
            c.showPage(); y = height - 50
    y -= 10
    c.drawString(x, y, f"Total: {customer_row.get('total_amount')}")
    y -= 15
    c.drawString(x, y, f"Discounted: {customer_row.get('discounted_price')}")
    y -= 15
    c.drawString(x, y, f"Paid: {customer_row.get('amount_paid')}")
    c.showPage()
    c.save()
    buffer.seek(0)
    filename = f"invoice_{customer_row.get('id') or int(datetime.now().timestamp())}.pdf"
    filepath = os.path.join(INVOICES_DIR, filename)
    with open(filepath, 'wb') as f:
        f.write(buffer.read())
    return filepath

# ----- Views / formatters -----

def get_all_stocks_df(search_query=''):
    q = 'SELECT name, composition, uses, side_effects, created_at FROM all_stocks'
    if search_query:
        q += " WHERE LOWER(name) LIKE '%' || ? || '%' OR LOWER(composition) LIKE '%' || ? || '%' OR LOWER(uses) LIKE '%' || ? || '%' OR LOWER(side_effects) LIKE '%' || ? || '%'"
        df = df_from_query(q, (search_query.lower(), search_query.lower(), search_query.lower(), search_query.lower()))
    else:
        df = df_from_query(q)
    return df


def get_in_stocks_df(search_query='', sort_by_qty=False):
    q = 'SELECT id, name, quantity, cost_price, selling_price, entry_date FROM in_stocks WHERE quantity>0'
    if search_query:
        q += ' AND LOWER(name) LIKE '%' || ? || '%' '
        df = df_from_query(q, (search_query.lower(),))
    else:
        df = df_from_query(q)
    if df.empty:
        return df
    df['margin'] = df['selling_price'] - df['cost_price']
    if sort_by_qty:
        df = df.sort_values(by='quantity', ascending=False)
    return df[['name', 'quantity', 'cost_price', 'selling_price', 'margin', 'entry_date']]


def get_purchases_view(filter_shop='', date_from=None, date_to=None, sort_by_amount=False):
    q = 'SELECT id, shop_name, items_json, discount, total_amount, paid_amount, purchase_date FROM purchases WHERE 1=1'
    params = []
    if filter_shop:
        q += ' AND LOWER(shop_name) LIKE ?'
        params.append(f"%{filter_shop.lower()}%")
    if date_from:
        q += ' AND DATE(purchase_date) >= DATE(?)'
        params.append(date_from)
    if date_to:
        q += ' AND DATE(purchase_date) <= DATE(?)'
        params.append(date_to)
    if sort_by_amount:
        q += ' ORDER BY total_amount DESC'
    df = df_from_query(q, tuple(params))
    if df.empty:
        return df
    df['items_preview'] = df['items_json'].apply(lambda x: ', '.join([f"{it['name']}({it['qty']})" for it in json.loads(x)]) if x else '')
    return df[['shop_name', 'items_preview', 'discount', 'total_amount', 'paid_amount', 'purchase_date']]


def get_customers_view(search_query=''):
    q = 'SELECT id, name, phone, address, medicines, date, total_amount, discounted_price, amount_paid FROM customers WHERE 1=1'
    params = []
    if search_query:
        q += ' AND (LOWER(name) LIKE '%' || ? || '%' OR LOWER(phone) LIKE '%' || ? || '%' OR LOWER(medicines) LIKE '%' || ? || '%')'
        params.extend([search_query.lower(), search_query.lower(), search_query.lower()])
    df = df_from_query(q, tuple(params)) if params else df_from_query(q)
    return df[['name', 'address', 'medicines', 'date', 'total_amount', 'discounted_price', 'amount_paid']]

# ----- Backup / Restore -----

def export_db_file():
    # returns path to DB for download
    if not os.path.exists(DB_PATH):
        return None
    return DB_PATH


def restore_db_file(fileobj):
    # fileobj is a NamedString → fileobj.name is actual path
    try:
        # Read uploaded file via temp path
        with open(fileobj.name, "rb") as src:
            data = src.read()

        # Backup old DB
        if os.path.exists(DB_PATH):
            with open(DB_PATH + ".bak", "wb") as backup:
                with open(DB_PATH, "rb") as old:
                    backup.write(old.read())

        # Write new DB
        with open(DB_PATH, "wb") as dst:
            dst.write(data)

        init_db()
        return True, "Database restored successfully"

    except Exception as e:
        return False, f"Restore failed: {e}"

# ----- Gradio UI -----

def build_ui():
    with gr.Blocks() as demo:
        gr.Markdown('# Medical Shop - Offline Gradio App (Enhanced)')
        with gr.Tabs():
            with gr.TabItem('All Stocks'):
                with gr.Row():
                    search_all = gr.Textbox(label='Search All Stocks')
                    btn_refresh_all = gr.Button('Refresh')
                with gr.Row():
                    all_table = gr.Dataframe(value=get_all_stocks_df(), headers=['name','composition','uses','side_effects','created_at'], interactive=False, label='All Medicines')
                    with gr.Column():
                        gr.Markdown('### Add Medicine to All Stocks')
                        in_name = gr.Textbox(label='Name')
                        in_comp = gr.Textbox(label='Composition')
                        in_uses = gr.Textbox(label='Uses')
                        in_side = gr.Textbox(label='Side Effects')
                        btn_add_all = gr.Button('Add to All Stocks')
                        add_all_out = gr.Textbox(label='Status', interactive=False)
                        gr.Markdown('### Import CSV to All Stocks')
                        csv_file = gr.File(label='Upload CSV (columns: name, composition, uses, side_effects)')
                        btn_import = gr.Button('Import CSV')
                        import_status = gr.Textbox(label='Import Status', interactive=False)

                def on_add_all(name, comp, uses, side):
                    ok, msg = add_all_stock(name, comp, uses, side)
                    return msg, get_all_stocks_df()

                def on_import(file):
                    if not file:
                        return 'No file provided', get_all_stocks_df()
                    ok, msg = import_csv_to_all_stocks(file)   # ← pass file path directly
                    return msg, get_all_stocks_df()

                btn_add_all.click(on_add_all, inputs=[in_name, in_comp, in_uses, in_side], outputs=[add_all_out, all_table])
                btn_refresh_all.click(lambda q: get_all_stocks_df(q), inputs=[search_all], outputs=[all_table])
                btn_import.click(on_import, inputs=[csv_file], outputs=[import_status, all_table])

            with gr.TabItem('In Stocks'):
                with gr.Row():
                    search_in = gr.Textbox(label='Search In Stocks')
                    sort_qty = gr.Checkbox(label='Sort by Quantity Desc', value=False)
                    btn_refresh_in = gr.Button('Refresh')
                in_table = gr.Dataframe(value=get_in_stocks_df(), headers=['name','quantity','cost_price','selling_price','margin','entry_date'], interactive=False, label='In Stocks')
                with gr.Column():
                    gr.Markdown('### Add In Stock Entry')
                    add_name = gr.Textbox(label='Medicine Name (must exist in All Stocks)')
                    add_qty = gr.Number(label='Quantity', value=1)
                    add_cost = gr.Number(label='Cost Price')
                    add_sell = gr.Number(label='Selling Price')
                    add_date = gr.Textbox(label='Entry Date (YYYY-MM-DD) - optional')
                    add_in_btn = gr.Button('Add to In Stocks')
                    add_in_status = gr.Textbox(label='Status', interactive=False)

                def on_add_in(name, qty, cost, sell, edate):
                    ok, msg = add_in_stock(name, qty, cost, sell, edate)
                    return msg, get_in_stocks_df()

                add_in_btn.click(on_add_in, inputs=[add_name, add_qty, add_cost, add_sell, add_date], outputs=[add_in_status, in_table])
                btn_refresh_in.click(lambda q, s: get_in_stocks_df(q, s), inputs=[search_in, sort_qty], outputs=[in_table])

            with gr.TabItem('Purchases / Shops'):
                with gr.Row():
                    shop_search = gr.Textbox(label='Filter by Shop Name')
                    date_from = gr.Textbox(label='Date From (YYYY-MM-DD)')
                    date_to = gr.Textbox(label='Date To (YYYY-MM-DD)')
                    sort_amount = gr.Checkbox(label='Sort by Amount Desc')
                    purchase_table = gr.Dataframe(value=get_purchases_view(), headers=['shop_name','items_preview','discount','total_amount','paid_amount','purchase_date'], interactive=False)
                with gr.Column():
                    gr.Markdown('### Create Purchase Record (Add multiple items below)')
                    shop_name = gr.Textbox(label='Shop Name')
                    # Use editable dataframe for items: columns name, qty, unit_price
                    items_df = gr.Dataframe(headers=['name','qty','unit_price'], value=pd.DataFrame(columns=['name','qty','unit_price']), interactive=True, label='Items (editable)')
                    discount = gr.Number(label='Discount (flat)', value=0)
                    paid = gr.Number(label='Paid Amount', value=0)
                    purchase_date = gr.Textbox(label='Purchase Date (YYYY-MM-DD)')
                    add_purchase_btn = gr.Button('Add Purchase')
                    purchase_status = gr.Textbox(label='Status', interactive=False)

                def on_add_purchase(sname, items_table, disc, paid_amount, pdate):
                    # items_table is a list of lists or dataframe-like
                    try:
                        df_items = pd.DataFrame(items_table, columns=['name','qty','unit_price'])
                    except Exception:
                        return 'Invalid items format', get_purchases_view()
                    # drop rows missing name
                    df_items = df_items[df_items['name'].notna() & (df_items['name'].astype(str).str.strip() != '')]
                    items = []
                    for _, r in df_items.iterrows():
                        try:
                            items.append({'name': str(r['name']).strip(), 'qty': float(r['qty']), 'unit_price': float(r['unit_price'])})
                        except Exception:
                            return 'Invalid qty/unit_price in items', get_purchases_view()
                    ok, msg = add_purchase(sname, items, disc, paid_amount, pdate)
                    return msg, get_purchases_view()

                add_purchase_btn.click(on_add_purchase, inputs=[shop_name, items_df, discount, paid, purchase_date], outputs=[purchase_status, purchase_table])
                gr.Button('Refresh Purchases').click(lambda f, df, dt, s: get_purchases_view(f, df, dt, s), inputs=[shop_search, date_from, date_to, sort_amount], outputs=[purchase_table])

            with gr.TabItem('Customers'):
                with gr.Row():
                    cust_search = gr.Textbox(label='Search Customers')
                    cust_table = gr.Dataframe(value=get_customers_view(), headers=['name','address','medicines','date','total_amount','discounted_price','amount_paid'], interactive=False)
                with gr.Column():
                    gr.Markdown('### Add Customer Transaction')
                    c_name = gr.Textbox(label='Customer Name')
                    c_phone = gr.Textbox(label='Phone')
                    c_address = gr.Textbox(label='Address')
                    c_medicines = gr.Textbox(label='Medicines (comma separated. Optionally name:price)')
                    c_date = gr.Textbox(label='Date (YYYY-MM-DD)')
                    c_total = gr.Number(label='Total Amount')
                    c_discounted = gr.Number(label='Discounted Price')
                    c_paid = gr.Number(label='Amount Paid')
                    c_add_btn = gr.Button('Add Customer Record + Generate Invoice PDF')
                    c_status = gr.Textbox(label='Status', interactive=False)

                def on_add_customer(name, phone, addr, meds, date, total, disc, paid):
                    ok, result = add_customer(name, phone, addr, meds, date, total, disc, paid)
                    if not ok:
                        return result, get_customers_view()
                    # fetch inserted
                    conn = get_conn()
                    cur = conn.cursor()
                    cur.execute('SELECT * FROM customers ORDER BY id DESC LIMIT 1')
                    row = dict(cur.fetchone())
                    conn.close()
                    path = generate_invoice_pdf_from_customer_row(row)
                    return f'Saved. Invoice: {path}', get_customers_view()

                c_add_btn.click(on_add_customer, inputs=[c_name, c_phone, c_address, c_medicines, c_date, c_total, c_discounted, c_paid], outputs=[c_status, cust_table])
                gr.Button('Refresh Customers').click(lambda q: get_customers_view(q), inputs=[cust_search], outputs=[cust_table])

            with gr.TabItem('New Customer / Quick Invoice'):
                gr.Markdown('### Quick Sale (Create invoice for a new customer)')
                nc_name = gr.Textbox(label='Name')
                nc_phone = gr.Textbox(label='Phone')
                nc_address = gr.Textbox(label='Address')
                # Replace textbox with editable DataFrame for line items
                nc_items_df = gr.Dataframe(headers=['name','qty','unit_price'], value=pd.DataFrame(columns=['name','qty','unit_price']), interactive=True, label='Items (editable)')
                nc_discount_pct = gr.Number(label='Discount %', value=0)
                nc_sgst = gr.Number(label='SGST %', value=0)
                nc_cgst = gr.Number(label='CGST %', value=0)
                nc_generate_btn = gr.Button('Generate Invoice PDF')
                nc_status = gr.Textbox(label='Status', interactive=False)

                def on_quick_invoice(name, phone, addr, items_table, disc_pct, sgst_pct, cgst_pct):
                    try:
                        df_items = pd.DataFrame(items_table, columns=['name','qty','unit_price'])
                    except Exception:
                        return 'Invalid items format'
                    df_items = df_items[df_items['name'].notna() & (df_items['name'].astype(str).str.strip() != '')]
                    items = []
                    total = 0
                    for _, r in df_items.iterrows():
                        nm = str(r['name']).strip()
                        qty = float(r['qty'])
                        up = float(r['unit_price'])
                        line_total = qty * up
                        items.append({'name': nm, 'qty': qty, 'unit_price': up, 'line_total': line_total})
                        total += line_total
                    disc_amount = total * (float(disc_pct or 0) / 100.0)
                    total_after_disc = total - disc_amount
                    sgst_amt = total_after_disc * (float(sgst_pct or 0) / 100.0)
                    cgst_amt = total_after_disc * (float(cgst_pct or 0) / 100.0)
                    final = total_after_disc + sgst_amt + cgst_amt
                    warnings = []
                    inst = df_from_query('SELECT name, cost_price FROM in_stocks WHERE quantity>0')
                    for it in items:
                        matches = inst[inst['name'].str.lower() == it['name'].lower()]
                        if not matches.empty:
                            min_cost = matches['cost_price'].min()
                            if min_cost > it['unit_price']:
                                warnings.append(f'Cost price ({min_cost}) > unit price for {it["name"]}')
                    meds_str = ','.join([f"{it['name']}:{it['line_total']}" for it in items])
                    ok, cid = add_customer(name, phone, addr, meds_str, datetime.now().strftime('%Y-%m-%d'), total, final, final)
                    if not ok:
                        return cid
                    conn = get_conn()
                    cur = conn.cursor()
                    cur.execute('SELECT * FROM customers WHERE id=?', (cid,))
                    row = dict(cur.fetchone())
                    conn.close()
                    path = generate_invoice_pdf_from_customer_row(row)
                    status = f'Invoice generated: {path}'
                    if warnings:
                        status += ' | WARNINGS: ' + '; '.join(warnings)
                    return status

                nc_generate_btn.click(on_quick_invoice, inputs=[nc_name, nc_phone, nc_address, nc_items_df, nc_discount_pct, nc_sgst, nc_cgst], outputs=[nc_status])

            with gr.TabItem('Backup / Restore'):
                gr.Markdown('Export the local SQLite database (medshop.db) or restore by uploading a db file.')
                export_btn = gr.File(value=export_db_file(), label='Download DB (medshop.db)')
                restore_file = gr.File(label='Upload DB file to restore')
                restore_btn = gr.Button('Restore DB')
                restore_status = gr.Textbox(label='Restore Status', interactive=False)

                def on_restore(file):
                    if not file:
                        return 'No file provided'
                    ok, msg = restore_db_file(file)
                    return msg

                restore_btn.click(on_restore, inputs=[restore_file], outputs=[restore_status])

        return demo

    return demo

if __name__ == '__main__':
    demo = build_ui()
    demo.launch(share=False, server_name='127.0.0.1', server_port=7860)
