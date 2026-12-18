"""The content validator, rule by rule. Deterministic, standard library only."""
import hashlib
import json
import unittest

from content_helpers import BANNER, BASELINE

from app.content_validate import validate


def doc(**changes):
    """The baseline document with some entries replaced. A value of None removes the entry."""
    data = json.loads(BASELINE)
    for key, text in changes.items():
        if text is None:
            del data["entries"][key]
        else:
            data["entries"][key] = text
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class ValidatorTest(unittest.TestCase):
    def assertFails(self, text, fragment):
        result = validate(text, BASELINE)
        self.assertFalse(result["passed"], result)
        self.assertTrue(any(fragment in f for f in result["failures"]), result["failures"])
        return result

    def test_shipped_file_has_four_to_six_entries_and_validates_against_itself(self):
        data = json.loads(BASELINE)
        self.assertEqual({"version", "locale", "entries"}, set(data))
        self.assertEqual((1, "en"), (data["version"], data["locale"]))
        self.assertTrue(4 <= len(data["entries"]) <= 6)
        self.assertIn("{threshold}", BASELINE)
        self.assertIn("{fee}", BASELINE)
        result = validate(BASELINE, BASELINE)
        self.assertEqual({"passed": True, "failures": []}, {k: result[k] for k in ("passed", "failures")})

    def test_good_edit_passes_and_reports_the_hash_of_the_text(self):
        text = doc(free_delivery_banner=BANNER)
        result = validate(text, BASELINE)
        self.assertEqual({"passed", "failures", "hash"}, set(result))
        self.assertTrue(result["passed"], result)
        self.assertEqual([], result["failures"])
        self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), result["hash"])

    def test_same_input_gives_the_same_result(self):
        text = doc(free_delivery_banner="Now only €5 <b>today</b> {discount}")
        self.assertEqual(validate(text, BASELINE), validate(text, BASELINE))

    def test_invalid_json(self):
        result = self.assertFails('{"version": 1, "locale": "en", "entries": {', "not valid JSON")
        self.assertEqual(64, len(result["hash"]))
        self.assertFails("", "not valid JSON")

    def test_non_text_input_is_a_failure_not_a_crash(self):
        self.assertFalse(validate(None, BASELINE)["passed"])
        self.assertFalse(validate(doc(), None)["passed"])
        self.assertFalse(validate(doc(), "{broken")["passed"])

    def test_removed_key(self):
        self.assertFails(doc(delivery_fee_note=None), "missing entry")

    def test_added_key(self):
        self.assertFails(doc(flash_sale="Everything must go."), "unexpected entry")

    def test_duplicate_key(self):
        text = BASELINE.replace('"entries": {', '"entries": {"free_delivery_banner": "Free delivery.",', 1)
        self.assertNotEqual(text, BASELINE)
        self.assertFails(text, "duplicate key")

    def test_changed_structure(self):
        self.assertFails(json.dumps(["free delivery"]), "structure")
        data = json.loads(BASELINE)
        self.assertFails(json.dumps({**data, "theme": "dark"}), "structure")
        self.assertFails(json.dumps({**data, "version": 2}), "version")
        self.assertFails(json.dumps({**data, "locale": "de"}), "locale")
        self.assertFails(json.dumps({**data, "entries": list(data["entries"].values())}), "structure")
        self.assertFails(doc(free_delivery_banner={"text": "Free delivery."}), "must be text")
        self.assertFails(doc(free_delivery_banner=True), "must be text")

    def test_empty_text(self):
        self.assertFails(doc(free_delivery_reached=""), "empty")
        self.assertFails(doc(free_delivery_reached="   "), "empty")

    def test_over_two_hundred_characters(self):
        self.assertTrue(validate(doc(free_delivery_reached="a" * 200), BASELINE)["passed"])
        self.assertFails(doc(free_delivery_reached="a" * 201), "longer than 200")

    def test_digits(self):
        self.assertFails(doc(free_delivery_banner="Free delivery over 60. Spend {threshold}."), "digit")
        self.assertFails(doc(free_delivery_banner="Free delivery over ６０. Spend {threshold}."), "digit")
        self.assertFails(doc(free_delivery_banner="Half price ½ today. Spend {threshold}."), "digit")

    def test_currency_symbols(self):
        for symbol in "€$£¥":
            self.assertFails(doc(free_delivery_banner=f"Spend {symbol}{{threshold}} for free delivery."), "currency")

    def test_unknown_placeholder(self):
        self.assertFails(doc(free_delivery_banner="Spend {threshold} and save {discount}."), "unknown placeholder")
        self.assertFails(doc(free_delivery_banner="Spend {{threshold}} for free delivery."), "unknown placeholder")
        self.assertFails(doc(free_delivery_banner="Spend {threshold} for free delivery }."), "unknown placeholder")
        self.assertFails(doc(free_delivery_banner="Spend {Threshold} or {threshold}."), "unknown placeholder")

    def test_known_placeholder_may_be_added(self):
        self.assertTrue(validate(doc(free_delivery_reached="Free delivery from {threshold} is yours."), BASELINE)["passed"])

    def test_dropped_placeholder(self):
        self.assertFails(doc(free_delivery_banner="Free delivery on big orders."), "dropped placeholder {threshold}")
        result = self.assertFails(doc(delivery_fee_note="Delivery costs extra on small orders."), "dropped placeholder {fee}")
        self.assertTrue(any("dropped placeholder {threshold}" in f for f in result["failures"]))

    def test_markup_characters(self):
        for text in ("<b>Free</b> delivery from {threshold}.", "Free delivery from {threshold} & more.",
                     "**Free** delivery from {threshold}.", "[Free delivery](x) from {threshold}.",
                     "Free delivery from `{threshold}`.", "# Free delivery from {threshold}",
                     "Free delivery from {threshold}.\nSecond line."):
            self.assertFails(doc(free_delivery_banner=text), "markup")

    def test_every_failure_names_its_entry_and_all_are_reported(self):
        result = validate(doc(free_delivery_banner="<b>€60</b>", free_delivery_reached=""), BASELINE)
        self.assertFalse(result["passed"])
        banner = [f for f in result["failures"] if f.startswith("free_delivery_banner:")]
        self.assertGreaterEqual(len(banner), 4)  # digit, currency, markup, dropped placeholder
        self.assertTrue(any(f.startswith("free_delivery_reached:") for f in result["failures"]))


if __name__ == "__main__":
    unittest.main()
