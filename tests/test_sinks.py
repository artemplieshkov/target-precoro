import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from target_precoro.sinks import ImportSink
from target_precoro.target import TargetPrecoro

CONFIG = {
    "url": "https://gateway.precorino.com/integrations",
    "secret": "shared-secret",
    "companyId": "7",
}


def make_sink(config: dict = None, stream: str = "suppliers") -> ImportSink:
    target = SimpleNamespace(logger=logging.getLogger("test"), config=config or CONFIG, _state={})
    return ImportSink(target, stream, {"properties": {}}, None)


def response(status_code: int, body: dict = None):
    return SimpleNamespace(status_code=status_code, json=lambda: body or {}, text=str(body))


class RoutingTest(unittest.TestCase):
    def sink_class(self, config: dict, stream: str):
        target = TargetPrecoro.__new__(TargetPrecoro)
        target._config = config
        return TargetPrecoro.get_sink_class(target, stream)

    def test_suppliers_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "suppliers"), ImportSink)

    def test_custom_field_options_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "itemcustomfields"), ImportSink)
        self.assertIs(self.sink_class(CONFIG, "documentcustomfields"), ImportSink)

    def test_payments_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "payments"), ImportSink)

    def test_items_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "items"), ImportSink)

    def test_legal_entities_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "legalentities"), ImportSink)

    def test_locations_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "locations"), ImportSink)

    def test_taxes_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "taxes"), ImportSink)

    def test_payment_terms_go_to_ms(self):
        self.assertIs(self.sink_class(CONFIG, "paymentterms"), ImportSink)

    def test_expenses_are_not_imported_yet(self):
        with self.assertRaisesRegex(ValueError, "expenses is not written to Precoro"):
            self.sink_class(CONFIG, "expenses")

    def test_a_stream_ms_does_not_import_fails_the_job(self):
        with self.assertRaisesRegex(ValueError, "warehouses is not written to Precoro"):
            self.sink_class(CONFIG, "warehouses")


class MakeBatchRequestTest(unittest.TestCase):
    def test_posts_the_batch_with_the_job_id(self):
        sink = make_sink()
        records = [{"externalId": "V1", "name": "Acme"}]

        with patch.object(type(sink.ms_client), "request", return_value=response(202, {"records": []})) as post, \
                patch.dict("os.environ", {"JOB_ID": "job-1"}):
            sink.make_batch_request(records)

        post.assert_called_once_with("POST", "/api/hotglue/v1/import/suppliers", {"jobId": "job-1", "records": records})

    def test_only_update_existing_records_is_passed_to_ms(self):
        sink = make_sink({**CONFIG, "only_update_existing_records": [{"table": "suppliers", "is_dcf": False, "is_icf": False}]})

        with patch.object(type(sink.ms_client), "request", return_value=response(202, {"records": []})) as post:
            sink.make_batch_request([{"externalId": "V1"}])

        self.assertTrue(post.call_args.args[2]["onlyUpdateExisting"])

    def test_default_values_are_merged_into_each_record(self):
        sink = make_sink({**CONFIG, "default_values": [{"stream": "suppliers", "field": "enable", "value": "1", "type": "int"}]})

        self.assertEqual(sink.process_batch_record({"externalId": "V1"}, 0), {"externalId": "V1", "enable": 1})


