#!/usr/bin/env python3
"""Local-only academic reference app. No external packages or network services."""

import argparse
import html
import re
import secrets
import sqlite3
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import core

TOKEN = secrets.token_urlsafe(32)
DB = None
PORT = 8765

STATUS_LABELS = {
    "OPEN": "Open",
    "IN_PROGRESS": "In Progress",
    "WAITING_FOR_PARTS": "Waiting for Parts",
    "READY_FOR_PICKUP": "Ready for Pickup",
    "COMPLETED": "Completed",
    "CANCELLED": "Cancelled",
}

# Statuses where the order is still being worked on (not invoiced yet).
WORKING = ("OPEN", "IN_PROGRESS", "WAITING_FOR_PARTS")

# One-line hint shown on an order for each status, so the demo always shows what comes next.
NEXT_STEP = {
    "OPEN": "Record the diagnosis and who approved the work. Saving it starts the job.",
    "IN_PROGRESS": "Add labor and parts. Mark waiting for parts if something is on order. Issue the invoice when the work is done.",
    "WAITING_FOR_PARTS": "Work is paused until the part arrives. Click Parts arrived to resume.",
    "READY_FOR_PICKUP": "The invoice is issued and the order is locked. Record the full payment when the customer picks up.",
    "COMPLETED": "Paid in full. This order is closed.",
    "CANCELLED": "This order was cancelled before billing. Issued parts went back to stock.",
}

# Confirmation shown after a successful form submit (?done=...).
DONE = {
    "save": "Saved.",
    "open": "Repair order created.",
    "authorize": "Diagnosis and approval saved.",
    "waiting_for_parts": "Marked waiting for parts.",
    "in_progress": "Parts arrived. Work resumed.",
    "labor": "Labor added.",
    "part": "Parts issued from stock.",
    "remove": "Line removed.",
    "finalize": "Invoice issued. The order is ready for pickup.",
    "pay": "Payment recorded. The order is completed.",
    "cancel": "Order cancelled. Issued parts were returned to stock.",
    "stock": "Stock movement recorded.",
}

HEADINGS = {
    "order_id": "order",
    "invoice_id": "invoice",
    "payment_id": "payment",
    "bill_to": "bill to",
    "vin": "VIN",
    "license_plate": "plate",
    "model_year": "year",
    "opened_at": "opened",
    "issued_at": "issued",
    "paid_at": "paid",
    "approved_at": "approved",
    "customer_label": "customer",
    "vehicle_label": "vehicle",
    "line": "#",
    "on_hand": "on hand",
    "reorder_level": "reorder at",
}

