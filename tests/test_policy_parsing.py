"""Regression checks against the four supplied synthetic policy PDFs."""
import os
from pathlib import Path
import unittest

from ingestion_pipeline.pdf_parser import parse_pdf


class PolicyParsingTests(unittest.TestCase):
    def test_all_four_policies(self):
        folder = Path(os.environ.get("POLICY_FIXTURE_DIR", str(Path.home() / "Downloads")))
        expected = {
            2023: ("12,000.00", "600.00", "1,400.00", "15,245.60", "44 Years", "₹5,00,000"),
            2024: ("18,000.00", "600.00", "0.00", "23,836.00", "45 Years", "₹10,00,000"),
            2025: ("24,000.00", "600.00", "2,600.00", "27,706.40", "46 Years", "₹10,00,000"),
            2026: ("24,000.00", "3,600.00", "2,600.00", "31,246.40", "47 Years", "₹10,00,000"),
        }
        for year, (base, loading, discount, total, age, insured) in expected.items():
            with self.subTest(year=year):
                path = folder / f"XYZ_Health_Insurance_Renewal_{year}.pdf"
                result = parse_pdf(path.read_bytes(), path.name, "regression", "document_1")
                self.assertEqual(result["extracted_pages"], 2)
                self.assertEqual(result["table_count"], 8)
                self.assertEqual([s["section_number"] for s in result["sections"]], list(range(1, 10)))
                sections = {s["section_number"]: s for s in result["sections"]}

                def table(number):
                    matches = [s for s in sections[number]["structures"] if s["type"] == "table"]
                    self.assertEqual(len(matches), 1)
                    rows = matches[0]["table_rows"]
                    self.assertTrue(all(len(r) == len(rows[0]) for r in rows))
                    return {r[0]: r[1:] for r in rows[1:]}

                self.assertEqual(table(1)["Renewal Date"], [f"01 January {year}"])
                self.assertEqual(table(2)["Age at Renewal"], [age])
                self.assertEqual(table(3)["Base Sum Insured"], [insured])
                self.assertEqual(table(4)["Restoration Benefit"], ["Opted"])
                premiums = table(5)
                self.assertEqual(len(premiums), 11)
                for key, value in (("Base Hospitalization Cover", base), ("Add: Medical Loading", loading),
                                   ("Less: Claim-Free Renewal Discount", discount), ("Total Annual Premium Payable", total)):
                    self.assertEqual(premiums[key], [value])
                self.assertEqual(table(6)["Number of Claims Registered"], ["1" if year == 2024 else "0"])
                self.assertEqual(table(7)["46–55 Years"], ["₹16,000", "₹24,000"])
                rules = table(8)
                self.assertIn("Fixed ₹600", rules["Medical Loading"][0])
                self.assertIn("otherwise Nil", rules["Claim-Free Renewal Discount"][0])
                text = "\n".join(s["text"] for s in sections[8]["structures"])
                self.assertIn("Net Premium Before Tax =", text)
                self.assertIn("Total Annual Premium =", text)
                self.assertIn("renewal premium is subject", " ".join(s["text"] for s in sections[9]["structures"]))
                for section in result["sections"]:
                    self.assertEqual(section["page_numbers"], [1 if section["section_number"] <= 4 else 2])
                    self.assertTrue(section["structures"])


if __name__ == "__main__":
    unittest.main()
