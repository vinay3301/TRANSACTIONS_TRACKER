import os
import unittest
from unittest.mock import Mock, call, patch

import requests

from hdfc_staging_client import stage_hdfc_emails_before_update


ENV = {
    "HDFC_STAGING_WEB_APP_URL": "https://script.google.com/macros/s/test/exec",
    "HDFC_STAGING_WEB_APP_TOKEN": "test-token",
}


def success_response():
    response = Mock()
    response.json.return_value = {
        "ok": True, "scanned": 5, "newly_staged": 2,
        "unsupported_or_pre_cutoff": 1, "already_staged_skipped": 2,
    }
    return response


def http_error(status, reason="Error", body=""):
    response = Mock()
    response.status_code = status
    response.reason = reason
    response.headers = {"Content-Type": "text/html; charset=UTF-8"}
    response.text = body
    response.content = body.encode("utf-8")
    error = requests.HTTPError(f"{status} Client Error", response=response)
    response.raise_for_status.side_effect = error
    return response


class HdfcStagingClientTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_missing_configuration_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "not configured"):
            stage_hdfc_emails_before_update()

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_successful_response_returns_only_aggregate_counts(self, post):
        post.return_value = success_response()

        result = stage_hdfc_emails_before_update()

        self.assertEqual(result["newly_staged"], 2)
        self.assertEqual(result["already_staged_skipped"], 2)
        self.assertEqual(post.call_args.kwargs["json"]["token"], "test-token")
        self.assertEqual(post.call_args.kwargs["timeout"], (10, 120))
        post.assert_called_once()

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_rejected_response_fails_closed(self, post):
        response = Mock()
        response.json.return_value = {"ok": False, "error": "unauthorized"}
        post.return_value = response
        with self.assertRaisesRegex(RuntimeError, "not confirmed successful"):
            stage_hdfc_emails_before_update()
        post.assert_called_once()

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.time.sleep")
    @patch("hdfc_staging_client.requests.post")
    def test_transient_http_error_retries_then_succeeds(self, post, sleep):
        post.side_effect = [http_error(503, "Unavailable"), success_response()]

        result = stage_hdfc_emails_before_update()

        self.assertEqual(result["newly_staged"], 2)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(5)

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.time.sleep")
    @patch("hdfc_staging_client.requests.post")
    def test_all_transient_http_retries_are_bounded(self, post, sleep):
        post.side_effect = [
            http_error(503, "Unavailable"),
            http_error(502, "Bad Gateway"),
            http_error(500, "Internal Server Error"),
            http_error(429, "Too Many Requests"),
        ]

        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            stage_hdfc_emails_before_update()

        self.assertEqual(post.call_count, 4)  # Initial request + 3 retries.
        self.assertEqual(
            [item.args[0] for item in sleep.call_args_list],
            [5, 15, 30],
        )

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.time.sleep")
    @patch("hdfc_staging_client.requests.post")
    def test_permanent_http_error_does_not_retry_or_leak_secret(self, post, sleep):
        post.side_effect = [http_error(403, "Forbidden", "<html>Access denied</html>")]

        with self.assertRaises(RuntimeError) as raised:
            stage_hdfc_emails_before_update()

        message = str(raised.exception)
        self.assertIn("HTTP 403 Forbidden", message)
        self.assertIn("text/html", message)
        self.assertIn("response-summary=access denied", message)
        self.assertNotIn("test-token", message)
        self.assertIn("response-bytes=", message)
        self.assertIn("Monthly transaction updates were not started", message)
        post.assert_called_once()
        sleep.assert_not_called()

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.time.sleep")
    @patch("hdfc_staging_client.requests.post")
    def test_timeout_retries_then_succeeds(self, post, sleep):
        post.side_effect = [requests.Timeout(), success_response()]

        result = stage_hdfc_emails_before_update()

        self.assertEqual(result["newly_staged"], 2)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(5)

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.time.sleep")
    @patch("hdfc_staging_client.requests.post")
    def test_transport_retries_are_bounded_and_fail_closed(self, post, sleep):
        post.side_effect = [
            requests.Timeout(),
            requests.ConnectionError(),
            requests.Timeout(),
        ]

        with self.assertRaisesRegex(RuntimeError, "after 3 attempts"):
            stage_hdfc_emails_before_update()

        self.assertEqual(post.call_count, 3)  # Initial request + 2 retries.
        self.assertEqual(
            [item.args[0] for item in sleep.call_args_list],
            [5, 15],
        )

    @patch.dict(os.environ, ENV, clear=True)
    @patch("hdfc_staging_client.requests.post")
    def test_invalid_json_fails_closed_without_retry(self, post):
        response = Mock()
        response.json.side_effect = ValueError("invalid JSON")
        post.return_value = response

        with self.assertRaisesRegex(RuntimeError, "invalid response"):
            stage_hdfc_emails_before_update()

        post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