TIMESTAMP = re.compile(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\dZ$")


def esc(v):
    return html.escape(str(v), quote=True)


def money(c):
    return f"${c / 100:,.2f}"


def when(v):
    m = TIMESTAMP.match(str(v or ""))
    return f"{m[1]} {m[2]} UTC" if m else (v or "—")


def pill(status):
    return f'<span class="pill s-{esc(status.lower())}">{esc(STATUS_LABELS.get(status, status))}</span>'


def field(label, name, value="", kind="text", required=True):
    return f'<label>{esc(label)}<input name="{esc(name)}" type="{kind}" value="{esc(value)}" {"required" if required else ""}></label>'


def select(label, name, options, value=None):
    return (
        f'<label>{esc(label)}<select name="{name}">'
        + "".join(
            f'<option value="{esc(k)}" {"selected" if str(k) == str(value) else ""}>{esc(v)}</option>'
            for k, v in options
        )
        + "</select></label>"
    )


def hidden(name, value):
    return f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'


def form(action, body, button="Save", extra=None, style=""):
    cls = f' class="{style}"' if style else ""
    return (
        '<form method="post" action="/">'
        + hidden("csrf", TOKEN)
        + hidden("action", action)
        + "".join(hidden(k, v) for k, v in (extra or {}).items())
        + body
        + f"<button{cls}>{esc(button)}</button></form>"
    )


def is_num(k):
    return k.endswith("_cents") or k in ("hours_hundredths", "quantity", "on_hand", "reorder_level", "odometer")


def heading(k):
    return HEADINGS.get(k) or k.replace("_cents", " ($)").replace("hours_hundredths", "hours").replace("_", " ")


def cell(k, v):
    if v is None or v == "":
        return '<td class="muted">—</td>'
    if k.endswith("_cents"):
        return f'<td class="num">{esc(money(v))}</td>'
    if k == "hours_hundredths":
        return f'<td class="num">{v / 100:.2f}</td>'
    if k == "status":
        return f"<td>{pill(v)}</td>"
    if k == "active":
        return "<td>Active</td>" if v else '<td class="muted">Inactive</td>'
    if k.endswith("_at"):
        # Tables show the date only; the full time is in the tooltip and on the order page.
        return f'<td class="nowrap" title="{esc(when(v))}">{esc(str(v)[:10])}</td>'
    if k == "odometer":
        return f'<td class="num">{v:,}</td>'
    return f'<td class="{"num" if is_num(k) else ""}">{esc(v)}</td>'


def table(rows, entity=None):
    rows = list(rows)
    if not rows:
        return '<p class="muted empty">No matching records yet.</p>'
    cols = list(rows[0].keys())
    head = "".join(
        f'<th class="{"num" if is_num(k) else ""}">{esc(heading(k))}</th>' for k in cols
    )
    out = (
        '<div class="scroll"><table><thead><tr>'
        + head
        + ("<th></th>" if entity else "")
        + "</tr></thead><tbody>"
    )
    for r in rows:
        out += "<tr>" + "".join(cell(k, r[k]) for k in cols)
        if entity:
            key = r["order_id" if entity == "orders" else entity + "_id"]
            label = "View" if entity == "orders" else "Edit"
            out += f'<td class="act"><a href="/?{urlencode({"page": entity, "edit": key})}">{label}</a></td>'
        out += "</tr>"
    return out + "</tbody></table></div>"


CSS = """
:root{--bg:#f4f4f2;--panel:#fff;--ink:#1f2328;--muted:#646b73;--line:#dddbd5;--accent:#2f5d8a;--accent-dark:#244a6f;--side:#24282e;--danger:#a3322a}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:linear-gradient(to right,var(--side) 220px,var(--bg) 220px);display:grid;grid-template-columns:220px minmax(0,1fr);min-height:100vh}
aside{background:var(--side);color:#c9ced6;padding:20px 14px;display:flex;flex-direction:column;position:sticky;top:0;height:100vh}
.brand{color:#fff;font-weight:700;font-size:18px;padding:0 10px}
.brand small{display:block;font-weight:400;font-size:12px;color:#99a1ab}
nav{margin-top:22px}
nav h3{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#868e98;margin:18px 10px 6px;font-weight:600}
nav a{display:block;color:#d6dae0;text-decoration:none;padding:7px 10px;border-radius:5px;font-size:14px}
nav a:hover{background:#30353c}
nav a.selected{background:#3b424b;color:#fff;font-weight:600}
aside footer{margin-top:auto;font-size:12px;color:#868e98;padding:0 10px}
main{padding:28px 28px 60px;max-width:1240px;width:100%}
h1{font-size:24px;margin:0 0 18px}
h2{font-size:16px;margin:0 0 12px}
h3{font-size:14px;margin:18px 0 8px}
a{color:var(--accent)}
section{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px 18px;margin:0 0 16px}
section.focus{box-shadow:inset 3px 0 0 var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px}
.grid>section{margin:0}
.grid+section,.grid+.grid{margin-top:16px}
.muted{color:var(--muted)}
.small{font-size:13px}
.empty{margin:0}
.notice{border-radius:6px;padding:10px 14px;margin:0 0 16px;border:1px solid}
.notice.ok{background:#e9f4ea;border-color:#b8d9bb;color:#24572a}
.notice.err{background:#fbecea;border-color:#e6bdb8;color:#7d241d}
.notice p{margin:4px 0}
form{display:flex;align-items:flex-end;flex-wrap:wrap;gap:12px}
label{display:grid;gap:4px;min-width:170px;flex:1;font-size:13px;font-weight:600}
input,select{width:100%;min-width:0;padding:8px 10px;border:1px solid #c3c6c9;border-radius:5px;background:#fff;font:inherit;font-weight:400;color:var(--ink)}
input:focus,select:focus{outline:2px solid #9db8d4;border-color:var(--accent)}
input[readonly]{background:#f1f1ef}
button{border:1px solid var(--accent);border-radius:5px;padding:8px 16px;background:var(--accent);color:#fff;font:inherit;font-weight:600;cursor:pointer;white-space:nowrap}
button:hover{background:var(--accent-dark)}
button.secondary{background:#fff;color:var(--ink);border-color:#c3c6c9}
button.secondary:hover{background:#f1f1ef}
button.danger{background:#fff;color:var(--danger);border-color:#d9aaa5}
button.danger:hover{background:#fbecea}
table{border-collapse:collapse;width:100%;font-size:13.5px;font-variant-numeric:tabular-nums}
th,td{padding:8px 7px;border-bottom:1px solid #ebe9e4;text-align:left;vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;white-space:nowrap;border-bottom-color:var(--line)}
th::first-letter{text-transform:uppercase}
tbody tr:hover{background:#fafaf8}
.num{text-align:right}
.nowrap{white-space:nowrap}
td.act{text-align:right;white-space:nowrap}
.scroll{overflow-x:auto}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.s-open{background:#eceef1;color:#3d4651}
.s-in_progress{background:#e2eaf5;color:#1f4f8a}
.s-waiting_for_parts{background:#fbeed5;color:#875800}
.s-ready_for_pickup{background:#dff1ed;color:#145f53}
.s-completed{background:#e3f1e1;color:#2b662a}
.s-cancelled{background:#f5e3e1;color:#97291f}
.stat-card{border-top:3px solid #c3c6c9}
.stat-card.s-in_progress{border-top-color:#3f73b5}.stat-card.s-waiting_for_parts{border-top-color:#d39b2a}.stat-card.s-ready_for_pickup{border-top-color:#2a8a79}
.stat-card,.stat-card.s-open,.stat-card.s-in_progress,.stat-card.s-waiting_for_parts,.stat-card.s-ready_for_pickup{background:var(--panel);color:var(--ink)}
.stat-card h2{font-size:13px;color:var(--muted);font-weight:600;margin:0}
.stat{font-size:30px;font-weight:700;font-variant-numeric:tabular-nums}
.order-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.order-head h2{font-size:20px;margin:0}
.order-head form{margin-left:auto}
.steps{display:flex;list-style:none;padding:0;margin:16px 0;gap:0;counter-reset:s}
.steps li{flex:1;position:relative;padding:8px 8px 0;border-top:4px solid #dddbd5;font-size:13px;color:var(--muted)}
.steps li.done{border-top-color:#8fb08d;color:var(--ink)}
.steps li.current{border-top-color:var(--accent);color:var(--ink);font-weight:700}
.steps li.optional{border-top-style:dashed}
.steps li+li{margin-left:4px}
.next{background:#f3f6f9;border-radius:5px;padding:10px 12px;margin:0}
dl.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px 24px;margin:0}
dl.summary dt{font-size:12px;color:var(--muted);font-weight:600}
dl.summary dd{margin:0}
table.receipt{max-width:420px}
table.receipt td{border:0;padding:4px 0}
table.receipt tr.total td{border-top:1px solid var(--line);font-weight:700;padding-top:8px}
details.danger{margin-top:14px;font-size:14px}
details.danger summary{cursor:pointer;color:var(--danger)}
details.danger p{margin:8px 0}
ol.walk{margin:0;padding-left:20px}
ol.walk li{margin:3px 0}
.back{display:inline-block;margin-bottom:12px;font-size:14px}
@media (max-width:800px){body{grid-template-columns:1fr;background:var(--bg)}aside{position:static;height:auto}main{padding:20px}}
@media print{aside,form,.notice,.back,details,.steps,.next{display:none}body{display:block;background:#fff}main{padding:0}section{border:0;box-shadow:none}}
"""

NAV = [
    ("Daily work", [("dashboard", "Overview"), ("customer", "Customers"), ("vehicle", "Vehicles"), ("orders", "Repair orders")]),
    ("Look up", [("history", "Phone search"), ("reports", "Reports")]),
    ("Shop setup", [("part", "Parts & stock"), ("service", "Services"), ("employee", "Employees")]),
]


def shell(title, body, page="", notice=None):
    nav = "".join(
        f"<h3>{group}</h3>"
        + "".join(
            f'<a class="{"selected" if p == page else ""}" href="/?page={p}">{label}</a>'
            for p, label in links
        )
        for group, links in NAV
    )
    flash = f'<div class="notice ok">{esc(notice)}</div>' if notice else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)} | Leo's Auto</title><style>{CSS}</style></head><body>"
        '<aside><div class="brand">Leo\'s Auto<small>Repair shop database</small></div>'
        f"<nav>{nav}</nav><footer>COSC 457 term project<br>Fictional demo data</footer></aside>"
        f"<main>{flash}<h1>{esc(title)}</h1>{body}</main></body></html>"
    )


