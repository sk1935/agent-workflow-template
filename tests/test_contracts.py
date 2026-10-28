import json
from pathlib import Path
import unittest

try:
    from jsonschema import Draft202012Validator, FormatChecker
except ImportError:
    Draft202012Validator = None


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(Draft202012Validator is None, "Install .[dev] for JSON Schema checks")
class ContractTests(unittest.TestCase):
    def test_examples_match_all_schemas(self):
        for path in (ROOT / "schemas").glob("*.schema.json"):
            with self.subTest(schema=path.name):
                schema = json.loads(path.read_text(encoding="utf-8"))
                Draft202012Validator.check_schema(schema)
                example = ROOT / "examples" / "contracts" / path.name.replace(".schema", "")
                Draft202012Validator(schema, format_checker=FormatChecker()).validate(json.loads(example.read_text(encoding="utf-8")))

    def test_confirmed_receipt_needs_digest(self):
        schema = json.loads((ROOT / "schemas" / "receipt.schema.json").read_text())
        example = json.loads((ROOT / "examples" / "contracts" / "receipt.json").read_text())
        del example["sha256"]
        self.assertTrue(list(Draft202012Validator(schema).iter_errors(example)))

    def test_event_timestamp_requires_timezone(self):
        schema = json.loads((ROOT / "schemas" / "event.schema.json").read_text())
        example = json.loads((ROOT / "examples" / "contracts" / "event.json").read_text())
        example["occurred_at"] = "2026-01-01T09:00:00"
        self.assertTrue(list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(example)))


class CommunicationFixtureTests(unittest.TestCase):
    def test_cases_have_paired_languages_and_explicit_fictional_origin(self):
        fixture = json.loads((ROOT / "examples" / "communication" / "cases.json").read_text(encoding="utf-8"))
        self.assertEqual("fictional", fixture["sample_origin"])
        for case in fixture["cases"]:
            with self.subTest(case=case["id"]):
                self.assertTrue(case["facts"])
                self.assertEqual({"en", "zh-CN"}, set(case["reply"]))
                self.assertEqual({"en", "zh-CN"}, set(case["review"]))


if __name__ == "__main__":
    unittest.main()
