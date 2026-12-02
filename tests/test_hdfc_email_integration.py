import unittest

from hdfc_email_integration import (
    load_hdfc_staging_records,
    replace_hdfc_sms_rows_with_email,
    email_covers_sms_item,
)


HEADERS = [
    "gmail_message_id", "bank", "transaction_type", "direction", "amount",
    "transaction_date", "transaction_time", "description", "account_last4",
    "card_last4", "location", "received_at_ist", "_reference_id", "stage_status", "staged_at_ist",
]


class HdfcEmailIntegrationTests(unittest.TestCase):
    @staticmethod
    def map_purpose(value):
        if value == "NAGA BHADRAVATHI MUNAGALA":
            return "HOUSEHOLD EXPENSES STORE"
        return value.upper()

    def setUp(self):
        self.staging = [HEADERS]
        self.sms_rows = []
        # Synthetic fixtures mirror the observed 13-row reconciliation:
        # unique date/amount/direction/time matches, including a 15-second edge.
        fixtures = [
            ("09:31:57", "DEBIT", 25, "INDLA CHINNI", "09:31:56", -25, "INDLA CHINNI FOR FOOD/DRINKS"),
            ("09:40:40", "DEBIT", 25, "MR SIMHADRI PAVAN KUMAR", "09:40:43", -25, "MR SIMHADRI PAVAN KUMAR FOR CAB"),
            ("11:38:56", "DEBIT", 35, "7200", "11:38:56", -35, "7200 FOR CAB"),
            ("13:46:44", "DEBIT", 44, "NAGA BHADRAVATHI MUNAGALA", "13:46:48", -44, "HOUSEHOLD EXPENSES STORE"),
            ("19:19:41", "DEBIT", 26, "SIKHA PRASHANTH", "19:19:43", -26, "SIKHA PRASHANTH"),
            ("20:15:30", "CREDIT", 300, "KUNCHAKARLA ANAND", "20:15:33", 300, "HDFC BANK A/C XX4299"),
            ("20:18:35", "CREDIT", 200, "KUNCHAKARLA ANAND", "20:18:36", 200, "HDFC BANK A/C XX4299"),
            ("20:21:00", "DEBIT", 200, "GANDIKOTA SWAPNA", "20:21:15", -200, "GANDIKOTA SWAPNA"),
            ("22:12:46", "CREDIT", 2100, "KINNERA NAGALAKSHMI", "22:12:47", 2100, "HDFC BANK A/C XX4299"),
            ("23:53:58", "CREDIT", 2100, "GANJI DIVYA CHANDRIKA", "23:54:00", 2100, "HDFC BANK A/C XX4299"),
            ("04:41:14", "DEBIT", 2100, "BAJAJ FINANCE LTD", "04:41:15", -2100, "BAJAJ FINANCE LTD"),
            ("11:33:27", "DEBIT", 500, "KUNCHAKARLA ANAND", "11:33:26", -500, "KUNCHAKARLA ANAND"),
            ("12:04:52", "DEBIT", 5, "SRI RAVI FANCY STORE", "12:05:00", -5, "SRI RAVI FANCY STORE"),
        ]
        for index, (email_time, direction, amount, description, sms_time, sms_amount, sms_purpose) in enumerate(fixtures):
            self.staging.append([
                f"synthetic-message-{index}", "HDFC", "UPI", direction, str(amount),
                "2026-12-01" if index < 10 else "2026-12-02", email_time,
                description, "4299", "", "", "", f"synthetic-ref-{index}", "PENDING", ""
            ])
            self.sms_rows.append([
                "01/12" if index < 10 else "02/12", sms_time, "ONLINE",
                sms_amount, sms_purpose, "FOOD/DRINKS" if index == 0 else "",
                "HDFC"
            ])

    def test_all_13_december_sms_rows_are_replaced_by_email_rows(self):
        records = load_hdfc_staging_records(self.staging)
        replaced, counts = replace_hdfc_sms_rows_with_email(
            self.sms_rows, records, 2026, 12, self.map_purpose
        )
        self.assertEqual(counts, {"replaced": 13, "added": 0, "ambiguous": 0})
        self.assertEqual(len(replaced), 13)
        self.assertEqual(replaced[0][1], "09:31:57")
        self.assertEqual(replaced[0][4], "INDLA CHINNI")
        self.assertEqual(replaced[0][5], "FOOD/DRINKS")
        self.assertEqual(replaced[5][4], "KUNCHAKARLA ANAND")
        self.assertEqual(replaced[8][4], "KINNERA NAGALAKSHMI")
        self.assertEqual(replaced[0][3], -25)
        self.assertEqual(replaced[5][3], 300)

    def test_repeated_run_replaces_same_email_rows_without_adding_duplicates(self):
        records = load_hdfc_staging_records(self.staging)
        first, first_counts = replace_hdfc_sms_rows_with_email(
            self.sms_rows, records, 2026, 12, self.map_purpose
        )
        second, second_counts = replace_hdfc_sms_rows_with_email(
            first, records, 2026, 12, self.map_purpose
        )
        self.assertEqual(first_counts["replaced"], 13)
        self.assertEqual(second_counts["replaced"], 13)
        self.assertEqual(len(second), 13)


    def test_staged_email_covers_only_matching_hdfc_sms_xml_items(self):
        from datetime import datetime
        records = load_hdfc_staging_records(self.staging)
        for index, record in enumerate(records):
            sms_row = self.sms_rows[index]
            day, month = (int(part) for part in sms_row[0].split("/"))
            sms_item = {
                "bank": "HDFC",
                "dt_obj": datetime(2026, month, day),
                "time": sms_row[1],
                "amt": sms_row[3],
                "purpose": sms_row[4],
            }
            self.assertTrue(email_covers_sms_item(sms_item, records, self.map_purpose))
        unmatched = {
            "bank": "HDFC",
            "dt_obj": datetime(2026, 12, 2),
            "time": "18:00:00",
            "amt": -999,
            "purpose": "UNKNOWN",
        }
        self.assertFalse(email_covers_sms_item(unmatched, records, self.map_purpose))

    def test_unmatched_email_is_added_without_private_metadata(self):
        records = load_hdfc_staging_records(self.staging[:1] + [self.staging[1]])
        rows, counts = replace_hdfc_sms_rows_with_email(
            [], records, 2026, 12, lambda value: value.upper()
        )
        self.assertEqual(counts["added"], 1)
        self.assertEqual(len(rows[0]), 7)
        self.assertNotIn("synthetic-message-0", str(rows))
        self.assertNotIn("synthetic-ref-0", str(rows))


    def test_unmatched_email_without_time_fails_closed(self):
        staging_row = self.staging[1].copy()
        staging_row[0] = "synthetic-no-time"
        staging_row[6] = ""
        records = load_hdfc_staging_records([HEADERS, staging_row])
        with self.assertRaisesRegex(ValueError, "no usable transaction time"):
            replace_hdfc_sms_rows_with_email(
                [], records, 2026, 12, self.map_purpose
            )

    def test_old_dates_are_ignored_and_bob_is_ignored(self):
        old = self.staging[1].copy()
        old[0], old[5] = "old-message", "2026-11-30"
        bob = self.staging[1].copy()
        bob[0], bob[1] = "bob-message", "BOB"
        records = load_hdfc_staging_records([HEADERS, old, bob])
        self.assertEqual(records, [])

    def test_invalid_header_fails_closed(self):
        with self.assertRaises(ValueError):
            load_hdfc_staging_records([["wrong", "header"]])

    def test_ambiguous_sms_candidates_fail_closed(self):
        records = load_hdfc_staging_records(self.staging[:2])
        duplicate_sms = self.sms_rows[:1] * 2
        with self.assertRaises(ValueError):
            replace_hdfc_sms_rows_with_email(
                duplicate_sms, records, 2026, 12, lambda value: value.upper()
            )


if __name__ == "__main__":
    unittest.main()
