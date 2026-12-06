"""Export acceptance: one portable packet, two explicitly separate datasets."""
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def module(name):
    path = HERE / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


class UIExportTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((HERE / "export_ui_fixtures.py").exists(), "Portable UI export builder is missing")
        self.build = module("export_ui_fixtures")
        self.validate = module("validate_ui_export")
        self.packet = self.build.build_export()

    def test_all_required_references_and_provenance_resolve(self):
        result = self.validate.validate_export(self.packet)
        self.assertEqual(result["unresolvedRefs"], [])
        self.assertGreater(result["provenancePointers"], 100)

    def test_generated_packet_is_replayable_and_current(self):
        self.assertEqual(self.build.serialize(self.packet), self.build.serialize(self.build.build_export()))
        saved = json.loads((HERE / "design-handoff/design-handoff.json").read_text())
        self.assertEqual(self.packet, saved)

    def test_validation_needs_only_the_packet_not_repository_or_database(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "packet.json"
            path.write_bytes(self.build.serialize(self.packet))
            self.assertEqual(self.validate.validate_export(json.loads(path.read_text()))["unresolvedRefs"], [])

    def test_same_person_exercises_all_four_neighborhood_groups(self):
        models = self.packet["datasets"]["synthetic"]["models"]
        graph = next(g for g in models["neighborhoods"] if g["id"] == "design-person-history")
        members = {group: [n for n in graph["nodes"] if group in n["memberships"]]
                   for group in ("core", "network", "context", "history")}
        self.assertTrue(all(members.values()))
        self.assertTrue(any(n["object"]["kind"] in ("work", "concept") for n in members["core"]))
        self.assertTrue(any(n["object"]["kind"] == "person" for n in members["network"]))
        self.assertTrue(any(n["object"]["kind"] == "organization" for n in members["context"]))
        for node in graph["nodes"]:
            self.assertTrue(node["inclusionReason"])
            for context in node["relationContext"]:
                self.assertIn(context["relationId"], models["relations"])
                self.assertIn(context["epistemicCategory"], ("factual", "semantic", "research_hypothesis"))
                self.assertTrue(context["evidenceIds"])

    def test_profiles_are_explicitly_fictional_and_sparse_profile_stays_sparse(self):
        models = self.packet["datasets"]["synthetic"]["models"]
        person = models["entities"]["fixture_person_a"]
        self.assertEqual({c["type"] for c in person["sourceChannels"]}, {"homepage", "scholar", "github", "linkedin"})
        self.assertTrue(all(c["url"].startswith("https://example.invalid/") for c in person["sourceChannels"]))
        sparse = models["entities"]["fixture_person_b"]
        self.assertEqual(sparse["sourceChannels"], [])
        self.assertEqual(sparse["currentFactRefs"], [])

    def test_grounded_signal_bindings_are_not_invented_or_promoted(self):
        original = json.loads((HERE / "grounded.json").read_text())
        models = self.packet["datasets"]["grounded"]["models"]
        bound = [s for s in models["signals"].values() if s["involvedObjects"]]
        self.assertGreaterEqual(len(bound), 2)
        for signal in models["signals"].values():
            self.assertEqual(signal, original["signals"][signal["id"]])
            self.assertNotEqual(signal["state"], "verified")
        self.assertTrue(any(not s["involvedObjects"] for s in models["signals"].values()))

    def test_react_search_has_exact_related_and_inline_document_mentions(self):
        dataset = self.packet["datasets"]["grounded"]
        search = next(s for s in dataset["models"]["searches"] if s["query"] == "ReAct")
        self.assertEqual(search["groups"]["matches"]["items"][0]["matchKind"], "exact")
        self.assertTrue(any(i["object"]["kind"] == "work" for i in search["groups"]["matches"]["items"]))
        self.assertEqual({i["object"]["kind"] for i in search["groups"]["related"]["items"]}, {"person", "concept"})
        for item in search["groups"]["mentioned_in"]["items"]:
            self.assertIn(item["object"]["id"], dataset["repositoryDocuments"])
            self.assertIn("react", item["snippet"]["text"].lower())
            self.assertTrue(item["matchReason"] and item["matchedField"])

    def test_historical_fact_is_not_current_and_categories_remain_distinct(self):
        models = self.packet["datasets"]["synthetic"]["models"]
        current = models["entities"]["fixture_person_a"]["currentFactRefs"]
        self.assertNotIn({"id": "fixture_affiliation_a", "revision": 2}, current)
        self.assertEqual(models["assertions"]["fixture_candidate_affiliation@1"]["epistemicCategory"], "factual")
        self.assertEqual(models["assertions"]["fixture_hypothesis_transfer@1"]["epistemicCategory"], "research_hypothesis")

    def test_rejects_missing_snapshot(self):
        packet = copy.deepcopy(self.packet)
        del packet["datasets"]["grounded"]["models"]["entities"]["fixture_work_arxiv_2210_03629"]
        with self.assertRaisesRegex(ValueError, "object|snapshot"):
            self.validate.validate_export(packet)

    def test_rejects_missing_document_version(self):
        packet = copy.deepcopy(self.packet)
        dataset = packet["datasets"]["grounded"]
        version = next(s["documentVersionId"] for s in dataset["models"]["signals"].values())
        del dataset["documentVersions"][version]
        with self.assertRaisesRegex(ValueError, "version"):
            self.validate.validate_export(packet)

    def test_rejects_missing_provenance_pointer(self):
        packet = copy.deepcopy(self.packet)
        record = next(iter(packet["datasets"]["grounded"]["models"]["provenanceRecords"]))
        del packet["datasets"]["grounded"]["models"]["provenanceRecords"][record]
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.validate.validate_export(packet)

    def test_rejects_cross_dataset_reference(self):
        packet = copy.deepcopy(self.packet)
        signal = next(iter(packet["datasets"]["grounded"]["models"]["signals"].values()))
        signal["involvedObjects"] = [{"object": {"id": "fixture_person_a", "kind": "person"}, "role": "official_source"}]
        with self.assertRaisesRegex(ValueError, "object|snapshot"):
            self.validate.validate_export(packet)

    def test_rejects_corrupted_source_record(self):
        packet = copy.deepcopy(self.packet)
        next(iter(packet["datasets"]["grounded"]["models"]["provenanceRecords"].values()))["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "hash"):
            self.validate.validate_export(packet)

    def test_rejects_missing_evidence_attachment(self):
        packet = copy.deepcopy(self.packet)
        models = packet["datasets"]["synthetic"]["models"]
        answer = next(iter(models["answers"].values()))
        answer["evidenceIds"] = []
        with self.assertRaisesRegex(ValueError, "attachment"):
            self.validate.validate_export(packet)

    def test_rejects_missing_graph_explanation(self):
        packet = copy.deepcopy(self.packet)
        graph = next(g for g in packet["datasets"]["synthetic"]["models"]["neighborhoods"] if g["id"] == "design-person-history")
        graph["nodes"][1]["relationContext"][0].pop("epistemicCategory")
        with self.assertRaisesRegex(ValueError, "category"):
            self.validate.validate_export(packet)

    def test_rejects_unresolved_reframed_question(self):
        packet = copy.deepcopy(self.packet)
        question = next(q for q in packet["datasets"]["synthetic"]["models"]["questions"].values() if q["reframes"])
        question["reframes"][0]["questionId"] = "fixture_missing_question"
        with self.assertRaisesRegex(ValueError, "reframe"):
            self.validate.validate_export(packet)

    def test_rejects_wrong_question_revision_identity(self):
        packet = copy.deepcopy(self.packet)
        packet["datasets"]["synthetic"]["models"]["questionRevisions"]["fixture_question_a@1"]["questionId"] = "fixture_missing_question"
        with self.assertRaisesRegex(ValueError, "Question revision"):
            self.validate.validate_export(packet)

    def test_rejects_unresolved_body_metadata_locator(self):
        packet = copy.deepcopy(self.packet)
        version = next(iter(packet["datasets"]["grounded"]["documentVersions"].values()))
        version["bodyLocator"]["representationId"] = "missing_representation"
        with self.assertRaisesRegex(ValueError, "Body metadata"):
            self.validate.validate_export(packet)

    def test_rejects_nonincident_graph_context(self):
        packet = copy.deepcopy(self.packet)
        graph = packet["datasets"]["synthetic"]["models"]["neighborhoods"][1]
        collaborator = next(n for n in graph["nodes"] if n["object"]["id"] == "fixture_person_c")
        organization = next(n for n in graph["nodes"] if n["object"]["id"] == "fixture_organization_c")
        collaborator["relationContext"] = copy.deepcopy(organization["relationContext"])
        with self.assertRaisesRegex(ValueError, "incident"):
            self.validate.validate_export(packet)

    def test_rejects_expired_current_affiliation(self):
        packet = copy.deepcopy(self.packet)
        models = packet["datasets"]["synthetic"]["models"]
        key = "fixture_design_affiliated_with@1"
        models["assertions"][key]["validTo"] = {"value": "2026-09-30", "precision": "day"}
        models["temporalFacts"][key] = copy.deepcopy(models["assertions"][key])
        with self.assertRaisesRegex(ValueError, "applicability"):
            self.validate.validate_export(packet)

    def test_rejects_unknown_affiliation_as_current(self):
        packet = copy.deepcopy(self.packet)
        packet["datasets"]["synthetic"]["models"]["entities"]["fixture_person_a"]["currentFactRefs"].append({"id": "fixture_affiliation_b", "revision": 1})
        with self.assertRaisesRegex(ValueError, "applicability"):
            self.validate.validate_export(packet)

    def test_supported_fact_requires_exact_support_not_just_evidence_id(self):
        for mutation in ("empty", "contradicts"):
            with self.subTest(mutation=mutation):
                packet = copy.deepcopy(self.packet)
                evidence = packet["datasets"]["synthetic"]["models"]["evidence"]["fixture_design_authored_evidence"]
                if mutation == "empty":
                    evidence["uses"] = []
                else:
                    evidence["uses"][0]["polarity"] = "contradicts"
                with self.assertRaisesRegex(ValueError, "supporting use"):
                    self.validate.validate_export(packet)

    def test_rejects_catalogue_as_authorship(self):
        packet = copy.deepcopy(self.packet)
        models = packet["datasets"]["grounded"]["models"]
        claim = next(a for a in models["assertions"].values() if a["epistemicCategory"] == "semantic")
        claim["predicate"] = "authored"
        for relation in models["relations"].values():
            if relation["assertion"]["id"] == claim["id"]:
                relation["meaning"] = "authored"
        with self.assertRaisesRegex(ValueError, "Catalogue"):
            self.validate.validate_export(packet)

    def test_rejects_self_supersession(self):
        packet = copy.deepcopy(self.packet)
        models = packet["datasets"]["synthetic"]["models"]
        key = "fixture_affiliation_a@2"
        models["assertions"][key]["supersedes"] = {"id": "fixture_affiliation_a", "revision": 2}
        models["temporalFacts"][key] = copy.deepcopy(models["assertions"][key])
        with self.assertRaisesRegex(ValueError, "revision chain"):
            self.validate.validate_export(packet)

    def test_rejects_invented_grounded_signal_author(self):
        packet = copy.deepcopy(self.packet)
        models = packet["datasets"]["grounded"]["models"]
        signal = next(s for s in models["signals"].values() if s["involvedObjects"])
        signal["involvedObjects"].append({"object": models["entities"]["atlas_person_tri_dao"]["ref"], "role": "author"})
        with self.assertRaisesRegex(ValueError, "Signal provenance derivation"):
            self.validate.validate_export(packet)

    def test_rejects_fabricated_search_excerpt(self):
        packet = copy.deepcopy(self.packet)
        packet["datasets"]["grounded"]["models"]["searches"][0]["groups"]["mentioned_in"]["items"][0]["snippet"]["text"] = "ReAct proved a fabricated breakthrough."
        with self.assertRaisesRegex(ValueError, "Search snippet"):
            self.validate.validate_export(packet)

    def test_rejects_invented_graph_temporal_status(self):
        packet = copy.deepcopy(self.packet)
        graph = packet["datasets"]["synthetic"]["models"]["neighborhoods"][1]
        context = next(c for n in graph["nodes"] for c in n["relationContext"] if c["temporalStatus"] == "historical")
        context["temporalStatus"] = "current"
        with self.assertRaisesRegex(ValueError, "Graph temporal applicability"):
            self.validate.validate_export(packet)

    def test_rejects_missing_signal_publication_time(self):
        packet = copy.deepcopy(self.packet)
        next(iter(packet["datasets"]["grounded"]["models"]["signals"].values()))["timeBasis"] = "published"
        with self.assertRaisesRegex(ValueError, "Signal time basis"):
            self.validate.validate_export(packet)


if __name__ == "__main__":
    unittest.main()
