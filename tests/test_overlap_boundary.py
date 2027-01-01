import unittest
import warnings

import pandas as pd

from valueos.portfolio import eligible_claims


class ClaimGroups(unittest.TestCase):
    def claims(self, groups):
        return pd.DataFrame(dict(
            claim_id=["C1", "C2", "C3"], app="Example", status="approved",
            evidence_class="measured", benefit_type="cash_savings",
            annual_amount=[10, 30, 20], overlap_group=groups,
        ))

    def test_null_numeric_groups_are_independent(self):
        frame = self.claims(pd.Series([None, None, None], dtype="float64"))
        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            result = eligible_claims(frame)
        self.assertEqual(result.counted.tolist(), [True, True, True])
        self.assertTrue(frame.overlap_group.isna().all())

    def test_overlap_is_resolved_by_row_even_when_input_labels_repeat(self):
        frame = self.claims([" alpha ", "alpha", None])
        frame.index = pd.Index([7, 7, 7], name="source")
        result = eligible_claims(frame)
        self.assertEqual(result.counted.tolist(), [False, True, True])
        self.assertEqual(result.loc[result.counted, "annual_amount"].sum(), 50)
        self.assertIn("C2", result.note.iloc[0])
        pd.testing.assert_index_equal(frame.index, result.index)

    def test_nullable_integer_groups(self):
        result = eligible_claims(self.claims(pd.Series([1, 1, None], dtype="Int64")))
        self.assertEqual(result.counted.tolist(), [False, True, True])
