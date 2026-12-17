import hashlib
import hmac
import json
from typing import Optional

import backoff
import requests

from target_precoro.constants import MS_BACKOFF_FACTOR, MS_MAX_TRIES, MS_TIMEOUT_SECONDS


class MsRetriableError(Exception):
    pass


class MsClient:
    def __init__(self, config: dict, logger):
        self.base_url = str(config.get("url") or "").rstrip("/")
        self.company_id = str(config.get("companyId") or "")
        self.secret = str(config.get("secret") or "")
        self.logger = logger

        missing = [
            name
            for name, value in (
                ("url", self.base_url),
                ("companyId", self.company_id),
                ("secret", self.secret),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"Missing config for precoro-ms-integrations: {', '.join(missing)}")

    def signed_headers(self, body: str) -> dict:
        signature = hmac.new(self.secret.encode(), f"{body}.{self.company_id}".encode(), hashlib.sha256).hexdigest()

        return {
            "Content-Type": "application/json",
            "X-COMPANY-ID": self.company_id,
            "X-PRECORO-AUTH": signature,
        }

    @backoff.on_exception(
        backoff.expo,
        (MsRetriableError, requests.exceptions.ConnectionError, requests.exceptions.Timeout),
        max_tries=MS_MAX_TRIES,
        factor=MS_BACKOFF_FACTOR,
    )
    def request(self, method: str, path: str, payload: Optional[dict] = None) -> requests.Response:
        url = f"{self.base_url}{path}"
        body = json.dumps(payload, separators=(",", ":"), default=str) if payload is not None else ""

        response = requests.request(
            method,
            url,
            data=body.encode() if body else None,
            headers=self.signed_headers(body),
            timeout=MS_TIMEOUT_SECONDS,
        )

        if response.status_code == 429 or response.status_code >= 500:
            self.logger.warning(f"precoro-ms-integrations answered {response.status_code} on {path}, retrying")
            raise MsRetriableError(f"{response.status_code}: {response.text}")

        return response