def options(c, entity, where="1=1"):
    return [
        (
            r[entity + "_id"],
            f"#{r[entity + '_id']} · "
            + (
                f"{r['vin']} · {r['license_plate']}"
                if entity == "vehicle"
                else r["name"]
            ),
        )
        for r in c.execute(f"SELECT * FROM {entity} WHERE {where}")
    ]


def digits(value):
    return "".join(ch for ch in str(value) if ch.isdigit())


def phone_search(c, q):
    phone = q.get("phone", "").strip()
    out = (
        '<section><h2>Find repair history by phone number</h2><form method="get">'
        + hidden("page", "history")
        + field("Customer phone (any format, e.g. 410-555-0101)", "phone", phone)
        + "<button>Search</button></form></section>"
    )
    if not phone:
        return out
    # Match on digits so 4105550101 and 410-555-0101 find the same customer.
    wanted = digits(phone)
    stored = sorted(
        {
            r["phone"]
            for r in c.execute("SELECT phone FROM customer WHERE phone<>''")
            if wanted and digits(r["phone"]) == wanted
        }
    )
    rows = []
    for p in stored:
        rows += core.history_by_phone(c, p)
    # The phone was just searched for, so leave that column out.
    rows = [{k: r[k] for k in r.keys() if k != "phone"} for r in rows]
    count = f'<span class="muted small"> · {len(rows)} repair{"" if len(rows) == 1 else "s"}</span>' if rows else ""
    out += (
        f"<section><h2>Repair history for {esc(phone)}{count}</h2>"
        + table(rows, "orders")
        + "</section>"
    )
    return out


