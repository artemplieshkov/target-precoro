import hashlib
import hmac
import json

import requests

from target_precoro.constants import (
    ACCOUNT_SETUP_DEFAULT_ENTITY_TYPE,
    ACCOUNT_SETUP_ENTITY_TYPES,
    ACCOUNT_SETUP_MAP_FIELDS,
    ACCOUNT_SETUP_STREAMS,
    ACCOUNT_SETUP_TIMEOUT_SECONDS,
    CUSTOM_FIELD_OPTION_STREAMS,
)


class AccountSetupMixin:
    def _get_account_setup_map_field(self, record: dict) -> str:
        """Return the AccountSetup mapField value based on the current stream."""
        field_name = ACCOUNT_SETUP_MAP_FIELDS.get(self.name)
        return record.get(field_name)

    def _get_account_setup_headers(self, account_setup: dict, payload: dict = None) -> dict:
        """Generate Authorization signature and headers for AccountSetup microservice."""
        secret = str(account_setup.get("secret"))
        company_id = str(account_setup.get("companyId", ""))

        # Signature must use compact JSON for non-GET and empty payload for GET.
        payload_json = json.dumps(payload, separators=(",", ":")) if payload is not None else ""

        string_to_sign = f"{payload_json}.{company_id}"
        signature = hmac.new(bytes(secret, 'UTF-8'), string_to_sign.encode(), hashlib.sha256).hexdigest()

        headers = {
            "X-PRECORO-AUTH": signature,
            "X-COMPANY-ID": company_id
        }
        return headers

    def _raise_account_setup_for_status(self, response: requests.Response, context: str) -> None:
        try:
            response.raise_for_status()
        except requests.HTTPError as err:
            self.logger.error(
                f"{context} failed: HTTP {response.status_code}. Response body: {response.text}"
            )
            raise err

    def _get_account_setup_id(self, payload: dict | None) -> str | None:
        if not payload:
            return None
        return payload.get("accountSetupId") or payload.get("externalId") or payload.get("id")

    def _build_account_setup_search_payload(
        self,
        integration_id: str,
        legal_entity_id,
        record: dict | None = None,
        custom_field_id=None,
    ) -> dict | None:
        account_setup = self.config.get("AccountSetup", {})
        integration_type = account_setup.get("integrationType")
        if not integration_type:
            self.logger.warning("Skipping AccountSetup search because integrationType is not configured.")
            return None

        payload = {
            "legalEntityId": int(legal_entity_id),
            "entityType": ACCOUNT_SETUP_ENTITY_TYPES.get(self.name, ACCOUNT_SETUP_DEFAULT_ENTITY_TYPE),
            "integrationType": integration_type,
            "integrationId": integration_id,
        }

        record = record or {}
        map_field = self._get_account_setup_map_field(record)
        if map_field:
            payload["mapField"] = map_field

        name = record.get("name")
        if name:
            payload["name"] = name

        custom_field_id = custom_field_id if custom_field_id is not None else record.get("custom_field_id")
        if self._is_custom_field_option_stream() and custom_field_id is not None:
            payload["customFieldId"] = int(custom_field_id)

        if self.name == "suppliers" and "mapField" not in payload:
            self.logger.info("Skipping AccountSetup search because mapField is missing.")
            return None

        return payload

    def hit_account_setup_search(self, integration_id: str, record: dict, legal_entity_id) -> dict:
        account_setup = self.config.get("AccountSetup", {})
        base_url = account_setup.get("url", "").rstrip("/")
        if not base_url:
            self.logger.warning("AccountSetup URL is not configured.")
            return None

        if legal_entity_id is None:
            self.logger.info("Skipping AccountSetup search because legalEntityId is missing.")
            return None

        payload = self._build_account_setup_search_payload(integration_id, legal_entity_id, record=record)
        if not payload:
            return None
        
        url = f"{base_url}/api/hotglue/account_setup/search"
        headers = self._get_account_setup_headers(account_setup, payload)
        self.logger.info(f"POST {url} with payload: {payload}")
        response = requests.post(url, json=payload, headers=headers, timeout=ACCOUNT_SETUP_TIMEOUT_SECONDS)
        self._raise_account_setup_for_status(response, "AccountSetup search")
        return response.json()

    def lookup_account_setup_id_by_source_identity(
        self,
        source_external_id: str,
        legal_entity_id,
        custom_field_id=None,
    ) -> str | None:
        if not source_external_id or legal_entity_id is None:
            return None

        search_payload = self._build_account_setup_search_payload(
            source_external_id,
            legal_entity_id,
            record={"custom_field_id": custom_field_id} if custom_field_id is not None else {},
            custom_field_id=custom_field_id,
        )
        if not search_payload:
            return None

        account_setup = self.config.get("AccountSetup", {})
        base_url = account_setup.get("url", "").rstrip("/")
        if not base_url:
            return None

        url = f"{base_url}/api/hotglue/account_setup/search"
        headers = self._get_account_setup_headers(account_setup, search_payload)
        self.logger.info(f"POST {url} with payload: {search_payload}")
        response = requests.post(url, json=search_payload, headers=headers, timeout=ACCOUNT_SETUP_TIMEOUT_SECONDS)
        self._raise_account_setup_for_status(response, "AccountSetup parent search")
        response_json = response.json()
        if not response_json.get("isSuccess"):
            return None
        return self._get_account_setup_id(response_json)

    def fetch_account_setup_records(self, external_id: str) -> dict:
        account_setup = self.config.get("AccountSetup", {})
        base_url = account_setup.get("url", "").rstrip("/")
        if not base_url:
            return None
        
        url = f"{base_url}/api/hotglue/account_setup"
        params = {"externalId": external_id}
        headers = self._get_account_setup_headers(account_setup, payload=None)
        
        self.logger.info(f"GET {url}?externalId={external_id}")
        response = requests.get(url, params=params, headers=headers, timeout=ACCOUNT_SETUP_TIMEOUT_SECONDS)
        self._raise_account_setup_for_status(response, "AccountSetup fetch")
        return response.json()

    def hit_account_setup_patch(self, as_external_id: str, precoro_id, record: dict, not_found_ok: bool = False) -> dict:
        account_setup = self.config.get("AccountSetup", {})
        base_url = account_setup.get("url", "").rstrip("/")
        if not base_url:
            self.logger.warning("AccountSetup URL is not configured (Patch).")
            return None

        payload = {
            "entityId": precoro_id,
            "name": record.get("name"),
            "mapField": self._get_account_setup_map_field(record)
        }

        url = f"{base_url}/api/hotglue/account_setup/{as_external_id}"
        headers = self._get_account_setup_headers(account_setup, payload)
        self.logger.info(f"PATCH {url} with payload: {payload}")
        response = requests.patch(url, json=payload, headers=headers, timeout=ACCOUNT_SETUP_TIMEOUT_SECONDS)
        if not_found_ok and response.status_code == 404:
            self.logger.info(f"{as_external_id} is not an AccountSetup id, nothing to PATCH")
            return None
        self._raise_account_setup_for_status(response, "AccountSetup patch")
        return response.json()

    def finalize_account_setup(self, context: dict, precoro_id, record: dict) -> None:
        """Patch AccountSetup record after Precoro entity has been created or updated."""
        if not context.get("account_setup_enabled"):
            return

        account_setup_ref_id = context.get("account_setup_ref_id")
        if not account_setup_ref_id:
            return

        self.logger.info(
            f"Triggering AccountSetup patch for externalId {account_setup_ref_id} with precoroId {precoro_id}"
        )
        patch_resp = self.hit_account_setup_patch(account_setup_ref_id, precoro_id, record)
        self.logger.info(f"AccountSetup Patch Response: {patch_resp}")

    def _is_custom_field_option_stream(self) -> bool:
        return self.name in CUSTOM_FIELD_OPTION_STREAMS

    def is_account_setup_enabled(self, external_id, legal_entity_id) -> bool:
        return (
            self.name in ACCOUNT_SETUP_STREAMS
            and self.config.get("AccountSetup", {}).get("enabled", False)
            and external_id is not None
            and legal_entity_id is not None
        )

    def _apply_account_setup_logic(self, external_id: str, legal_entity_id, record: dict):
        """Handle fetching and mapping externalId via Account Setup microservice."""
        account_setup_ref_id = None
        all_legal_entity_ids = []
        precoro_id = None

        self.logger.info(f"Triggering AccountSetup search for externalId: {external_id}")
        try:
            search_resp = self.hit_account_setup_search(external_id, record, legal_entity_id)
            self.logger.info(f"AccountSetup Search Response: {search_resp}")
            if search_resp and search_resp.get("isSuccess"):
                account_setup_ref_id = self._get_account_setup_id(search_resp)
                precoro_id = search_resp.get("precoroId")
        except Exception as exc:
            self.logger.error(f"AccountSetup Search failed: {exc}")

        if precoro_id:
            record["id"] = str(precoro_id)
            self.logger.info(f"Found precoroId {precoro_id}. Setting record method to PUT.")

            if account_setup_ref_id:
                try:
                    fetch_resp = self.fetch_account_setup_records(account_setup_ref_id)
                    if fetch_resp and fetch_resp.get("isSuccess"):
                        records = fetch_resp.get("records", [])
                        all_legal_entity_ids = list(
                            {r.get("legalEntityId") for r in records if r.get("legalEntityId") is not None}
                        )
                        self.logger.info(f"Fetched Legal Entities for update: {all_legal_entity_ids}")
                except Exception as exc:
                    self.logger.error(f"AccountSetup GET failed: {exc}")

        return account_setup_ref_id, all_legal_entity_ids

    def prepare_account_setup_context(self, record: dict) -> dict:
        """Centralize AccountSetup preprocessing for record upserts."""
        external_id = record.pop("externalId", None)
        legal_entity_id = record.pop("legalEntityId", None)
        is_parent_category = bool(record.pop("isParentCategory", False))
        account_setup_enabled = self.is_account_setup_enabled(external_id, legal_entity_id)

        context = {
            "source_external_id": external_id,
            "external_id": external_id,
            "legal_entity_id": legal_entity_id,
            "is_parent_category": is_parent_category,
            "account_setup_enabled": account_setup_enabled,
            "account_setup_ref_id": None,
            "all_legal_entity_ids": [],
        }

        if account_setup_enabled and external_id:
            account_setup_ref_id, all_legal_entity_ids = self._apply_account_setup_logic(
                external_id, legal_entity_id, record
            )
            context["account_setup_ref_id"] = account_setup_ref_id
            context["all_legal_entity_ids"] = all_legal_entity_ids
            if account_setup_ref_id:
                context["external_id"] = account_setup_ref_id

        self.apply_account_setup_record_fields(record, context)
        return context

    def apply_account_setup_record_fields(self, record: dict, context: dict) -> None:
        """Apply record mutations that are relevant only for AccountSetup flows."""
        if self.name != "suppliers" or not context.get("account_setup_enabled"):
            return

        all_legal_entity_ids = context.get("all_legal_entity_ids") or []
        legal_entity_id = context.get("legal_entity_id")
        if all_legal_entity_ids:
            record["supplierLegalEntityIds[]"] = [str(le) for le in all_legal_entity_ids]
        elif legal_entity_id:
            record["supplierLegalEntityIds[]"] = str(legal_entity_id)
