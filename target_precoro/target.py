"""Precoro target class."""

import os
from typing import Type

from hotglue_singer_sdk import typing as th
from hotglue_singer_sdk.sinks import Sink
from hotglue_singer_sdk.target_sdk.target import TargetHotglue

from target_precoro.account_setup import AccountSetupMixin
from target_precoro.constants import ACCOUNT_SETUP_STREAMS, MS_IMPORT_STREAMS
from target_precoro.id_snapshot import missing_bookmarks, read_snapshot_ids
from target_precoro.client import MsClient
from target_precoro.sinks import ImportSink


class TargetPrecoro(TargetHotglue):
    name = "target-precoro"
    SINK_TYPES = [ImportSink]
    config_jsonschema = th.PropertiesList(
        th.Property("url", th.StringType),
        th.Property("companyId", th.CustomType({"type": ["string", "integer"]})),
        th.Property("secret", th.StringType),
        th.Property(
            "AccountSetup",
            th.ObjectType(
                th.Property("enabled", th.BooleanType),
                th.Property("url", th.StringType),
                th.Property("secret", th.StringType),
                th.Property("companyId", th.CustomType({"type": ["string", "integer"]})),
                th.Property("integrationType", th.StringType),
            ),
        ),
        th.Property(
            "only_update_existing_records",
            th.ArrayType(
                th.ObjectType(
                    th.Property("table", th.StringType, required=True),
                    th.Property("is_dcf", th.BooleanType, required=True),
                    th.Property("is_icf", th.BooleanType, required=True),
                )
            ),
            description="When set, records for listed tables are only updated (PUT); new records are skipped.",
        ),
    ).to_dict()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        MsClient(self.config, self.logger)

    def get_sink_class(self, stream_name: str) -> Type[Sink]:
        if stream_name not in MS_IMPORT_STREAMS:
            raise ValueError(f"Stream {stream_name} is not written to Precoro: precoro-ms-integrations takes {', '.join(sorted(MS_IMPORT_STREAMS))}")
        return ImportSink

    def _process_endofpipe(self) -> None:
        if not getattr(self, "streaming_job", False):
            self.drain_all()
            self.backfill_id_snapshots()
        super()._process_endofpipe()

    def backfill_id_snapshots(self) -> None:
        ms_client = MsClient(self.config, self.logger)

        if not self._latest_state:
            self._latest_state = {"bookmarks": {}, "summary": {}}
        bookmarks = self._latest_state.setdefault("bookmarks", {})

        for stream in sorted(MS_IMPORT_STREAMS):
            known = read_snapshot_ids(stream, os.environ.get("FLOW"))
            for state in bookmarks.get(stream) or []:
                if state.get("success") and state.get("id") and state.get("externalId") not in (None, ""):
                    known[str(state["externalId"])] = str(state["id"])

            added = missing_bookmarks(ms_client, stream, known, self.logger)
            # an id whose AccountSetup PATCH failed stays out of the snapshot: the next job tries again
            added = self.patch_account_setup(stream, added)
            if added:
                bookmarks.setdefault(stream, []).extend(added)
                self.logger.info(f"{len(added)} Precoro ids of {stream} added to the state for HotGlue's id snapshot")

    def patch_account_setup(self, stream: str, bookmarks: list[dict]) -> list[dict]:
        if not bookmarks or stream not in ACCOUNT_SETUP_STREAMS or not (self.config.get("AccountSetup") or {}).get("enabled"):
            return bookmarks

        sink = (getattr(self, "_sinks_active", None) or {}).get(stream)
        patcher = sink or AccountSetupPatcher(self.config, self.logger, stream)
        done = []

        for bookmark in bookmarks:
            external_id, precoro_id = bookmark["externalId"], int(bookmark["id"])
            try:
                if sink is None or not sink.finalize_pending_account_setup(external_id, precoro_id):
                    patcher.hit_account_setup_patch(str(external_id), precoro_id, {}, not_found_ok=True)
            except Exception as exc:
                self.logger.warning(f"AccountSetup Patch of {external_id} ({stream}) not done, retried next job: {exc}")
                continue
            done.append(bookmark)

        return done


class AccountSetupPatcher(AccountSetupMixin):
    def __init__(self, config: dict, logger, name: str):
        self.config = config
        self.logger = logger
        self.name = name

if __name__ == "__main__":
    TargetPrecoro.cli()
