import unittest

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
    def test_upi_debit_extracts_counterparty_and_account_without_vpa_or_reference(self):
        result = parse_hdfc_email("gmail-1", UPI_DEBIT)
        self.assertEqual(result["transaction_type"], "UPI")
        self.assertEqual(result["direction"], "DEBIT")
        self.assertEqual(result["amount"], 5.0)
        self.assertEqual(result["date"], "2026-12-02")
        self.assertEqual(result["description"], "SRI RAVI FANCY STORE")
        self.assertEqual(result["account_last4"], "4299")
        self.assertNotIn("vpa", str(result).lower())
        self.assertNotIn("250596163366", str(result))

    def test_upi_credit_extracts_sender_and_account_without_vpa_or_reference(self):
        result = parse_hdfc_email("gmail-2", UPI_CREDIT)
        self.assertEqual(result["transaction_type"], "UPI")
        self.assertEqual(result["direction"], "CREDIT")
        self.assertEqual(result["amount"], 2100.0)
        self.assertEqual(result["date"], "2026-12-01")
        self.assertEqual(result["description"], "GANJI DIVYA CHANDRIKA")
        self.assertEqual(result["account_last4"], "4299")
        self.assertNotIn("vpa", str(result).lower())
        self.assertNotIn("616189805913", str(result))

    def test_card_debit_extracts_merchant_card_and_timestamp(self):
        result = parse_hdfc_email("gmail-3", CARD_DEBIT)
        self.assertEqual(result["transaction_type"], "CARD")
        self.assertEqual(result["direction"], "DEBIT")
        self.assertEqual(result["amount"], 360.0)
        self.assertEqual(result["date"], "2026-12-24")
        self.assertEqual(result["time"], "22:57:35")
        self.assertEqual(result["description"], "KALYANI FILLING STATIO")
        self.assertEqual(result["card_last4"], "3245")

    def test_atm_withdrawal_extracts_amount_atm_card_and_location(self):
        result = parse_hdfc_email("gmail-4", ATM_WITHDRAWAL)
        self.assertEqual(result["transaction_type"], "ATM_WITHDRAWAL")
        self.assertEqual(result["direction"], "DEBIT")
        self.assertEqual(result["amount"], 10000.0)
        self.assertEqual(result["date"], "2027-05-15")
        self.assertEqual(result["time"], "15:19:58")
        self.assertEqual(result["description"], "ATM CASH WITHDRAWAL - MANGALAGIRI 2")
        self.assertEqual(result["card_last4"], "7934")
        self.assertEqual(result["location"], "GUNTUR")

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
        on_cutoff = UPI_CREDIT.replace("01-12-26", "01-12-26")
        result = parse_hdfc_email("cutoff-1", on_cutoff)
        self.assertIsNotNone(result)
        self.assertEqual(result["date"], "2026-12-01")

    def test_non_transaction_account_update_is_ignored(self):
        body = "Your account update: Rs.2100.00 successfully credited. No transaction details."
        self.assertIsNone(parse_hdfc_email("gmail-5", body))

    def test_card_credit_is_not_guessed_until_a_real_template_is_available(self):
        body = "Rs.500.00 credited to your card ending 1234."
        self.assertIsNone(parse_hdfc_email("gmail-6", body))

    def test_unknown_or_empty_message_is_ignored(self):
        self.assertIsNone(parse_hdfc_email("", UPI_DEBIT))
        self.assertIsNone(parse_hdfc_email("gmail-7", ""))


if __name__ == "__main__":
    unittest.main()
