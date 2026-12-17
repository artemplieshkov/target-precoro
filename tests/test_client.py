import hashlib
import hmac
import unittest
from unittest.mock import MagicMock, patch

from target_precoro.account_setup import AccountSetupMixin
from target_precoro.client import MsClient

ACCOUNT_SETUP = {
    "url": "https://gateway.precorino.com/integrations",
    "secret": "shared-secret",
    "companyId": 7,
}
CONFIG = {**ACCOUNT_SETUP, "AccountSetup": ACCOUNT_SETUP}


def response(status_code):
    return MagicMock(status_code=status_code, text="")


class MsClientTest(unittest.TestCase):
    def test_post_is_signed_over_the_bytes_it_sends(self):
        client = MsClient(CONFIG, MagicMock())

        with patch("target_precoro.client.requests.request", return_value=response(202)) as request:
            client.request("POST", "/api/hotglue/v1/import/suppliers", {"jobId": "j", "records": [{"a": 1}]})

        method, url = request.call_args.args
        kwargs = request.call_args.kwargs
        body = '{"jobId":"j","records":[{"a":1}]}'
        self.assertEqual((method, url), ("POST", "https://gateway.precorino.com/integrations/api/hotglue/v1/import/suppliers"))
        self.assertEqual(kwargs["data"], body.encode())
        self.assertEqual(kwargs["headers"]["X-COMPANY-ID"], "7")
        self.assertEqual(
            kwargs["headers"]["X-PRECORO-AUTH"],
            hmac.new(b"shared-secret", f"{body}.7".encode(), hashlib.sha256).hexdigest(),
        )

    def test_signs_exactly_like_the_account_setup_calls(self):
        payload = {"externalId": "V1", "name": "Acme"}
        client = MsClient(CONFIG, MagicMock())

        with patch("target_precoro.client.requests.request", return_value=response(202)) as request:
            client.request("POST", "/api/hotglue/v1/import/suppliers", payload)

        account_setup_headers = AccountSetupMixin()._get_account_setup_headers(ACCOUNT_SETUP, payload)
        self.assertEqual(request.call_args.kwargs["headers"]["X-PRECORO-AUTH"], account_setup_headers["X-PRECORO-AUTH"])

    def test_get_is_signed_over_an_empty_body(self):
        client = MsClient(CONFIG, MagicMock())

        with patch("target_precoro.client.requests.request", return_value=response(404)) as request:
            answer = client.request("GET", "/api/hotglue/v1/import/items/ids")

        self.assertEqual(answer.status_code, 404)
        self.assertIsNone(request.call_args.kwargs["data"])
        self.assertEqual(
            request.call_args.kwargs["headers"]["X-PRECORO-AUTH"],
            hmac.new(b"shared-secret", b".7", hashlib.sha256).hexdigest(),
        )

    def test_429_and_5xx_are_retried(self):
        client = MsClient(CONFIG, MagicMock())

        with patch("target_precoro.client.requests.request", side_effect=[response(503), response(429), response(202)]) as request, \
                patch("time.sleep"):
            answer = client.request("POST", "/api/hotglue/v1/import/items", {"records": []})

        self.assertEqual(answer.status_code, 202)
        self.assertEqual(request.call_count, 3)


if __name__ == "__main__":
    unittest.main()
