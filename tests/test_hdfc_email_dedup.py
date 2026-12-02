import unittest

from hdfc_email_dedup import extract_reference_id, find_sms_duplicate_index


class HdfcEmailDedupTests(unittest.TestCase):
    def setUp(self):
        self.email = {
            "bank": "HDFC", "date": "2026-12-02", "time": "14:40:11",
            "direction": "DEBIT", "amount": 500.0,
            "description": "KUNCHAKARLA ANAND", "account_last4": "4299",
            "_reference_id": "250596163366",
        }

    def sms(self, **updates):
        record = {
            "bank": "HDFC", "date": "2026-12-02", "time": "14:32:00",
            "direction": "DEBIT", "amt": -500.0,
            "purpose": "KUNCHAKARLA ANAND", "account_last4": "4299",
            "_reference_id": "250596163366",
        }
        record.update(updates)
        return record

    def test_extracts_hdfc_upi_reference_variants(self):
        self.assertEqual(extract_reference_id("UPI transaction reference no.: 250596163366"), "250596163366")
        self.assertEqual(extract_reference_id("UPI Reference No.: 616189805913"), "616189805913")
        self.assertEqual(extract_reference_id("UPI RRN: 316857663166"), "316857663166")
        self.assertIsNone(extract_reference_id("account ending 4299"))

    def test_exact_reference_matches_even_when_received_times_differ(self):
        self.assertEqual(find_sms_duplicate_index(self.email, [self.sms()]), 0)

    def test_different_references_never_match_on_same_amount_and_description(self):
        self.assertIsNone(find_sms_duplicate_index(self.email, [self.sms(_reference_id="DIFFERENT123456")]))

    def test_fallback_requires_exact_description_and_close_time(self):
        candidate = self.sms(_reference_id=None, time="14:41:00")
        self.assertEqual(find_sms_duplicate_index(self.email, [candidate]), 0)
        far_candidate = self.sms(_reference_id=None, time="16:00:00")
        self.assertIsNone(find_sms_duplicate_index(self.email, [far_candidate]))

    def test_fallback_refuses_ambiguous_identical_transactions(self):
        first = self.sms(_reference_id=None, time="14:41:00")
        second = self.sms(_reference_id=None, time="14:42:00")
        self.assertIsNone(find_sms_duplicate_index(self.email, [first, second]))

    def test_no_time_means_no_weak_fallback(self):
        candidate = self.sms(_reference_id=None, time="")
        self.assertIsNone(find_sms_duplicate_index(self.email, [candidate]))

    def test_date_amount_direction_and_account_must_agree(self):
        self.assertIsNone(find_sms_duplicate_index(self.email, [self.sms(date="2026-12-03")]))
        self.assertIsNone(find_sms_duplicate_index(self.email, [self.sms(amt=-501.0)]))
        self.assertIsNone(find_sms_duplicate_index(self.email, [self.sms(direction="CREDIT")]))
        self.assertIsNone(find_sms_duplicate_index(self.email, [self.sms(account_last4="1111")]))

    def test_reference_metadata_is_only_used_for_matching(self):
        self.assertEqual(find_sms_duplicate_index(self.email, [self.sms()]), 0)
        self.assertEqual(set(self.email) - {"_reference_id"}, {
            "bank", "date", "time", "direction", "amount", "description", "account_last4"
        })


if __name__ == "__main__":
    unittest.main()
