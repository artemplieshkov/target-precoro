import os

import pandas as pd

from target_precoro.constants import ID_BACKFILL_STATUS
from target_precoro.client import MsClient

SNAPSHOT_DIR = os.environ.get("SNAPSHOT_DIR") or f"/home/hotglue/{os.environ.get('JOB_ID')}/snapshots"


def read_snapshot_ids(stream: str, flow_id: str | None, snapshot_dir: str = SNAPSHOT_DIR) -> dict[str, str]:
    if not flow_id:
        return {}

    for path, reader in (
        (f"{snapshot_dir}/{stream}_{flow_id}.snapshot.parquet", pd.read_parquet),
        (f"{snapshot_dir}/{stream}_{flow_id}.snapshot.csv", pd.read_csv),
    ):
        if os.path.exists(path):
            try:
                snapshot = reader(path)
            except (ImportError, ValueError, OSError):
                return {}
            if not {"InputId", "RemoteId"} <= set(snapshot.columns):
                return {}
            return {
                str(input_id): _as_id(remote_id)
                for input_id, remote_id in zip(snapshot["InputId"], snapshot["RemoteId"])
                if not pd.isna(input_id) and not pd.isna(remote_id)
            }

    return {}


def missing_bookmarks(ms_client: MsClient, stream: str, known: dict[str, str], logger) -> list[dict]:
    try:
        response = ms_client.request("GET", f"/api/hotglue/v1/import/{stream}/ids")
    except Exception as error:
        logger.warning(f"Precoro ids of {stream} not fetched from precoro-ms-integrations: {error}")
        return []

    if response.status_code != 200:
        logger.warning(f"Precoro ids of {stream}: precoro-ms-integrations answered {response.status_code}: {response.text}")
        return []

    bookmarks = []
    seen = set()
    for record in response.json().get("records") or []:
        external_id, precoro_id = record.get("externalId"), record.get("precoroId")
        if external_id in (None, "") or not precoro_id or external_id in seen:
            continue
        seen.add(external_id)
        if known.get(str(external_id)) == _as_id(precoro_id):
            continue
        bookmarks.append({"success": True, "id": precoro_id, "externalId": external_id, "status": ID_BACKFILL_STATUS})

    return bookmarks


def _as_id(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