FIELD_LABELS = {
    "rate_cents": "Hourly rate ($)",
    "price_cents": "Unit price ($)",
    "vin": "VIN",
    "license_plate": "License plate",
    "model_year": "Year",
    "part_number": "Part number",
    "reorder_level": "Reorder at (units)",
}


def catalog(c, page, q):
    edit = q.get("edit", "")
    noun = page
    a_noun = ("an " if noun[0] in "aeiou" else "a ") + noun
    r = (
        dict(core.one(c, f"SELECT * FROM {page} WHERE {page}_id=?", (edit,)))
        if edit
        else {}
    )
    body = ""
    for col in core.CATALOG[page]:
        val = r.get(col, 1 if col == "active" else "")
        if col == "active":
            body += select("Active", "active", [(1, "Active"), (0, "Inactive")], val)
        elif col == "role":
            body += select(
                "Role",
                "role",
                [(s, s.title()) for s in ("MECHANIC", "ADVISOR", "MANAGER")],
                val,
            )
        elif col == "customer_id":
            body += select("Current owner", col, options(c, "customer"), val)
        else:
            title = FIELD_LABELS.get(col, col.replace("_", " ").capitalize())
            if col.endswith("_cents") and col in r:
                val = f"{val / 100:.2f}"
            body += field(title, col, val, required=col not in ("phone", "email"))
    if edit:
        head = f'<h2>Edit {noun} #{esc(edit)}</h2><a class="back" href="/?page={page}">+ Add {a_noun} instead</a>'
    else:
        head = f"<h2>Add {a_noun}</h2>"
    out = (
        f'<section class="{"focus" if edit else ""}">{head}'
        + form("save", body, f"Save {noun}", extra={"entity": page, "record_id": edit})
        + "</section>"
    )
    query = q.get("q", "").lower()
    rows = list(
        c.execute(
            f"SELECT * FROM {'stock' if page == 'part' else page} ORDER BY {page}_id"
        )
    )
    if query:
        rows = [r for r in rows if query in " ".join(str(v) for v in r).lower()]
    out += (
        '<section><h2>All records</h2><form method="get">'
        + hidden("page", page)
        + field("Search", "q", q.get("q", ""), required=False)
        + '<button class="secondary">Search</button></form><br>'
        + table(rows, page)
        + "</section>"
    )
    if page == "part":
        out += (
            "<section><h2>Receive or adjust stock</h2><p class=\"muted small\">Enter a whole-unit change (+ to receive, − to remove) and a reason. Stock cannot go below zero.</p>"
            + form(
                "stock",
                select("Part", "part_id", options(c, "part"))
                + field("Quantity change (+/-)", "delta")
                + field("Reason", "reason"),
                "Record movement",
            )
            + "</section>"
        )
    out += '<p class="muted small">Archive customers, employees, services or parts by setting Active to Inactive. Referenced history is kept. Changing a vehicle’s owner does not change who existing orders are billed to. VINs are not checked against real vehicles.</p>'
    return out


