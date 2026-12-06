import copy
import json
import unittest
from pathlib import Path

from validate_fixtures import validate


class FixtureValidationTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("fixtures.json").read_text())

    def rejected(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises((AssertionError, KeyError, ValueError)):
            validate(data)

    def test_shipped_snapshot(self):
        self.assertEqual(validate(self.data)["status"], "passed")

    def test_changed_identity_is_rejected(self):
        self.rejected(lambda d: d["entities"]["atlas_person_tri_dao"].update(name="Unrecorded name"))

    def test_invented_role_is_rejected(self):
        self.rejected(lambda d: d["entities"]["atlas_person_tri_dao"].update(currentRole="Professor"))

    def test_changed_rationale_is_rejected(self):
        self.rejected(lambda d: d["entities"]["atlas_person_tri_dao"].update(whyTracked="Invented biography"))

    def test_promoted_relationship_is_rejected(self):
        self.rejected(lambda d: next(iter(d["relationships"].values())).update(kind="factual"))

    def test_missing_relationship_provenance_is_rejected(self):
        self.rejected(lambda d: next(iter(d["relationships"].values())).update(provenance=[]))

    def test_missing_graph_endpoint_is_rejected(self):
        self.rejected(lambda d: next(iter(d["relationships"].values())).update(toId="invented-person"))

    def test_retimed_event_is_rejected(self):
        self.rejected(lambda d: next(iter(d["events"].values())).update(capturedAt="2026-10-04T12:00:00Z"))

    def test_corrupt_record_hash_is_rejected(self):
        self.rejected(lambda d: next(iter(d["provenanceRecords"].values())).update(sha256="0" * 64))

    def test_cross_version_join_is_rejected(self):
        self.rejected(lambda d: next(iter(d["events"].values())).update(versionId="unknown-version"))

    def test_fabricated_annotation_is_rejected(self):
        self.rejected(lambda d: d["annotations"].append({"id": "not-a-real-note"}))

    def test_shared_full_body_is_rejected(self):
        self.rejected(lambda d: next(iter(d["documentVersions"].values())).update(body="Full body must remain local"))

    def test_changed_local_body_is_rejected(self):
        version = next(iter(self.data["documentVersions"].values()))
        local = {"distribution": "local_only_do_not_upload_without_rights_review", "documents": {version["id"]: {"body": "Changed text", "bodyHash": version["bodyHash"]}}}
        with self.assertRaises(AssertionError):
            validate(self.data, local)


if __name__ == "__main__":
    unittest.main()