class AccountSetupTest(unittest.TestCase):
    CONFIG = {**CONFIG, "AccountSetup": {"enabled": True, "url": "https://gw/integrations", "companyId": 7, "secret": "s", "integrationType": "dynamics-bc"}}

    def test_known_vendor_gets_the_account_setup_id_precoro_id_and_all_legal_entities(self):
        sink = make_sink(self.CONFIG)
        search = {"isSuccess": True, "externalId": "as-uuid", "precoroId": 55}
        linked = {"isSuccess": True, "records": [{"legalEntityId": 1}, {"legalEntityId": 2}]}

        with patch.object(ImportSink, "hit_account_setup_search", return_value=search), \
                patch.object(ImportSink, "fetch_account_setup_records", return_value=linked):
            record = sink.process_batch_record({"externalId": "bc-guid", "legalEntityId": 2, "name": "Acme", "currencies[]": "EUR"}, 0)

        self.assertEqual(record["externalId"], "as-uuid")
        self.assertEqual(record["id"], "55")
        self.assertEqual(sorted(record["supplierLegalEntityIds[]"]), ["1", "2"])
        self.assertNotIn("legalEntityId", record)

    def test_without_account_setup_the_erp_id_is_kept(self):
        record = make_sink().process_batch_record({"externalId": "V1", "name": "Acme"}, 0)

        self.assertEqual(record, {"externalId": "V1", "name": "Acme"})

    def test_same_vendor_from_two_companies_in_one_batch_is_sent_once_with_both_legal_entities(self):
        sink = make_sink(self.CONFIG)

        merged = sink.merge_same_entity([
            {"externalId": "as-uuid", "name": "Acme", "supplierLegalEntityIds[]": "1", "currencies[]": "EUR"},
            {"externalId": "V9", "name": "Other"},
            {"externalId": "as-uuid", "name": "Acme", "supplierLegalEntityIds[]": "2", "currencies[]": "USD"},
        ])

        self.assertEqual(merged, [
            {"externalId": "as-uuid", "name": "Acme", "supplierLegalEntityIds[]": ["1", "2"], "currencies[]": ["EUR", "USD"]},
            {"externalId": "V9", "name": "Other"},
        ])


