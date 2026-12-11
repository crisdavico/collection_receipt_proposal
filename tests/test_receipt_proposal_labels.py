# Copyright 2026 Seedian
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase


class TestReceiptProposalVoucherLabels(TransactionCase):
    def test_voucher_field_labels_are_unique(self):
        """Every voucher field has its own label, so filters and exports can
        tell them apart and Odoo logs no duplicate-label warning."""
        by_label = {}
        for name, field in self.env["collection.voucher"]._fields.items():
            by_label.setdefault(field.string, []).append(name)
        duplicates = {
            label: names for label, names in by_label.items() if len(names) > 1
        }
        self.assertEqual(duplicates, {})
