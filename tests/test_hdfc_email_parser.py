import unittest
from datetime import datetime, timezone

from hdfc_email_parser import parse_hdfc_email


UPI_DEBIT = """Dear Customer,
Greetings from HDFC Bank!
Rs.5.00 is debited from your account ending 4299 towards VPA ******4026@ybl (Sri Ravi FANCY store) on 02-12-26.
UPI transaction reference no.: 250596163366.
"""

UPI_CREDIT = """Dear Customer,
Greetings from HDFC Bank!
We're writing to inform you that Rs.2100.00 has been successfully credited to your HDFC Bank account ending in 4299.
Transaction Details:
a. Date: 01-12-26
b. Sender: GANJI DIVYA CHANDRIKA (VPA: ***************rika@ybl)
c. UPI Reference No.: 616189805913
"""

CARD_DEBIT = """Dear Customer,
Greetings from HDFC Bank!
Rs.360.00 is debited from your HDFC Bank Debit Card ending 3245 at KALYANI FILLING STATIO on 24 Dec, 2026 at 22:57:35.
"""

ATM_WITHDRAWAL = """Dear Card Holder,
Thank you for using your HDFC Bank Debit Card ending 7934 for ATM withdrawal for Rs 10000.00 in GUNTUR at MANGALAGIRI 2 on 15-05-2027 15:19:58.
"""