def steps(status):
    if status == "CANCELLED":
        return ""
    rank = {"OPEN": 0, "IN_PROGRESS": 1, "WAITING_FOR_PARTS": 1, "READY_FOR_PICKUP": 2, "COMPLETED": 3}
    cur = rank[status]
    out = '<ol class="steps">'
    for s in ("OPEN", "IN_PROGRESS", "WAITING_FOR_PARTS", "READY_FOR_PICKUP", "COMPLETED"):
        cls = []
        if s == status:
            cls.append("current")
        elif s == "WAITING_FOR_PARTS":
            cls.append("optional")
        elif rank[s] < cur or (s == "IN_PROGRESS" and status == "WAITING_FOR_PARTS"):
            cls.append("done")
        label = STATUS_LABELS[s] + (" (if needed)" if s == "WAITING_FOR_PARTS" else "")
        out += f'<li class="{" ".join(cls)}">{esc(label)}</li>'
    return out + "</ol>"


def order_list(c):
    rows = c.execute(
        "SELECT o.order_id, c.name AS bill_to, v.license_plate, o.status, o.complaint, o.opened_at "
        "FROM repair_order o JOIN customer c ON c.customer_id=o.bill_to_customer_id "
        "JOIN vehicle v ON v.vehicle_id=o.vehicle_id ORDER BY o.order_id DESC"
    )
    return "<section><h2>All repair orders</h2>" + table(rows, "orders") + "</section>"


def order_screen(c, q):
    if q.get("edit"):
        return '<a class="back" href="/?page=orders">← All repair orders</a>' + order_detail(c, int(q["edit"]))
    return (
        '<section class="focus"><h2>Open a repair order</h2>'
        + form(
            "open",
            select("Vehicle (VIN · plate)", "vehicle_id", options(c, "vehicle"))
            + field("Complaint", "complaint")
            + field("Odometer (miles)", "odometer"),
            "Create order",
        )
        + "</section>"
        + order_list(c)
    )


