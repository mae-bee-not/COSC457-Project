import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prototype"))
import core

import app


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name) / "view.sqlite3"
        core.initialize(p)
        self.c = core.connect(p)
        core.seed(self.c)

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def test_all_catalogs_create_edit_search(self):
        for page in core.CATALOG:
            for q in ({}, {"edit": "1"}, {"q": "no-such-record"}):
                rendered = app.catalog(self.c, page, q)
                self.assertIn("<form", rendered)

    def ready_order(self):
        # Order 2 is the seeded open inspection on vehicle 3.
        core.update_order(self.c, 2, "DEMO diagnosis", "DEMO note", "DEMO Jordan Sample")
        core.add_labor(self.c, 2, 2, 1, "1.00")
        core.finalize(self.c, 2, "0", "5.00")
        return 2

    def test_final_order_ui_has_no_mutating_line_forms(self):
        rendered = app.order_screen(self.c, {"edit": "1"})
        self.assertIn("Invoice", rendered)
        self.assertNotIn("Add labor</button>", rendered)
        self.assertIn("Paid in full", rendered)
        self.assertNotIn("Record full payment", rendered)

    def test_ready_for_pickup_takes_full_cash_or_card(self):
        oid = self.ready_order()
        rendered = app.order_screen(self.c, {"edit": str(oid)})
        self.assertIn("Ready for Pickup", rendered)
        self.assertIn("Payment ($)", rendered)
        self.assertIn('name="amount" value="85.00"', rendered)
        self.assertIn('value="CASH"', rendered)
        self.assertIn('value="CARD"', rendered)
        self.assertNotIn("CHECK", rendered)
        self.assertNotIn("Add labor</button>", rendered)

    def test_status_buttons_follow_flow(self):
        open_screen = app.order_screen(self.c, {"edit": "2"})
        self.assertIn('name="approval_name"', open_screen)
        self.assertNotIn("Mark waiting for parts", open_screen)
        core.update_order(self.c, 2, "DEMO diagnosis", "DEMO note", "DEMO Jordan Sample")
        working = app.order_screen(self.c, {"edit": "2"})
        self.assertIn("Mark waiting for parts", working)
        self.assertIn("Add labor</button>", working)
        core.set_order_status(self.c, 2, "WAITING_FOR_PARTS")
        waiting = app.order_screen(self.c, {"edit": "2"})
        self.assertIn("Parts arrived, resume work", waiting)
        self.assertNotIn("Add labor</button>", waiting)
        self.assertIn("Cancel this order", waiting)

    def test_finalize_form_has_shop_supplies(self):
        core.update_order(self.c, 2, "DEMO diagnosis", "DEMO note", "DEMO Jordan Sample")
        rendered = app.order_screen(self.c, {"edit": "2"})
        self.assertIn('name="shop_supplies"', rendered)
        self.assertIn('name="tax"', rendered)

    def test_phone_search_ignores_formatting(self):
        for phone in ("410-555-0101", "4105550101", "(410) 555-0101"):
            rendered = app.phone_search(self.c, {"phone": phone})
            self.assertIn("DEMO-VEHICLE-001", rendered)
            self.assertNotIn("DEMO-VEHICLE-003", rendered)
        self.assertIn(
            "No matching records", app.phone_search(self.c, {"phone": "000-000-0000"})
        )

    def test_dashboard_counts_statuses(self):
        rendered = app.dashboard(self.c)
        for label in ("Open", "In Progress", "Waiting for Parts", "Ready for Pickup"):
            self.assertIn(f"<h2>{label}</h2>", rendered)
        self.assertIn("DEMO routine inspection", rendered)

    def test_vehicle_options_show_plate(self):
        opts = app.options(self.c, "vehicle")
        self.assertIn("DEMO001", opts[0][1])

    def test_html_escape(self):
        value = "<script>alert(1)</script>"
        r = app.field("Test", "test", value)
        self.assertNotIn(value, r)
        self.assertIn("&lt;script&gt;", r)

    def test_display_money_units(self):
        r = app.table([{"amount_cents": 1234, "hours_hundredths": 150}])
        self.assertIn("amount ($)", r)
        self.assertIn("$12.34", r)
        self.assertIn("1.50", r)
