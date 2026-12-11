# Copyright 2026 Seedian
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase

from odoo.addons.collection.models.collection_common import privileged

from ..models.collection_allocation import PROPOSAL_SELLER_SPLIT_SCOPE
from .common import ReceiptProposalCommon

CONFIRM_KEY = "receipt_proposal_confirm_close"
WIZARD = "collection.sheet.close.confirm"


class TestReceiptProposalPaid(ReceiptProposalCommon, TransactionCase):
    """What the customer paid, per the seller, against what the board assigns.

    The board lets administration move money between the customers of one
    sheet. It warns, and never blocks, when a customer ends up with more or
    less money than the seller collected from them.
    """

    def setUp(self):
        super().setUp()
        scenario = self._board_scenario()
        self.sheet = scenario["sheet"]
        self.allocation_a = scenario["allocation_a"]
        self.allocation_b = scenario["allocation_b"]
        self.partner_a = scenario["partner_a"]
        self.partner_b = scenario["partner_b"]
        self.voucher_a = scenario["voucher_a"]
        self.voucher_b = scenario["voucher_b"]
        self.Sheet = self.env["collection.sheet"]

    def _transfer(self, voucher, allocation, kind, amount):
        return self.Sheet.action_proposal_transfer(
            sheet_id=self.sheet.id,
            voucher_id=voucher.id,
            to_allocation_id=allocation.id,
            document_kind=kind,
            amount=amount,
        )

    def _column(self, allocation):
        payload = self.sheet._proposal_board_payload()
        return next(
            column
            for column in payload["columns"]
            if column["allocation_id"] == allocation.id
        )

    # ------------------------------------------------------------------
    # S1-S3: paid, assigned, gap
    # ------------------------------------------------------------------

    def test_paid_is_the_customers_own_vouchers(self):
        figures = self.allocation_a._proposal_paid_figures()
        self.assertAlmostEqual(figures["paid"], 300.0, places=2)
        self.assertAlmostEqual(
            self.allocation_b._proposal_paid_figures()["paid"], 100.0, places=2
        )

    def test_paid_reads_the_sellers_amount_over_a_corrected_one(self):
        # The seller declared 100; Document Review recorded 150 before Confirm.
        scenario = self._board_scenario(
            amount_b=150.0, extra_b={"seller_amount": 100.0}
        )
        self.assertAlmostEqual(
            scenario["allocation_b"]._proposal_paid_figures()["paid"], 100.0, places=2
        )

    def test_matching_assignment_has_no_gap(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 300.0)
        self._transfer(self.voucher_b, self.allocation_b, "invoice", 100.0)
        for allocation in (self.allocation_a, self.allocation_b):
            figures = allocation._proposal_paid_figures()
            self.assertAlmostEqual(figures["gap"], 0.0, places=2)
            self.assertEqual(figures["tone"], "")

    def test_money_moved_between_customers_warns_both_ways(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 300.0)
        self._transfer(self.voucher_b, self.allocation_a, "quotation", 100.0)
        over = self.allocation_a._proposal_paid_figures()
        self.assertAlmostEqual(over["assigned"], 400.0, places=2)
        self.assertAlmostEqual(over["gap"], 100.0, places=2)
        self.assertEqual(over["tone"], "over")
        under = self.allocation_b._proposal_paid_figures()
        self.assertAlmostEqual(under["assigned"], 0.0, places=2)
        self.assertAlmostEqual(under["gap"], -100.0, places=2)
        self.assertEqual(under["tone"], "under")

    def test_a_seller_deposit_counts_as_assigned(self):
        sheet = self._create_sheet(force_new=True)
        partner = self._partner("PAID-DEPOSIT")
        partner.company_id = sheet.company_id
        voucher = self._create_voucher(partner, sheet, amount=100.0)
        # No cash on the sheet: the whole remittance stays free in the pool.
        deposit = self._create_seller_deposit(sheet, amount=30.0)
        allocation = self._create_allocation(
            sheet,
            partner,
            vouchers=voucher,
            lines=[self._line_vals(external_invoice_id="D-1", invoice_number="D-1")],
        )
        self._confirm(sheet)
        for source, amount in ((voucher, 70.0), (deposit, 30.0)):
            self.Sheet.action_proposal_transfer(
                sheet_id=sheet.id,
                voucher_id=source.id,
                to_allocation_id=allocation.id,
                document_kind="invoice",
                amount=amount,
            )
        figures = allocation._proposal_paid_figures()
        self.assertAlmostEqual(figures["paid"], 100.0, places=2)
        self.assertAlmostEqual(figures["assigned"], 100.0, places=2)
        self.assertEqual(figures["tone"], "")

    # ------------------------------------------------------------------
    # S4/S5: board payload
    # ------------------------------------------------------------------

    def test_the_column_carries_paid_and_gap(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 250.0)
        paid = self._column(self.allocation_a)["paid"]
        self.assertAlmostEqual(paid["amount"], 300.0, places=2)
        self.assertAlmostEqual(paid["assigned"], 250.0, places=2)
        self.assertAlmostEqual(paid["gap"], -50.0, places=2)
        self.assertEqual(paid["tone"], "under")

    def _seller_split_sheet(self):
        sheet = self._create_sheet(force_new=True)
        partner = self._partner("PAID-SPLIT")
        partner.company_id = sheet.company_id
        voucher = self._create_voucher(partner, sheet, amount=300.0)
        allocation = self._create_allocation(
            sheet,
            partner,
            vouchers=voucher,
            lines=[
                self._line_vals(
                    external_invoice_id="S-INV",
                    invoice_number="FS-0001",
                    due_date=date(2026, 1, 10),
                    invoice_balance=200.0,
                ),
                self._line_vals(
                    external_invoice_id="S-QUO",
                    invoice_number="PS-0001",
                    due_date=date(2026, 1, 10),
                    invoice_balance=100.0,
                    document_kind="quotation",
                ),
            ],
        )
        self._create_value(self._create_receipt(allocation, "invoice"), voucher, 200.0)
        self._create_value(
            self._create_receipt(allocation, "quotation"), voucher, 100.0
        )
        return sheet, allocation, voucher

    def test_confirm_snapshots_the_sellers_split(self):
        sheet, allocation, _voucher = self._seller_split_sheet()
        self.assertFalse(allocation.proposal_seller_split)
        self._confirm(sheet)
        self.assertTrue(allocation.proposal_seller_split)
        self.assertAlmostEqual(allocation.proposal_seller_invoice, 200.0, places=2)
        self.assertAlmostEqual(allocation.proposal_seller_quotation, 100.0, places=2)

    def test_board_moves_never_touch_the_snapshot(self):
        sheet, allocation, voucher = self._seller_split_sheet()
        self._confirm(sheet)
        value = allocation._proposal_receipt("quotation").value_ids
        self.Sheet.action_proposal_transfer(
            sheet_id=sheet.id,
            value_id=value.id,
            to_allocation_id=allocation.id,
            document_kind="invoice",
            amount=100.0,
        )
        self.assertAlmostEqual(
            allocation._proposal_receipt("invoice").total_values, 300.0, places=2
        )
        self.assertAlmostEqual(allocation.proposal_seller_invoice, 200.0, places=2)
        self.assertAlmostEqual(allocation.proposal_seller_quotation, 100.0, places=2)
        payload = sheet._proposal_board_payload()
        column = payload["columns"][0]
        self.assertEqual(column["seller_split"], {"invoice": 200.0, "quotation": 100.0})

    def test_no_snapshot_reads_as_unknown(self):
        with privileged(PROPOSAL_SELLER_SPLIT_SCOPE):
            self.allocation_a.write({"proposal_seller_split": False})
        self.assertEqual(
            self._column(self.allocation_a)["seller_split"],
            {"invoice": None, "quotation": None},
        )

    def test_the_snapshot_is_written_only_by_confirm(self):
        with self.assertRaises(UserError):
            self.allocation_a.write({"proposal_seller_invoice": 1.0})
        with self.assertRaises(UserError):
            self.allocation_a.write({"proposal_seller_split": False})

    # ------------------------------------------------------------------
    # S6: per-customer close never asks for a note because of the gap
    # ------------------------------------------------------------------

    def test_closing_a_customer_with_only_a_paid_gap_needs_no_note(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 200.0)
        self._transfer(self.voucher_a, self.allocation_a, "quotation", 50.0)
        self.assertEqual(self.allocation_a._proposal_paid_figures()["tone"], "under")
        self.Sheet.action_proposal_close_customer(
            sheet_id=self.sheet.id, allocation_id=self.allocation_a.id
        )
        self.assertTrue(self.allocation_a.proposal_closed)

    def test_a_circuit_difference_still_needs_a_note(self):
        """Previous rule kept: a circuit difference still requires a note."""
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 300.0)
        with self.assertRaises(UserError):
            self.Sheet.action_proposal_close_customer(
                sheet_id=self.sheet.id, allocation_id=self.allocation_a.id
            )

    # ------------------------------------------------------------------
    # S7: sheet close wizard
    # ------------------------------------------------------------------

    def _close_from_the_button(self):
        return self.sheet.with_context(**{CONFIRM_KEY: True}).action_close()

    def test_a_paid_gap_alone_opens_the_close_confirmation(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 300.0)
        self._transfer(self.voucher_b, self.allocation_a, "quotation", 100.0)
        for allocation in (self.allocation_a, self.allocation_b):
            self.Sheet.action_proposal_close_customer(
                sheet_id=self.sheet.id, allocation_id=allocation.id, note="Checked."
            )
        action = self._close_from_the_button()
        self.assertEqual(self.sheet.state, "proposal")
        wizard = self.env[WIZARD].browse(action["res_id"])
        self.assertEqual(wizard.pool_count, 0)
        self.assertEqual(wizard.open_customer_count, 0)
        self.assertEqual(wizard.paid_gap_count, 2)
        lines = wizard.paid_gap_lines.splitlines()
        self.assertEqual(len(lines), 2)
        line_a = next(line for line in lines if self.partner_a.display_name in line)
        line_b = next(line for line in lines if self.partner_b.display_name in line)
        self.assertIn("300", line_a)
        self.assertIn("400", line_a)
        self.assertIn("over by", line_a)
        self.assertIn("under by", line_b)
        wizard.action_confirm_close()
        self.assertEqual(self.sheet.state, "closed")

    def test_a_board_without_gaps_lists_none(self):
        self._transfer(self.voucher_a, self.allocation_a, "invoice", 300.0)
        wizard = self.env[WIZARD].browse(self._close_from_the_button()["res_id"])
        self.assertEqual(wizard.paid_gap_count, 1)
        self.assertIn(self.partner_b.display_name, wizard.paid_gap_lines)
        self.assertNotIn(self.partner_a.display_name, wizard.paid_gap_lines)