def order_detail(c, oid):
    r = core.one(
        c,
        "SELECT o.*, c.name AS customer_name, c.phone, v.vin, v.license_plate, v.model_year, v.make, v.model "
        "FROM repair_order o JOIN customer c ON c.customer_id=o.bill_to_customer_id "
        "JOIN vehicle v ON v.vehicle_id=o.vehicle_id WHERE o.order_id=?",
        (oid,),
    )
    status = r["status"]
    extras = {"order_id": oid}

    # Header: number, status, progress and the next thing to do.
    toggle = ""
    if status == "IN_PROGRESS":
        toggle = form("status", "", "Mark waiting for parts", dict(extras, status="WAITING_FOR_PARTS"), "secondary")
    elif status == "WAITING_FOR_PARTS":
        toggle = form("status", "", "Parts arrived, resume work", dict(extras, status="IN_PROGRESS"))
    out = (
        f'<section><div class="order-head"><h2>Status</h2>{pill(status)}{toggle}</div>'
        + steps(status)
        + f'<p class="next"><strong>Next:</strong> {esc(NEXT_STEP[status])}</p></section>'
    )

    def dd(label, value):
        return f"<div><dt>{esc(label)}</dt><dd>{esc(value) if value not in (None, '') else '<span class=muted>—</span>'}</dd></div>"

    out += (
        '<section><h2>Details</h2><dl class="summary">'
        + dd("Bill to", f"{r['customer_name']} · {r['phone']}" if r["phone"] else r["customer_name"])
        + dd("Vehicle", f"{r['model_year']} {r['make']} {r['model']} · {r['license_plate']}")
        + dd("VIN", r["vin"])
        + dd("Complaint", r["complaint"])
        + dd("Odometer", f"{r['odometer']:,} mi")
        + dd("Opened", when(r["opened_at"]))
        + dd("Diagnosis", r["diagnosis"])
        + dd("Approved by", r["approval_name"])
        + dd("Approved at", when(r["approved_at"]) if r["approved_at"] else "")
        + dd("Authorization note", r["authorization_note"])
        + "</dl></section>"
    )

    if status in WORKING:
        out += (
            f'<section class="{"focus" if status == "OPEN" else ""}"><h2>Diagnosis and customer approval</h2>'
            '<p class="muted small">Record who approved the work. The approval time is saved automatically.</p>'
            + form(
                "authorize",
                field("Diagnosis", "diagnosis", r["diagnosis"])
                + field("Approved by", "approval_name", r["approval_name"])
                + field("Authorization note", "authorization", r["authorization_note"]),
                "Save approval and start work" if status == "OPEN" else "Update approval",
                extras,
                "" if status == "OPEN" else "secondary",
            )
            + "</section>"
        )
        if status == "IN_PROGRESS":
            out += (
                '<div class="grid"><section class="focus"><h2>Add labor</h2>'
                + form(
                    "labor",
                    select("Service", "service_id", options(c, "service", "active=1"))
                    + select(
                        "Mechanic",
                        "mechanic_id",
                        options(c, "employee", "active=1 AND role='MECHANIC'"),
                    )
                    + field("Hours (e.g. 1.50)", "hours"),
                    "Add labor",
                    extras,
                )
                + '</section><section class="focus"><h2>Add parts</h2>'
                + form(
                    "part",
                    select("Part", "part_id", options(c, "part", "active=1"))
                    + field("Whole units", "quantity"),
                    "Issue parts",
                    extras,
                )
                + "</section></div>"
            )

    # Work lines with readable names instead of raw ids.
    labor_rows = list(c.execute(
        "SELECT l.labor_line_id AS line, l.description, e.name AS mechanic, l.hours_hundredths, l.rate_cents "
        "FROM labor_line l JOIN employee e ON e.employee_id=l.mechanic_id WHERE l.order_id=? ORDER BY l.labor_line_id",
        (oid,),
    ))
    part_rows = list(c.execute(
        "SELECT l.part_line_id AS line, l.description, p.part_number, l.quantity, l.unit_price_cents "
        "FROM part_line l JOIN part p ON p.part_id=l.part_id WHERE l.order_id=? ORDER BY l.part_line_id",
        (oid,),
    ))
    out += "<section><h2>Work on this order</h2>"
    for kind, rows in (("labor", labor_rows), ("part", part_rows)):
        out += f"<h3>{'Labor' if kind == 'labor' else 'Parts'}</h3>" + table(rows)
        if rows and status in WORKING:
            opts = [(x["line"], f"#{x['line']} {x['description']}") for x in rows]
            out += "<br>" + form(
                "remove",
                select("Fix a mistake: line to remove", "line_id", opts),
                "Remove line",
                dict(extras, kind=kind),
                "secondary",
            )
    out += "</section>"

    # Charges, invoice and payment.
    inv = c.execute("SELECT * FROM invoice_balance WHERE order_id=?", (oid,)).fetchone()
    labor, parts = core.totals(c, oid)

    def line(label, cents, cls=""):
        return f'<tr class="{cls}"><td>{esc(label)}</td><td class="num">{esc(money(cents))}</td></tr>'

    if inv:
        out += (
            f'<section class="{"focus" if inv["balance_cents"] > 0 else ""}"><h2>Invoice #{inv["invoice_id"]}</h2>'
            f'<p class="muted small">Issued {esc(when(inv["issued_at"]))} to {esc(inv["customer_label"])} · {esc(inv["vehicle_label"])}</p>'
            '<table class="receipt">'
            + line("Labor", inv["labor_cents"])
            + line("Parts", inv["parts_cents"])
            + line("Shop supplies", inv["shop_supplies_cents"])
            + line("Tax", inv["tax_cents"])
            + line("Total", inv["total_cents"], "total")
            + line("Paid", inv["paid_cents"])
            + line("Balance due", inv["balance_cents"], "total")
            + "</table>"
        )
        if inv["balance_cents"] > 0:
            # Leo's takes one full payment, so the amount is always the balance.
            out += (
                f"<h3>Take payment at pickup: {money(inv['balance_cents'])}</h3>"
                + form(
                    "pay",
                    '<label>Payment ($)<input type="text" value="'
                    + esc(f"{inv['balance_cents'] / 100:.2f}")
                    + '" readonly></label>'
                    + select("Method", "method", [("CASH", "Cash"), ("CARD", "Card")]),
                    "Record full payment",
                    dict(
                        extras,
                        invoice_id=inv["invoice_id"],
                        amount=f"{inv['balance_cents'] / 100:.2f}",
                        request_key=str(uuid.uuid4()),
                    ),
                )
            )
        else:
            out += "<p><strong>Paid in full.</strong></p>"
        out += (
            "<h3>Recorded payments</h3>"
            + table(
                c.execute(
                    "SELECT payment_id,paid_at,amount_cents,method FROM payment WHERE invoice_id=?",
                    (inv["invoice_id"],),
                )
            )
            + '<p class="muted small">Use the browser’s Print command for a paper or PDF copy.</p></section>'
        )
    else:
        out += (
            f'<section class="{"focus" if status == "IN_PROGRESS" and (labor or parts) else ""}"><h2>Charges so far</h2>'
            '<table class="receipt">'
            + line("Labor", labor)
            + line("Parts", parts)
            + line("Subtotal", labor + parts, "total")
            + "</table>"
        )
        if status == "IN_PROGRESS":
            out += (
                "<h3>Issue invoice</h3><p class=\"muted small\">Issuing the invoice locks the order and marks it Ready for Pickup. Tax is entered by hand.</p>"
                + form(
                    "finalize",
                    field("Shop supplies ($)", "shop_supplies", "0.00")
                    + field("Tax ($)", "tax", "0.00"),
                    "Issue invoice",
                    extras,
                )
            )
        out += "</section>"

    if status in WORKING:
        out += (
            '<details class="danger"><summary>Cancel this order…</summary>'
            "<p>Cancelling an unbilled order returns issued parts to stock and removes draft labor and part lines. The cancelled order and inventory history are kept.</p>"
            + form("cancel", "", "Cancel this order", extras, "danger")
            + "</details>"
        )
    return out


