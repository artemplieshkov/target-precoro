import logging
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from target_precoro.id_snapshot import missing_bookmarks, read_snapshot_ids
from target_precoro.target import TargetPrecoro

CONFIG = {
    "url": "https://gateway.precorino.com/integrations",
    "secret": "shared-secret",
    "companyId": "7",
}
LOGGER = logging.getLogger("test")


def response(status_code: int, body: dict = None):
    return SimpleNamespace(status_code=status_code, json=lambda: body or {}, text=str(body))


class ReadSnapshotIdsTest(unittest.TestCase):
    def test_reads_hotglues_snapshot_of_the_flow(self):
        with tempfile.TemporaryDirectory() as snapshot_dir:
            pd.DataFrame({"InputId": ["30D", "60D"], "RemoteId": [555.0, None]}).to_csv(
                os.path.join(snapshot_dir, "paymentterms_flow1.snapshot.csv"), index=False
            )

            self.assertEqual(read_snapshot_ids("paymentterms", "flow1", snapshot_dir), {"30D": "555"})

    def test_no_snapshot_yet_knows_nothing(self):
        with tempfile.TemporaryDirectory() as snapshot_dir:
            self.assertEqual(read_snapshot_ids("paymentterms", "flow1", snapshot_dir), {})


class MissingBookmarksTest(unittest.TestCase):
    def test_only_ids_the_snapshot_lacks_or_has_wrong_are_added(self):
        ms_client = MagicMock()
        ms_client.request.return_value = response(200, {"records": [
            {"externalId": "30D", "precoroId": 555},
            {"externalId": "60D", "precoroId": 556},
            {"externalId": "90D", "precoroId": 999},
        ]})

        bookmarks = missing_bookmarks(ms_client, "paymentterms", {"30D": "555", "90D": "557"}, LOGGER)

        ms_client.request.assert_called_once_with("GET", "/api/hotglue/v1/import/paymentterms/ids")
        self.assertEqual(bookmarks, [
            {"success": True, "id": 556, "externalId": "60D", "status": "id_backfill"},
            {"success": True, "id": 999, "externalId": "90D", "status": "id_backfill"},
        ])

    def test_unreachable_ms_adds_nothing_and_does_not_fail_the_job(self):
        ms_client = MagicMock()
        ms_client.request.side_effect = ConnectionError("down")

        self.assertEqual(missing_bookmarks(ms_client, "taxes", {}, LOGGER), [])


class BackfillTest(unittest.TestCase):
    def make_target(self, latest_state):
        target = TargetPrecoro.__new__(TargetPrecoro)
        target._config = CONFIG
        target._latest_state = latest_state
        return target

    def test_ids_go_into_the_state_of_streams_sent_this_job_or_not(self):
        target = self.make_target({
            "bookmarks": {"taxes": [{"success": True, "id": 555, "externalId": "30D", "status": "skipped"}]},
            "summary": {},
        })
        ids = {
            "taxes": [{"externalId": "30D", "precoroId": 555}, {"externalId": "60D", "precoroId": 556}],
            "suppliers": [{"externalId": "V1", "precoroId": 77}],
        }

        with patch("target_precoro.target.MsClient") as client_class, \
                patch("target_precoro.target.read_snapshot_ids", return_value={}):
            client_class.return_value.request.side_effect = lambda method, path: response(
                200, {"records": ids.get(path.split("/")[-2], [])}
            )
            target.backfill_id_snapshots()

        bookmarks = target._latest_state["bookmarks"]
        self.assertEqual([state["externalId"] for state in bookmarks["taxes"]], ["30D", "60D"])
        self.assertEqual(bookmarks["suppliers"], [{"success": True, "id": 77, "externalId": "V1", "status": "id_backfill"}])
        self.assertNotIn("items", bookmarks)

    def test_job_without_any_record_still_gets_a_state(self):
        target = self.make_target({})

        with patch("target_precoro.target.MsClient") as client_class, \
                patch("target_precoro.target.read_snapshot_ids", return_value={}):
            client_class.return_value.request.return_value = response(200, {"records": [{"externalId": "L1", "precoroId": 8}]})
            target.backfill_id_snapshots()

        self.assertEqual(target._latest_state["bookmarks"]["locations"][0]["id"], 8)


class BackfillAccountSetupPatchTest(unittest.TestCase):
    CONFIG = {**CONFIG, "AccountSetup": {**CONFIG, "enabled": True}}

    def run_backfill(self, sinks=None, patch_side_effect=None):
        target = TargetPrecoro.__new__(TargetPrecoro)
        target._config = self.CONFIG
        target._latest_state = {"bookmarks": {}, "summary": {}}
        target._sinks_active = sinks or {}
        ids = {"suppliers": [{"externalId": "as-uuid", "precoroId": 77}]}

        with patch("target_precoro.target.MsClient") as client_class, \
                patch("target_precoro.target.read_snapshot_ids", return_value={}), \
                patch("target_precoro.account_setup.AccountSetupMixin.hit_account_setup_patch", side_effect=patch_side_effect) as account_setup_patch:
            client_class.return_value.request.side_effect = lambda method, path: response(
                200, {"records": ids.get(path.split("/")[-2], [])}
            )
            target.backfill_id_snapshots()

        return target._latest_state["bookmarks"], account_setup_patch

    def test_record_sent_this_job_is_patched_with_its_own_data(self):
        sink = MagicMock()
        sink.finalize_pending_account_setup.return_value = True

        bookmarks, account_setup_patch = self.run_backfill({"suppliers": sink})

        sink.finalize_pending_account_setup.assert_called_once_with("as-uuid", 77)
        account_setup_patch.assert_not_called()
        self.assertEqual(bookmarks["suppliers"][0]["id"], 77)

    def test_record_of_an_earlier_job_is_patched_with_its_id_alone(self):
        bookmarks, account_setup_patch = self.run_backfill()

        self.assertEqual(account_setup_patch.call_args.args, ("as-uuid", 77, {}))
        self.assertEqual(account_setup_patch.call_args.kwargs, {"not_found_ok": True})
        self.assertEqual(bookmarks["suppliers"][0]["id"], 77)

    def test_failed_patch_keeps_the_id_out_of_the_state_so_the_next_job_retries(self):
        bookmarks, _ = self.run_backfill(patch_side_effect=Exception("500"))

        self.assertNotIn("suppliers", bookmarks)

    def test_streams_without_account_setup_are_not_patched(self):
        bookmarks, account_setup_patch = self.run_backfill()

        self.assertEqual([call.args[0] for call in account_setup_patch.call_args_list], ["as-uuid"])


if __name__ == "__main__":
    unittest.main()
