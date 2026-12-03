import os
import unittest
from unittest.mock import Mock, patch

import requests

from hdfc_staging_client import stage_hdfc_emails_before_update


class HdfcStagingClientTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_missing_configuration_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "not configured"):
            stage_hdfc_emails_before_update()

    @patch.dict(os.environ, {
        "HDFC_STAGING_WEB_APP_URL": "https://script.google.com/macros/s/test/exec",
        "HDFC_STAGING_WEB_APP_TOKEN": "test-token",
    }, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_successful_response_returns_only_aggregate_counts(self, post):
        response = Mock()
        response.json.return_value = {
            "ok": True, "scanned": 5, "newly_staged": 2,
            "unsupported_or_pre_cutoff": 1, "already_staged_skipped": 2,
        }
        post.return_value = response

        result = stage_hdfc_emails_before_update()

        self.assertEqual(result["newly_staged"], 2)
        self.assertEqual(result["already_staged_skipped"], 2)
        self.assertEqual(post.call_args.kwargs["json"]["token"], "test-token")
        self.assertEqual(post.call_args.kwargs["timeout"], (10, 120))

    @patch.dict(os.environ, {
        "HDFC_STAGING_WEB_APP_URL": "https://script.google.com/macros/s/test/exec",
        "HDFC_STAGING_WEB_APP_TOKEN": "test-token",
    }, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_rejected_response_fails_closed(self, post):
        response = Mock()
        response.json.return_value = {"ok": False, "error": "unauthorized"}
        post.return_value = response
        with self.assertRaisesRegex(RuntimeError, "not confirmed successful"):
            stage_hdfc_emails_before_update()

    @patch.dict(os.environ, {
        "HDFC_STAGING_WEB_APP_URL": "https://script.google.com/macros/s/test/exec",
        "HDFC_STAGING_WEB_APP_TOKEN": "test-token",
    }, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_http_error_reports_status_and_sanitised_body(self, post):
        response = Mock()
        response.status_code = 403
        response.reason = "Forbidden"
        response.headers = {"Content-Type": "text/html; charset=UTF-8"}
        response.text = (
            "<html>Access denied for test-token; contact user@example.com; "
            "account 1234567890</html>"
        )
        http_error = requests.HTTPError("403 Client Error", response=response)
        post.return_value.raise_for_status.side_effect = http_error
        post.return_value = response
        response.raise_for_status.side_effect = http_error

        with self.assertRaises(RuntimeError) as raised:
            stage_hdfc_emails_before_update()

        message = str(raised.exception)
        self.assertIn("HTTP 403 Forbidden", message)
        self.assertIn("text/html", message)
        self.assertIn("Access denied", message)
        self.assertNotIn("test-token", message)
        self.assertNotIn("user@example.com", message)
        self.assertNotIn("1234567890", message)
        self.assertIn("[email]", message)
        self.assertIn("[number]", message)
        self.assertIn("Monthly transaction updates were not started", message)

    @patch.dict(os.environ, {
        "HDFC_STAGING_WEB_APP_URL": "https://script.google.com/macros/s/test/exec",
        "HDFC_STAGING_WEB_APP_TOKEN": "test-token",
    }, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_transport_failure_fails_closed_without_secret(self, post):
        post.side_effect = requests.Timeout()
        with self.assertRaisesRegex(RuntimeError, "No HTTP response was available"):
            stage_hdfc_emails_before_update()


if __name__ == "__main__":
    unittest.main()