def dashboard(c):
    counts = dict(
        c.execute("SELECT status, COUNT(*) FROM repair_order GROUP BY status").fetchall()
    )
    status_cards = "".join(
        f'<section class="stat-card s-{s.lower()}"><h2>{esc(STATUS_LABELS[s])}</h2><div class="stat">{counts.get(s, 0)}</div></section>'
        for s in ("OPEN", "IN_PROGRESS", "WAITING_FOR_PARTS", "READY_FOR_PICKUP")
    )
    owed = c.execute(
        "SELECT COALESCE(SUM(balance_cents),0) FROM invoice_balance"
    ).fetchone()[0]
    low = c.execute(
        "SELECT COUNT(*) FROM stock WHERE active=1 AND on_hand<=reorder_level"
    ).fetchone()[0]
    walk = [
        ("Add the customer", "customer"),
        ("Add their vehicle", "vehicle"),
        ("Open a repair order", "orders"),
        ("Record the diagnosis and customer approval (on the order)", None),
        ("Add labor and parts; mark waiting for parts if needed", None),
        ("Issue the invoice", None),
        ("Record the full payment (cash or card) at pickup", None),
        ("Find it again by phone number", "history"),
        ("Run the reports", "reports"),
    ]
    steps_html = "".join(
        f'<li><a href="/?page={p}">{esc(t)}</a></li>' if p else f"<li>{esc(t)}</li>"
        for t, p in walk
    )
    return (
        '<div class="grid">'
        + status_cards
        + "</div>"
        + '<div class="grid">'
        + f'<section><h2>Amount owed</h2><div class="stat">{esc(money(owed))}</div><span class="muted small">Unpaid invoice balances</span></section>'
        + f'<section><h2>Low-stock parts</h2><div class="stat">{low}</div><a class="small" href="/?page=part">Parts &amp; stock →</a></section>'
        + "</div>"
        + "<section><h2>Open jobs</h2>"
        + table(c.execute(core.REPORTS["Open work"]), "orders")
        + "</section>"
        + '<section><h2>Demo walkthrough</h2><ol class="walk">'
        + steps_html
        + '</ol><p class="small"><a href="/?page=orders&edit=1">See the completed sample repair →</a></p></section>'
    )


