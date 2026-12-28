import json
import unittest

from services.audit_details import audit_details, read_audit_details


class AuditDetailsTest(unittest.TestCase):
    def test_only_known_operational_values_survive(self):
        fields = dict(email="private", password="private", full_name="private", name="private",
                      origin="https://example.test/?token=private", reason="private",
                      reference="private", product="private", nested={"token": "private"},
                      role={"password": "private"}, status="private@example.test",
                      stage='{"token":"private"}', unknown="private", amount_cents=123,
                      previous_close_id=4, correction_reason="conteo", is_active=False)
        expected = dict(reason_provided="True", amount_cents="123", previous_close_id="4",
                        correction_reason="conteo", is_active="False")
        self.assertEqual(audit_details(fields), expected)
        self.assertEqual(read_audit_details(json.dumps(fields)), expected)
        self.assertEqual(read_audit_details(json.dumps(expected)), expected)

    def test_module_history_retains_only_configuration_codes(self):
        raw = json.dumps(dict(enabled_modules=["CORE"], crm_timezone="America/Tijuana",
                              lending_entity_name="private", config_json={"secret": "private"}))
        clean = audit_details(dict(before=raw, after="bad", correction_reason="private"))
        self.assertEqual(set(clean), {"before"})
        self.assertEqual(json.loads(clean["before"]), dict(enabled_modules=["CORE"], crm_timezone="America/Tijuana"))
        self.assertEqual(audit_details({"before": raw}, 5), {})

    def test_legal_entity_stays_in_platform_record_and_api_paths_have_no_query(self):
        raw = json.dumps(dict(enabled_modules=["CORE"], lending_entity_name="Example S.A.", token="private"))
        stored = audit_details(dict(after=raw), include_lender=True)
        self.assertEqual(json.loads(stored["after"])["lending_entity_name"], "Example S.A.")
        self.assertNotIn("private", stored["after"])
        self.assertNotIn("Example", read_audit_details(json.dumps(stored))["after"])
        path = "/api/broker/cases/1/submissions/2/select"
        self.assertEqual(audit_details({"path": path}), {"path": path})
        self.assertEqual(audit_details({"path": path + "?token=private"}), {})

    def test_booking_links_survive_without_free_text_references(self):
        stored = audit_details({"estate_id": 42, "reference": "VTA-000001/2"})
        self.assertEqual(stored, {"estate_id": "42", "reference": "VTA-000001/2"})
        self.assertEqual(read_audit_details(json.dumps(stored)), stored)
        for bad in ("private", "VTA-000001/2?email=private", "VTA-000001/2 extra", "VTA-1/0"):
            self.assertEqual(audit_details({"reference": bad, "estate_id": bad}), {})

    def test_calendar_metadata_rejects_free_text_and_partial_ids(self):
        fields = dict(assigned_user_id=23, previous_assigned_user_id=42, previous_interaction_id=51,
                      duration_minutes=45, provider_count=2, review_count=0)
        expected = {key: str(value) for key, value in fields.items()}
        stored = audit_details(dict(fields, service_name="private", provider_name="private",
                                    original_booking=fields, notes="private"))
        self.assertEqual(stored, expected)
        self.assertEqual(read_audit_details(json.dumps(stored)), expected)
        for bad in ("private", "12abc", "007", False, -1, 2.5, [], {}, None):
            self.assertEqual(audit_details(dict.fromkeys(fields, bad)), {})
        self.assertEqual(audit_details(dict(assigned_user_id=1024, duration_minutes=35), 3), {})

    def test_bad_history_is_not_echoed(self):
        for raw in (None, "private", "[]", "null", "[1]", "[" * 2000, '{"email":"private"}'):
            self.assertIsNone(read_audit_details(raw))

    def test_fields_and_limits(self):
        self.assertEqual(audit_details(dict(fields=["status", "price"], revision=11)),
                         {"updated_fields": "status,price", "revision": "11"})
        self.assertEqual(audit_details(dict(role="OWNER_ADMIN"), 5), {"role": "OWNER"})
