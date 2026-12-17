import os

from hotglue_singer_sdk.target_sdk.client import HotglueBatchSink

from target_precoro.account_setup import AccountSetupMixin
from target_precoro.constants import (
    CUSTOM_FIELD_OPTION_STREAMS,
    MS_MERGED_LIST_FIELDS,
    MS_STATUS_QUEUED,
    MS_STATUS_SKIPPED,
)
from target_precoro.utils import normalize_custom_field_id, pop_option_legal_entity_ids, resolve_default_values
from target_precoro.client import MsClient


class ImportSink(AccountSetupMixin, HotglueBatchSink):
    # ms accepts at most 500 records per request
    MAX_SIZE_DEFAULT = 500

    endpoint = ""
    unified_schema = None

    @property
    def name(self) -> str:
        return self.stream_name

    @property
    def base_url(self) -> str:
        return self.ms_client.base_url

    @property
    def account_setup_pending(self) -> dict[str, tuple[dict, dict]]:
        if not hasattr(self, "_account_setup_pending"):
            self._account_setup_pending = {}
        return self._account_setup_pending

    @property
    def ms_client(self) -> MsClient:
        if not hasattr(self, "_ms_client"):
            self._ms_client = MsClient(self.config, self.logger)
        return self._ms_client

    def is_option_stream(self) -> bool:
        return self.name in CUSTOM_FIELD_OPTION_STREAMS

    def only_update_existing(self):
        entries = self.config.get("only_update_existing_records") or []

        if self.is_option_stream():
            flag = "is_icf" if self.name == "itemcustomfields" else "is_dcf"
            ids = []

            for entry in entries:
                if not entry.get(flag):
                    continue

                custom_field_id = normalize_custom_field_id(entry.get("custom_field_id"))

                if custom_field_id is None:
                    self.logger.warning(
                        f"only_update_existing_records: {entry.get('table')!r} has no custom_field_id, ignored"
                    )
                    continue

                ids.append(int(custom_field_id))

            return ids or None

        return any(
            (entry.get("table") or "").strip().lower() == self.name
            and not entry.get("is_dcf")
            and not entry.get("is_icf")
            for entry in entries
        ) or None

    def process_batch_record(self, record: dict, index: int) -> dict:
        record = dict(record)
        record.update(resolve_default_values(self.config, self.name))

        legal_entity_ids = None
        if self.is_option_stream():
            custom_field_id = normalize_custom_field_id(record.get("custom_field_id"))
            if custom_field_id is None:
                return self.failed_record(record, "No valid custom field id provided for the record")
            record["custom_field_id"] = int(custom_field_id)
            legal_entity_ids = pop_option_legal_entity_ids(record)

        context = self.prepare_account_setup_context(record)
        if context.get("external_id"):
            record["externalId"] = context["external_id"]
        if context.get("account_setup_enabled") and context.get("account_setup_ref_id"):
            self.account_setup_pending[str(context["account_setup_ref_id"])] = (context, dict(record))

        if self.is_option_stream():
            try:
                self.prepare_option_record(record, context, legal_entity_ids)
            except Exception as error:
                return self.failed_record(record, str(error))

        return record

    def prepare_option_record(self, record: dict, context: dict, legal_entity_ids: list[int] | None) -> None:
        if not context.get("account_setup_enabled"):
            if legal_entity_ids is not None:
                record["legalEntityIds"] = legal_entity_ids
            return

        record["matchByCodeAndName"] = True

        if not context.get("is_parent_category"):
            all_legal_entity_ids = context.get("all_legal_entity_ids") or []
            legal_entity_id = context.get("legal_entity_id")
            depend_ids = [int(le) for le in all_legal_entity_ids] or ([int(legal_entity_id)] if legal_entity_id else [])
            if depend_ids:
                record["dependLegalEntityIds"] = depend_ids

        parent_external_id = record.get("parentExternalId")
        if parent_external_id and not record.get("parent[id]"):
            parent_account_setup_id = self.lookup_account_setup_id_by_source_identity(
                parent_external_id,
                context.get("legal_entity_id"),
                custom_field_id=record["custom_field_id"],
            )
            if not parent_account_setup_id:
                raise Exception(
                    f"Parent {parent_external_id} not found in AccountSetup for legalEntityId {context.get('legal_entity_id')}"
                )
            record["parentExternalId"] = parent_account_setup_id

    @staticmethod
    def failed_record(record: dict, error: str) -> dict:
        return {"externalId": record.get("externalId"), "_error": error}

    def record_key(self, record: dict):
        if self.is_option_stream():
            return (record.get("custom_field_id"), record.get("externalId"))
        return record.get("externalId")

    def merge_same_entity(self, records: list[dict]) -> list[dict]:
        # ms keeps only the last record of an entity in a batch
        merged = {}
        for record in records:
            key = self.record_key(record)
            if record.get("externalId") is None or key not in merged:
                merged[key if record.get("externalId") is not None else id(record)] = record
                continue

            previous = merged[key]
            for field in MS_MERGED_LIST_FIELDS:
                values = []
                for value in (previous.get(field), record.get(field)):
                    for item in value if isinstance(value, list) else [value]:
                        if item not in (None, "") and item not in values:
                            values.append(item)
                if values:
                    record[field] = values
            if previous.get("id") and not record.get("id"):
                record["id"] = previous["id"]
            merged[key] = record

        return list(merged.values())

    def make_batch_request(self, records: list[dict]):
        failed = [record for record in records if "_error" in record]
        records = [record for record in records if "_error" not in record]

        if not records:
            return {"records": [], "failed": failed, "result": {"records": []}}

        payload = {
            "jobId": os.environ.get("JOB_ID"),
            "records": self.merge_same_entity(records),
        }
        only_update_existing = self.only_update_existing()
        if only_update_existing:
            payload["onlyUpdateExisting"] = only_update_existing

        try:
            response = self.ms_client.request("POST", f"/api/hotglue/v1/import/{self.name}", payload)
        except Exception as error:
            return {"records": records, "failed": failed, "error": f"precoro-ms-integrations is unavailable: {error}"}

        if response.status_code != 202:
            return {
                "records": records,
                "failed": failed,
                "error": f"precoro-ms-integrations answered {response.status_code}: {response.text}",
            }

        return {"records": records, "failed": failed, "result": response.json()}

    def handle_batch_response(self, response) -> dict:
        records = response["records"]
        state_updates = [
            {"success": False, "externalId": record.get("externalId"), "error": record["_error"]}
            for record in response.get("failed", [])
        ]

        if "error" in response:
            self.logger.error(response["error"])
            return {
                "state_updates": state_updates + [
                    {"success": False, "externalId": record.get("externalId"), "error": response["error"]}
                    for record in records
                ]
            }

        for result in response["result"].get("records", []):
            state = {"externalId": result.get("externalId")}

            if result.get("status") in (MS_STATUS_QUEUED, MS_STATUS_SKIPPED):
                state["success"] = True
                state["status"] = result["status"]
                if result.get("precoroId"):
                    state["id"] = result["precoroId"]
                    try:
                        self.finalize_pending_account_setup(result.get("externalId"), result["precoroId"])
                    except Exception as error:
                        self.logger.error(f"AccountSetup Patch failed: {error}")
                        state["success"] = False
                        state["error"] = f"AccountSetup Patch failed: {error}"
            else:
                state["success"] = False
                state["error"] = result.get("error") or "rejected by precoro-ms-integrations"

            state_updates.append(state)

        return {"state_updates": state_updates}

    def finalize_pending_account_setup(self, external_id, precoro_id) -> bool:
        pending = self.account_setup_pending.pop(str(external_id), None)
        if pending is None:
            return False

        context, record = pending
        self.finalize_account_setup(context, int(precoro_id), record)
        return True
