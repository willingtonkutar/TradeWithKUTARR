import unittest
from unittest.mock import Mock, patch

from backend import config
from backend.telegram_alerts import send_alert


class TelegramConfigTests(unittest.TestCase):
    def test_html_alerts_are_escaped_and_use_configured_delivery_options(self):
        response = Mock()
        response.json.return_value = {"ok": True}
        with (
            patch.object(config, "TELEGRAM_ALERTS_ENABLED", True),
            patch.object(config, "TELEGRAM_BOT_TOKEN", "test-token"),
            patch.object(config, "TELEGRAM_CHAT_ID", "test-chat"),
            patch.object(config, "TELEGRAM_PARSE_MODE", "HTML"),
            patch.object(config, "TELEGRAM_DISABLE_WEB_PAGE_PREVIEW", True),
            patch("backend.telegram_alerts.requests.post", return_value=response) as post,
        ):
            send_alert("Observation: <higher highs>")

        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["text"], "Observation: &lt;higher highs&gt;")
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertTrue(payload["disable_web_page_preview"])


if __name__ == "__main__":
    unittest.main()
