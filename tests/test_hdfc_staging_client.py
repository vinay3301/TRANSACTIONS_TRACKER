import os
import unittest
from unittest.mock import Mock, patch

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
    def test_http_failure_fails_closed(self, post):
        import requests
        post.side_effect = requests.Timeout()
        with self.assertRaisesRegex(RuntimeError, "request failed"):
            stage_hdfc_emails_before_update()


if __name__ == "__main__":
    unittest.main()
