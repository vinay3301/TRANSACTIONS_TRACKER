import unittest

from hdfc_email_integration import (
    load_hdfc_staging_records,
    replace_hdfc_rows_with_email,
)


HEADERS = [
    "gmail_message_id", "bank", "transaction_type", "direction", "amount",
    "transaction_date", "transaction_time", "description", "account_last4",
    "card_last4", "location", "received_at_ist", "_reference_id",
    "stage_status", "staged_at_ist",
]


class HdfcEmailOnlyTests(unittest.TestCase):
    def setUp(self):
        self.staging = [HEADERS]
        for index, (when, direction, amount, description) in enumerate([
            ("18:37:50", "DEBIT", 429.45, "K968 KFC- MANGALAGIRI KIOSK"),
            ("19:50:30", "CREDIT", 10800, "GANJI KIRAN KUMAR"),
        ]):
            self.staging.append([
                f"message-{index}", "HDFC", "UPI", direction, str(amount),
                "2026-12-02", when, description, "4299", "", "", "",
                f"ref-{index}", "PENDING", ""
            ])

    @staticmethod
    def mapper(value):
        return value.upper()

    def test_only_staged_email_rows_remain_after_cutoff(self):
        records = load_hdfc_staging_records(self.staging)
        existing = [
            ["02/12", "18:37:47", "ONLINE", -429.45, "K968 KFC- MANGALAGIRI KIOSK", "", "HDFC"],
            ["02/12", "18:37:51", "ONLINE", -429.45, "K968 KFC- MANGALAGIRI KIO", "", "HDFC"],
            ["02/12", "19:50:28", "ONLINE", 10800, "GANJI KIRAN KUMAR", "", "HDFC"],
            ["02/12", "19:50:31", "ONLINE", 10800, "*30-3@AXL", "", "HDFC"],
            ["30/11", "10:00:00", "ONLINE", -100, "OLD HDFC SMS", "", "HDFC"],
            ["02/12", "20:00:00", "ONLINE", -20, "BOB SMS", "", "BOB"],
        ]
        rows, counts = replace_hdfc_rows_with_email(
            existing, records, 2026, 12, self.mapper
        )
        self.assertEqual(counts, {"removed_existing_hdfc_rows": 4, "email_rows": 2})
        self.assertEqual(len([r for r in rows if r[6] == "HDFC"]), 3)
        self.assertEqual([r for r in rows if r[6] == "HDFC"][0][0], "30/11")
        self.assertEqual([r for r in rows if r[6] == "HDFC"][1][4], "K968 KFC- MANGALAGIRI KIOSK")
        self.assertEqual([r for r in rows if r[6] == "HDFC"][2][4], "GANJI KIRAN KUMAR")
        self.assertEqual(len([r for r in rows if r[6] == "BOB"]), 1)

    def test_duplicate_old_sms_rows_are_removed_and_replaced_by_one_email_row(self):
        records = load_hdfc_staging_records(self.staging[:2])
        old_rows = [
            ["02/12", "18:37:47", "ONLINE", -429.45, "KFC KIOSK", "FOOD/DRINKS", "HDFC"],
            ["02/12", "18:37:51", "ONLINE", -429.45, "KFC KIO", "", "HDFC"],
        ]
        rows, counts = replace_hdfc_rows_with_email(
            old_rows, records, 2026, 12, self.mapper
        )
        self.assertEqual(counts["removed_existing_hdfc_rows"], 2)
        self.assertEqual(counts["email_rows"], 1)
        self.assertEqual(len(rows), 1)
        # Ambiguous legacy rows do not arbitrarily donate a tag.
        self.assertEqual(rows[0][5], "")

    def test_repeat_run_is_idempotent(self):
        records = load_hdfc_staging_records(self.staging)
        first, _ = replace_hdfc_rows_with_email([], records, 2026, 12, self.mapper)
        second, counts = replace_hdfc_rows_with_email(first, records, 2026, 12, self.mapper)
        self.assertEqual(counts["removed_existing_hdfc_rows"], 2)
        self.assertEqual(len(second), 2)
        self.assertEqual(second, first)


    def test_pre_cutoff_hdfc_and_bob_rows_are_preserved(self):
        records = load_hdfc_staging_records(self.staging)
        rows = [
            ["30/11", "10:00:00", "ONLINE", -100, "HISTORIC HDFC", "", "HDFC"],
            ["02/12", "20:00:00", "ONLINE", -20, "BOB SMS", "", "BOB"],
        ]
        rebuilt, _ = replace_hdfc_rows_with_email(rows, records, 2026, 12, self.mapper)
        self.assertIn(rows[0], rebuilt)
        self.assertIn(rows[1], rebuilt)

    def test_empty_staging_sheet_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "has no transaction rows"):
            load_hdfc_staging_records([])

    def test_header_only_staging_sheet_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "has no transaction rows"):
            load_hdfc_staging_records([HEADERS])

    def test_staging_with_no_eligible_post_cutoff_hdfc_email_fails_closed(self):
        row = self.staging[1].copy()
        row[5] = "2026-11-30"
        with self.assertRaisesRegex(ValueError, "no eligible post-cutoff"):
            load_hdfc_staging_records([HEADERS, row])

    def test_missing_transaction_time_fails_closed(self):
        row = self.staging[1].copy()
        row[6] = ""
        with self.assertRaisesRegex(ValueError, "Missing or invalid HDFC transaction time"):
            load_hdfc_staging_records([HEADERS, row])

    def test_out_of_range_transaction_time_fails_closed(self):
        row = self.staging[1].copy()
        row[6] = "25:70:99"
        with self.assertRaisesRegex(ValueError, "Missing or invalid HDFC transaction time"):
            load_hdfc_staging_records([HEADERS, row])

    def test_non_finite_amount_fails_closed(self):
        row = self.staging[1].copy()
        row[4] = "nan"
        with self.assertRaisesRegex(ValueError, "Invalid HDFC staging direction or amount"):
            load_hdfc_staging_records([HEADERS, row])

    def test_duplicate_message_ids_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Duplicate Gmail staging message ID"):
            load_hdfc_staging_records([HEADERS, self.staging[1], self.staging[1]])

    def test_invalid_staging_schema_fails_closed(self):
        with self.assertRaises(ValueError):
            load_hdfc_staging_records([["wrong", "header"]])


if __name__ == "__main__":
    unittest.main()