class HdfcEmailParserTests(unittest.TestCase):
    def public_fields(self, result):
        return {key: value for key, value in result.items() if not key.startswith("_")}

    def test_upi_debit_extracts_counterparty_and_account_without_public_vpa_or_reference(self):
        result = parse_hdfc_email("gmail-1", UPI_DEBIT)
        self.assertEqual(result["transaction_type"], "UPI")
        self.assertEqual(result["direction"], "DEBIT")
        self.assertEqual(result["amount"], 5.0)
        self.assertEqual(result["date"], "2026-12-02")
        self.assertEqual(result["description"], "SRI RAVI FANCY STORE")
        self.assertEqual(result["account_last4"], "4299")
        self.assertEqual(result["_reference_id"], "250596163366")
        self.assertNotIn("vpa", str(self.public_fields(result)).lower())
        self.assertNotIn("250596163366", str(self.public_fields(result)))

    def test_upi_credit_extracts_sender_and_account_with_private_reference_only(self):
        result = parse_hdfc_email("gmail-2", UPI_CREDIT)
        self.assertEqual(result["transaction_type"], "UPI")
        self.assertEqual(result["direction"], "CREDIT")
        self.assertEqual(result["amount"], 2100.0)
        self.assertEqual(result["date"], "2026-12-01")
        self.assertEqual(result["description"], "GANJI DIVYA CHANDRIKA")
        self.assertEqual(result["account_last4"], "4299")
        self.assertEqual(result["_reference_id"], "616189805913")
        self.assertNotIn("vpa", str(self.public_fields(result)).lower())
        self.assertNotIn("616189805913", str(self.public_fields(result)))

    def test_upi_uses_gmail_received_time_when_body_has_no_transaction_time(self):
        received_ms = int(datetime(2026, 12, 2, 9, 10, 11, tzinfo=timezone.utc).timestamp() * 1000)
        result = parse_hdfc_email("gmail-time", UPI_DEBIT, received_at_ms=received_ms)
        self.assertEqual(result["time"], "14:40:11")
        self.assertEqual(result["date"], "2026-12-02")

    def test_missing_received_time_keeps_time_empty(self):
        result = parse_hdfc_email("gmail-no-time", UPI_DEBIT)
        self.assertIsNone(result["time"])

    def test_explicit_card_and_atm_times_take_precedence(self):
        received_ms = int(datetime(2026, 12, 2, 9, 10, 11, tzinfo=timezone.utc).timestamp() * 1000)
        card = parse_hdfc_email("gmail-card", CARD_DEBIT, received_at_ms=received_ms)
        atm = parse_hdfc_email("gmail-atm", ATM_WITHDRAWAL, received_at_ms=received_ms)
        self.assertEqual(card["time"], "22:57:35")
        self.assertEqual(atm["time"], "15:19:58")

    def test_transactions_before_2026_12_01_are_excluded(self):
        old_upi_debit = UPI_DEBIT.replace("02-12-26", "30-11-26")
        old_upi_credit = UPI_CREDIT.replace("01-12-26", "30-11-26")
        old_card_debit = CARD_DEBIT.replace("24 Dec, 2026", "30 Nov, 2026")
        old_atm = ATM_WITHDRAWAL.replace("15-05-2027", "30-11-2026")
        self.assertIsNone(parse_hdfc_email("old-1", old_upi_debit))
        self.assertIsNone(parse_hdfc_email("old-2", old_upi_credit))
        self.assertIsNone(parse_hdfc_email("old-3", old_card_debit))
        self.assertIsNone(parse_hdfc_email("old-4", old_atm))

    def test_december_1_2026_is_inclusive(self):
        result = parse_hdfc_email("cutoff-1", UPI_CREDIT)
        self.assertIsNotNone(result)
        self.assertEqual(result["date"], "2026-12-01")

    def test_non_transaction_account_update_is_ignored(self):
        body = "Your account update: Rs.2100.00 successfully credited. No transaction details."
        self.assertIsNone(parse_hdfc_email("gmail-5", body))

    def test_card_credit_is_not_guessed_until_a_real_template_is_available(self):
        body = "Rs.500.00 credited to your card ending 1234."
        self.assertIsNone(parse_hdfc_email("gmail-6", body))


    def test_generic_ach_emi_debit_email_is_extracted(self):
        body = """Dear Customer,
Rs.10773.00 has been debited from HDFC Bank Account Number XXXXXXXXXX4299 towards IDFC FIRST BANK LT/0130731881 with UMRN HDFC7022304261031977 on 03-Dec-2026.
Assuring you of our best services at all times."""
        received_ms = int(datetime(2026, 12, 3, 9, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
        result = parse_hdfc_email("emi-1", body, received_at_ms=received_ms)
        self.assertIsNotNone(result)
        self.assertEqual(result["transaction_type"], "ACH")
        self.assertEqual(result["direction"], "DEBIT")
        self.assertEqual(result["amount"], 10773.0)
        self.assertEqual(result["date"], "2026-12-03")
        self.assertEqual(result["description"], "IDFC FIRST BANK LT/0130731881")
        self.assertEqual(result["account_last4"], "4299")
        self.assertEqual(result["time"], "14:30:00")
        self.assertEqual(result["_reference_id"], "HDFC7022304261031977")
        self.assertNotIn("HDFC7022304261031977", str(self.public_fields(result)))

    def test_original_hdfc_sms_ignore_keywords_reject_email_before_template_matching(self):
        ignored_phrases = (
            "is due on",
            "will be debited",
            "keep your account funded",
            "emi alert",
            "reminder",
            "avoid charges",
            "re-presentation",
        )
        for phrase in ignored_phrases:
            with self.subTest(phrase=phrase):
                self.assertIsNone(
                    parse_hdfc_email(f"ignored-{phrase}", UPI_DEBIT + " " + phrase)
                )

    def test_generic_parser_ignores_emi_due_reminder(self):
        body = "Your EMI of Rs.10773.00 will be debited towards IDFC FIRST BANK on 03-Dec-2026. Keep your account funded."
        self.assertIsNone(parse_hdfc_email("emi-reminder", body))

    def test_generic_parser_requires_explicit_transaction_date(self):
        body = "Rs.10773.00 has been debited towards IDFC FIRST BANK with UMRN HDFC7022304261031977."
        self.assertIsNone(parse_hdfc_email("emi-no-date", body))

    def test_generic_parser_accepts_inr_amount_marker(self):
        body = "INR 250.00 has been debited from account number XXXXXXX4299 towards TEST MERCHANT on 03-Dec-2026."
        result = parse_hdfc_email("inr-generic", body, received_at_ms=1796280000000)
        self.assertIsNotNone(result)
        self.assertEqual(result["amount"], 250.0)
        self.assertEqual(result["direction"], "DEBIT")

    def test_unknown_or_empty_message_is_ignored(self):
        self.assertIsNone(parse_hdfc_email("", UPI_DEBIT))
        self.assertIsNone(parse_hdfc_email("gmail-7", ""))


if __name__ == "__main__":
    unittest.main()
