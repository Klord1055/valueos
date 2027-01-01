import unittest
import pandas as pd
from valueos import portfolio as p
from valueos.pipeline import fx_table, tidy_columns


class ImportTests(unittest.TestCase):
    def ledger(self, currencies, index=None):
        data = pd.DataFrame([[str(i), "2026-12-01", "Acme", "100", c, "Sales", "recurring"]
                             for i, c in enumerate(currencies)], columns=p.TXN_COLS, index=index)
        apps = pd.DataFrame({"vendor": ["Acme"], "app": ["Tool"]})
        return p.prepare_transactions(data, apps, {"USD": 1, "EUR": 1.25})

    def test_currency_is_part_of_duplicate_identity(self):
        t, issues = self.ledger(["USD", "EUR", " eur "])
        self.assertEqual(p.reconciliation_summary(t)["total_usd"], 225)
        self.assertEqual(issues.txn_id.tolist(), ["2"])

    def test_only_later_duplicate_is_excluded_for_repeated_index(self):
        t, _ = self.ledger(["USD", "USD"], [7, 7])
        self.assertEqual(t.excluded.tolist(), [False, True])
        self.assertEqual(t.index.tolist(), [7, 7])

    def test_headers_that_collapse_are_reported(self):
        t = tidy_columns(pd.DataFrame([["A", "B"]], columns=["Txn Id", " txn_id "]))
        self.assertTrue(p.validate(t, ["txn_id"], "Spend file"))

    def test_infinite_rate_is_not_a_rate(self):
        self.assertEqual(fx_table(pd.DataFrame({"currency":["EUR"], "usd_per_unit":["inf"]})), {})

    def test_blank_vendor_and_suffix_only_never_match(self):
        apps = pd.DataFrame({"app":["Tools", "Books"], "vendor":[None, "Inc"]})
        for v in [None, "", "LLC"]:
            self.assertIsNone(p.match_vendor(v, p.build_vendor_map(apps)))

    def test_colliding_app_aliases_require_mapping(self):
        apps = pd.DataFrame({"app":["A Inc", "A Ltd"], "vendor":["One", "Two"]})
        for rows in [apps, apps.iloc[::-1]]:
            self.assertEqual(p.match_vendor("A", p.build_vendor_map(rows)), p.AMBIGUOUS)
