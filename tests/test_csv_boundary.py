"""Regression checks for spreadsheet downloads, independent of Streamlit."""
import csv
import io
import unittest

import pandas as pd

from valueos.report import safe_csv


def rows(frame):
    data = safe_csv(frame)
    text = data.decode() if isinstance(data, bytes) else data
    return list(csv.reader(io.StringIO(text, newline="")))


class DownloadTests(unittest.TestCase):
    def test_headers_and_hidden_prefixes(self):
        values = ["  =1+1", "\ufeff@name", "\u200b+SUM(1)", "\tword", "\n=1", "\rtext", "－2+3"]
        out = rows(pd.DataFrame({"=heading": values}))
        self.assertEqual(out[0], ["'=heading"])
        self.assertEqual([row[0] for row in out[1:]], ["'" + v for v in values])

    def test_csv_boundaries_and_numeric_values(self):
        frame = pd.DataFrame([['a,b"c', -2, "a\rb", -1.5]], columns=["a", "b", "c", "d"])
        self.assertEqual(rows(frame)[1], ['a,b"c', '-2', 'a\rb', '-1.5'])

    def test_duplicate_labels_do_not_hide_cells_or_mutate_source(self):
        frame = pd.DataFrame([["=1", "@x"]], columns=["same", "same"])
        self.assertEqual(rows(frame), [["same", "same"], ["'=1", "'@x"]])
        self.assertEqual(frame.iloc[0].tolist(), ["=1", "@x"])
