# Run and use the sample app

Python 3.10+ and SQLite; no extra Python packages. Use fictional records.

## Start

Open a terminal in the **App** folder and run:

```sh
python3 prototype/app.py
```

On Windows, try `py -3 prototype/app.py`.  
On Mac, `Run_Prototype.command` is a shortcut.

Open **http://127.0.0.1:8765** in a browser.  
Leave the terminal running; stop with **Ctrl+C**.  
Changes are saved in `prototype/demo.sqlite3`.

For a fresh practice database, use an unused filename:

```sh
python3 prototype/app.py --db practice-01.sqlite3
```

If the port is busy, add `--port 8766` and open **http://127.0.0.1:8766**. If a form says its token is invalid after restarting, reload the page.

## What each screen does

| Screen | Use |
| --- | --- |
| Overview | Open jobs dashboard: count of orders in each active status (Open, In Progress, Waiting for Parts, Ready for Pickup), amount owed, low-stock count and the open jobs list. |
| Customers | Add, search or edit contact details. Phone is used by Phone search. Set Active to Inactive to archive. |
| Vehicles | Add, search or edit cars, their license plate and current customer. VIN must be unique; plate is required. Changing ownership keeps old bills tied to their original customer. |
| Repair orders | Create a visit; each order page shows a progress bar and the next step. Record diagnosis and who approved the work (the approval time is saved automatically), add labor and parts. Use **Mark waiting for parts** / **Parts arrived, resume work** while a part is on order. Remove/re-add draft lines to correct them. Cancelling an unbilled job returns its parts. |
| Invoice and payment, within a repair | Issue the invoice with shop supplies and tax; the order becomes Ready for Pickup and is locked. Record one full payment by Cash or Card; the order becomes Completed. Use browser Print if a copy is needed. |
| Phone search | Enter a customer phone number (any format, e.g. 410-555-0101 or 4105550101) to see every repair billed to that customer. |
| Parts & stock | Maintain parts/prices. Receive or adjust whole-unit stock with a signed quantity and reason. Stock cannot go negative. Archive parts with Active = Inactive. |
| Employees and Services | Maintain staff and hourly labor types/rates. Only active mechanics can be assigned to work. Archive with Active = Inactive. |
| Reports | Open work (all active statuses), vehicle history and unpaid invoices. Filter results by text such as a phone number, VIN or plate. Money is displayed in dollars. |

## Repair status flow

Open → In Progress ⇄ Waiting for Parts → Ready for Pickup → Completed (when paid).
An order can be cancelled any time before the invoice is issued.

## One demo to practice

Use a fresh practice database for these example amounts. Screenshots of each step are in `App/screenshots`.

1. **Customers:** add Taylor Nguyen, phone 410-555-0199.
2. **Vehicles:** select Taylor; VIN `1N4AL3AP7JC500104`, plate `8JD3046`, year 2018, make Nissan, model Altima.
3. **Repair orders:** select that vehicle, complaint “Brake inspection,” odometer 50000. Open the new order.
4. Enter diagnosis “Front pads worn,” Approved by “Taylor Nguyen,” a fictional authorization note; click **Save approval and start work**. Status becomes In Progress and the approval time appears.
5. Add **Brake labor**, **Morgan Hale**, **1.50** hours. Add **2** Brake pads.
6. Click **Mark waiting for parts**, check the Overview count, then **Parts arrived, resume work**.
7. Check **$150 labor + $80 parts = $230**. Enter shop supplies **10.00**, tax **0.00** and click **Issue invoice**. Status becomes Ready for Pickup with **$240** due.
8. Choose **Card** and click **Record full payment**. Status becomes Completed and the balance $0.
9. **Phone search** for `4105550199`; the repair appears. Run the three reports; the invoice is not listed as unpaid.
10. Restart the app and check that the saved repair remains.

Also try a duplicate VIN, a blank plate, issuing 5 Oil filters (only 1 in stock), and a partial payment; each should be rejected without saving a bad change. The seeded order #1 is already paid in full ($230, cash); order #2 is open.

## For the builders

- `prototype/schema.sql`: tables, keys and constraints.
- `prototype/core.py`: workflow operations and seed data.
- `prototype/app.py`: screens and form handling.
- `report_queries.sql`: the three SQL reports.

After changes, run from **App**:

```sh
python3 -m unittest discover -s tests -v
```

Keep the existing workflow unless the interview or course requires a change. The app assumes one current customer per vehicle, one mechanic per labor line, one invoice per visit and one full payment per invoice (cash or card). It does not handle deposits, partial payments, refunds, appointments, logins or changes to issued bills. Update this guide if you change the app; it supplies the required function reference and tutorial.