class Handler(BaseHTTPRequestHandler):
    def valid_host(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def send(self, body, status=200, kind="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.valid_host():
            return self.send("Invalid host", 403)
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        page = q.get("page", "dashboard")
        c = core.connect(DB)
        try:
            if page == "reports":
                name = q.get("report", "Vehicle history")
                sql = core.REPORTS.get(name)
                if not sql:
                    raise ValueError("Unknown report.")
                rows = list(c.execute(sql))
                needle = q.get("q", "").lower()
                if needle:
                    rows = [
                        r for r in rows if needle in " ".join(str(v) for v in r).lower()
                    ]
                body = (
                    '<section><form method="get">'
                    + hidden("page", "reports")
                    + select("Report", "report", [(s, s) for s in core.REPORTS], name)
                    + field(
                        "Filter results (e.g. phone, VIN or plate)", "q", q.get("q", ""), required=False
                    )
                    + "<button>Run report</button></form><br>"
                    + f'<p class="muted small">{len(rows)} row{"" if len(rows) == 1 else "s"}</p>'
                    + table(rows, "orders" if rows and "order_id" in rows[0].keys() else None)
                    + "</section>"
                )
                title = "Reports"
            elif page == "orders":
                title = f"Repair order #{int(q['edit'])}" if q.get("edit") else "Repair orders"
                body = order_screen(c, q)
            elif page in core.CATALOG:
                title = {"part": "Parts & stock", "customer": "Customers", "vehicle": "Vehicles", "service": "Services", "employee": "Employees"}[page]
                body = catalog(c, page, q)
            elif page == "history":
                title = "Phone search"
                body = phone_search(c, q)
            elif page == "dashboard":
                body = dashboard(c)
                title = "Open jobs dashboard"
            else:
                raise ValueError("Unknown page.")
            self.send(shell(title, body, page, DONE.get(q.get("done", ""))))
        except (ValueError, sqlite3.Error) as e:
            self.send(
                shell(
                    "Unable to open page",
                    f'<div class="notice err"><p><strong>{esc(e)}</strong></p></div><a href="/">Return to overview</a>',
                ),
                400,
            )
        finally:
            c.close()

    def do_POST(self):
        if not self.valid_host():
            return self.send("Invalid host", 403)
        length = int(self.headers.get("Content-Length", "0"))
        if length > 16384:
            return self.send("Request too large", 413)
        d = {
            k: v[0]
            for k, v in parse_qs(
                self.rfile.read(length).decode(), keep_blank_values=True
            ).items()
        }
        if not secrets.compare_digest(d.get("csrf", ""), TOKEN):
            return self.send("Invalid form token. Reload the page.", 403)
        c = core.connect(DB)
        try:
            action = d.get("action")
            oid = d.get("order_id")
            dest = {"page": "orders", "edit": oid or ""}
            if action == "save":
                rid = core.save_record(c, d["entity"], d, d.get("record_id") or None)
                dest = {"page": d["entity"], "edit": rid}
            elif action == "open":
                dest["edit"] = core.create_order(
                    c, d["vehicle_id"], d["complaint"], d["odometer"]
                )
            elif action == "authorize":
                core.update_order(
                    c, oid, d["diagnosis"], d["authorization"], d["approval_name"]
                )
            elif action == "status":
                core.set_order_status(c, oid, d["status"])
            elif action == "labor":
                core.add_labor(c, oid, d["service_id"], d["mechanic_id"], d["hours"])
            elif action == "part":
                core.add_part(c, oid, d["part_id"], d["quantity"])
            elif action == "remove":
                core.remove_line(c, d["kind"], d["line_id"])
            elif action == "finalize":
                core.finalize(c, oid, d["tax"], d.get("shop_supplies", "0"))
            elif action == "pay":
                core.pay(
                    c, int(d["invoice_id"]), d["amount"], d["method"], d["request_key"]
                )
            elif action == "cancel":
                core.cancel_order(c, oid)
            elif action == "stock":
                core.adjust_stock(c, d["part_id"], d["delta"], d["reason"])
                dest = {"page": "part"}
            else:
                raise ValueError("Unknown action.")
            dest["done"] = d.get("status", "").lower() if action == "status" else action
            self.send_response(303)
            self.send_header("Location", "/?" + urlencode(dest))
            self.end_headers()
        except (ValueError, KeyError, sqlite3.Error) as e:
            self.send(
                shell(
                    "Change not saved",
                    f'<div class="notice err"><p><strong>{esc(e)}</strong></p><p>Nothing was saved. The change was rolled back.</p></div><p><a href="javascript:history.back()">← Go back and fix the form</a> or <a href="/">return to the overview</a>.</p>',
                ),
                400,
            )
        finally:
            c.close()


def main():
    global DB, PORT
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db", type=Path, default=Path(__file__).with_name("demo.sqlite3")
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    DB = args.db
    PORT = args.port
    if not DB.exists():
        core.initialize(DB)
        c = core.connect(DB)
        try:
            core.seed(c)
        finally:
            c.close()
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Fictional-data prototype: http://127.0.0.1:{PORT} | DB: {DB}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