class CustomFieldOptionTest(unittest.TestCase):
    AS_CONFIG = {**CONFIG, "AccountSetup": {"enabled": True, "url": "https://gw/integrations", "companyId": 7, "secret": "s", "integrationType": "dynamics-bc"}}

    def test_option_keeps_its_field_and_full_legal_entity_list(self):
        record = make_sink(stream="itemcustomfields").process_batch_record(
            {"externalId": "6000", "custom_field_id": 5.0, "name": "Travel", "code": "6000", "legalEntityIds": "3, 1"}, 0)

        self.assertEqual(record, {"externalId": "6000", "custom_field_id": 5, "name": "Travel", "code": "6000", "legalEntityIds": [1, 3]})

    def test_empty_legal_entity_list_is_sent_to_unlink_every_legal_entity(self):
        record = make_sink(stream="documentcustomfields").process_batch_record(
            {"externalId": "D1", "custom_field_id": 6, "name": "Sales", "legalEntityIds": ""}, 0)

        self.assertEqual(record["legalEntityIds"], [])

    def test_option_without_custom_field_fails_without_reaching_ms(self):
        sink = make_sink(stream="itemcustomfields")
        record = sink.process_batch_record({"externalId": "6000", "name": "Travel"}, 0)

        with patch.object(type(sink.ms_client), "request") as post:
            response = sink.make_batch_request([record])

        post.assert_not_called()
        self.assertEqual(sink.handle_batch_response(response)["state_updates"], [
            {"success": False, "externalId": "6000", "error": "No valid custom field id provided for the record"},
        ])

    def test_option_with_a_fractional_custom_field_fails_without_reaching_ms(self):
        sink = make_sink(stream="itemcustomfields")
        record = sink.process_batch_record({"externalId": "6000", "custom_field_id": "7.9", "name": "Travel"}, 0)

        with patch.object(type(sink.ms_client), "request") as post:
            response = sink.make_batch_request([record])

        post.assert_not_called()
        self.assertEqual(sink.handle_batch_response(response)["state_updates"], [
            {"success": False, "externalId": "6000", "error": "No valid custom field id provided for the record"},
        ])

    def test_legal_entity_ids_that_are_not_whole_numbers_are_sent_as_they_are_for_ms_to_reject(self):
        record = make_sink(stream="itemcustomfields").process_batch_record(
            {"externalId": "6000", "custom_field_id": 5, "name": "Travel", "legalEntityIds": "3.5, 4.0,abc"}, 0)

        self.assertEqual(record["legalEntityIds"], [4, "3.5", "abc"])

    def test_account_setup_option_is_matched_by_code_and_name_and_linked_to_every_legal_entity(self):
        sink = make_sink(self.AS_CONFIG, stream="itemcustomfields")
        search = {"isSuccess": True, "externalId": "as-uuid", "precoroId": 55}
        linked = {"isSuccess": True, "records": [{"legalEntityId": 1}, {"legalEntityId": 2}]}

        with patch.object(ImportSink, "hit_account_setup_search", return_value=search), \
                patch.object(ImportSink, "fetch_account_setup_records", return_value=linked), \
                patch.object(ImportSink, "lookup_account_setup_id_by_source_identity", return_value="as-parent") as parent_lookup, \
                patch("requests.request") as http:
            record = sink.process_batch_record({
                "externalId": "bc-guid", "legalEntityId": 2, "custom_field_id": "5", "name": "Travel", "code": "6000",
                "parentExternalId": "bc-parent", "legalEntityIds": "9",
            }, 0)

        http.assert_not_called()
        parent_lookup.assert_called_once_with("bc-parent", 2, custom_field_id=5)
        self.assertEqual(record["externalId"], "as-uuid")
        self.assertEqual(record["id"], "55")
        self.assertTrue(record["matchByCodeAndName"])
        self.assertEqual(sorted(record["dependLegalEntityIds"]), [1, 2])
        self.assertEqual(record["parentExternalId"], "as-parent")
        # AccountSetup decides the links: the source's own list is not sent
        self.assertNotIn("legalEntityIds", record)

    def test_shared_parent_category_is_not_limited_to_legal_entities(self):
        sink = make_sink(self.AS_CONFIG, stream="itemcustomfields")

        with patch.object(ImportSink, "hit_account_setup_search", return_value={"isSuccess": False}):
            record = sink.process_batch_record({
                "externalId": "bc-cat", "legalEntityId": 2, "custom_field_id": 5, "name": "Expenses", "code": "6",
                "isParentCategory": True,
            }, 0)

        self.assertNotIn("dependLegalEntityIds", record)
        self.assertNotIn("isParentCategory", record)

    def test_parent_unknown_to_account_setup_fails_the_record(self):
        sink = make_sink(self.AS_CONFIG, stream="itemcustomfields")

        with patch.object(ImportSink, "hit_account_setup_search", return_value={"isSuccess": False}), \
                patch.object(ImportSink, "lookup_account_setup_id_by_source_identity", return_value=None):
            record = sink.process_batch_record({
                "externalId": "bc-guid", "legalEntityId": 2, "custom_field_id": 5, "name": "Travel", "code": "6000",
                "parentExternalId": "bc-parent",
            }, 0)

        self.assertIn("Parent bc-parent not found in AccountSetup", record["_error"])

    def test_same_option_from_two_companies_is_sent_once_but_one_erp_id_in_two_fields_twice(self):
        sink = make_sink(self.AS_CONFIG, stream="itemcustomfields")

        merged = sink.merge_same_entity([
            {"externalId": "as-uuid", "custom_field_id": 5, "name": "Travel", "dependLegalEntityIds": [1]},
            {"externalId": "as-uuid", "custom_field_id": 9, "name": "Travel"},
            {"externalId": "as-uuid", "custom_field_id": 5, "name": "Travel", "dependLegalEntityIds": [2]},
        ])

        self.assertEqual(merged, [
            {"externalId": "as-uuid", "custom_field_id": 5, "name": "Travel", "dependLegalEntityIds": [1, 2]},
            {"externalId": "as-uuid", "custom_field_id": 9, "name": "Travel"},
        ])

    def test_only_update_existing_sends_the_ids_of_this_streams_fields(self):
        sink = make_sink({**CONFIG, "only_update_existing_records": [
            {"table": "GL Account", "custom_field_id": "5", "is_dcf": False, "is_icf": True},
            {"table": "Named only", "is_dcf": False, "is_icf": True},
            {"table": "Department", "custom_field_id": 9, "is_dcf": True, "is_icf": False},
            {"table": "suppliers", "is_dcf": False, "is_icf": False},
        ]}, stream="itemcustomfields")

        with patch.object(type(sink.ms_client), "request", return_value=response(202, {"records": []})) as post:
            sink.make_batch_request([{"externalId": "6000", "custom_field_id": 5}])

        self.assertEqual(post.call_args.args[2]["onlyUpdateExisting"], [5])


class HandleBatchResponseTest(unittest.TestCase):
    def test_queued_and_skipped_records_succeed_rejected_ones_fail(self):
        sink = make_sink()
        result = sink.handle_batch_response({
            "records": [],
            "result": {"records": [
                {"externalId": "V1", "status": "queued"},
                {"externalId": "V2", "status": "skipped"},
                {"externalId": None, "status": "rejected", "error": "externalId is required"},
            ]},
        })

        self.assertEqual(result["state_updates"], [
            {"externalId": "V1", "success": True, "status": "queued"},
            {"externalId": "V2", "success": True, "status": "skipped"},
            {"externalId": None, "success": False, "error": "externalId is required"},
        ])

    def test_precoro_id_known_to_ms_goes_into_the_state_for_hotglues_id_snapshot(self):
        sink = make_sink(stream="paymentterms")
        result = sink.handle_batch_response({
            "records": [],
            "result": {"records": [
                {"externalId": "30D", "status": "skipped", "precoroId": 555},
                {"externalId": "60D", "status": "queued", "precoroId": None},
            ]},
        })

        self.assertEqual(result["state_updates"], [
            {"externalId": "30D", "success": True, "status": "skipped", "id": 555},
            {"externalId": "60D", "success": True, "status": "queued"},
        ])

    def test_refused_batch_fails_every_record(self):
        sink = make_sink()

        with patch.object(type(sink.ms_client), "request", return_value=response(423, {"code": "USER_DISABLED"})):
            result = sink.handle_batch_response(sink.make_batch_request([{"externalId": "V1"}, {"externalId": "V2"}]))

        self.assertEqual([state["success"] for state in result["state_updates"]], [False, False])
        self.assertIn("423", result["state_updates"][0]["error"])

    def test_unreachable_ms_fails_every_record_instead_of_crashing_the_job(self):
        sink = make_sink()

        with patch.object(type(sink.ms_client), "request", side_effect=ConnectionError("down")):
            result = sink.handle_batch_response(sink.make_batch_request([{"externalId": "V1"}]))

        self.assertFalse(result["state_updates"][0]["success"])


class AccountSetupPatchTest(unittest.TestCase):
    """main's AccountSetup PATCH (entityId, name, mapField), made once the Precoro id is known."""

    CONFIG = AccountSetupTest.CONFIG
    RECORD = {"externalId": "bc-guid", "legalEntityId": 2, "name": "Acme", "currencies[]": "EUR"}

    def send(self, sink, ms_answer):
        search = {"isSuccess": True, "externalId": "as-uuid"}

        with patch.object(ImportSink, "hit_account_setup_search", return_value=search), \
                patch.object(ImportSink, "fetch_account_setup_records", return_value={"isSuccess": False}):
            record = sink.process_batch_record(dict(self.RECORD), 0)

        with patch.object(type(sink.ms_client), "request", return_value=response(202, ms_answer)):
            return sink.handle_batch_response(sink.make_batch_request([record]))

    def test_id_ms_answers_with_is_patched_to_account_setup_at_once(self):
        sink = make_sink(self.CONFIG)

        with patch.object(ImportSink, "hit_account_setup_patch") as account_setup_patch:
            result = self.send(sink, {"records": [{"externalId": "as-uuid", "status": "queued", "precoroId": 55}]})

        account_setup_patch.assert_called_once()
        as_external_id, precoro_id, record = account_setup_patch.call_args.args
        self.assertEqual((as_external_id, precoro_id), ("as-uuid", 55))
        self.assertEqual((record["name"], record["currencies[]"]), ("Acme", "EUR"))
        self.assertTrue(result["state_updates"][0]["success"])
        self.assertEqual(sink.account_setup_pending, {})

    def test_failed_patch_fails_the_record_like_before(self):
        sink = make_sink(self.CONFIG)

        with patch.object(ImportSink, "hit_account_setup_patch", side_effect=Exception("409")):
            result = self.send(sink, {"records": [{"externalId": "as-uuid", "status": "queued", "precoroId": 55}]})

        self.assertFalse(result["state_updates"][0]["success"])
        self.assertIn("AccountSetup Patch failed", result["state_updates"][0]["error"])

    def test_new_record_waits_for_its_id(self):
        sink = make_sink(self.CONFIG)

        with patch.object(ImportSink, "hit_account_setup_patch") as account_setup_patch:
            self.send(sink, {"records": [{"externalId": "as-uuid", "status": "queued"}]})

        account_setup_patch.assert_not_called()
        self.assertIn("as-uuid", sink.account_setup_pending)

    def test_patch_payload_is_mains_and_404_is_tolerated_only_when_asked(self):
        sink = make_sink(self.CONFIG)
        not_found = SimpleNamespace(status_code=404, text="Record not found", raise_for_status=lambda: (_ for _ in ()).throw(Exception("404")))

        with patch("target_precoro.account_setup.requests.patch", return_value=not_found) as http:
            self.assertIsNone(sink.hit_account_setup_patch("as-uuid", 55, {"name": "Acme", "currencies[]": "EUR"}, not_found_ok=True))
            with self.assertRaises(Exception):
                sink.hit_account_setup_patch("as-uuid", 55, {"name": "Acme", "currencies[]": "EUR"})

        self.assertEqual(http.call_args.args[0], "https://gw/integrations/api/hotglue/account_setup/as-uuid")
        self.assertEqual(http.call_args.kwargs["json"], {"entityId": 55, "name": "Acme", "mapField": "EUR"})

    def test_without_account_setup_nothing_is_patched(self):
        sink = make_sink()

        with patch.object(ImportSink, "hit_account_setup_patch") as account_setup_patch, \
                patch.object(type(sink.ms_client), "request", return_value=response(202, {"records": [{"externalId": "V1", "status": "queued", "precoroId": 5}]})):
            sink.handle_batch_response(sink.make_batch_request([sink.process_batch_record({"externalId": "V1", "name": "A"}, 0)]))

        account_setup_patch.assert_not_called()


class MsClientConfigTest(unittest.TestCase):
    def test_reaches_ms_with_the_top_level_settings(self):
        sink = make_sink({"url": "https://gateway.precoro.com/integrations/", "secret": "s", "companyId": 9})

        self.assertEqual(sink.ms_client.base_url, "https://gateway.precoro.com/integrations")
        self.assertEqual(sink.ms_client.company_id, "9")
        self.assertEqual(sink.ms_client.secret, "s")

    def test_the_account_setup_block_is_not_used_to_reach_ms(self):
        with self.assertRaisesRegex(ValueError, "url, companyId, secret"):
            make_sink({
                "AccountSetup": {"url": "https://gateway.precoro.com/integrations", "secret": "s", "companyId": 9},
            }).ms_client

    def test_missing_config_is_reported(self):
        with self.assertRaisesRegex(ValueError, "secret"):
            make_sink({"url": "https://gateway.precoro.com/integrations", "companyId": 9}).ms_client

    def test_the_target_does_not_start_without_them(self):
        with self.assertRaisesRegex(ValueError, "Missing config for precoro-ms-integrations: secret"):
            TargetPrecoro(config={"url": "https://gateway.precoro.com/integrations", "companyId": 9})

    def test_the_target_starts_with_them(self):
        TargetPrecoro(config=CONFIG)


if __name__ == "__main__":
    unittest.main()
