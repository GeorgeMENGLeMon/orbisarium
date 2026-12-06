import copy
import json
import unittest

from build_fixtures import HERE, METHOD_ID, PAPER_ID, build_grounded, build_synthetic
from validate_fixtures import check_bundle, validate


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = json.loads((HERE.parent / "fixtures.json").read_text())
        cls.grounded = build_grounded(cls.base)
        cls.synthetic = build_synthetic()

    def rejects(self, bundle, edit, message):
        value = copy.deepcopy(bundle)
        edit(value)
        with self.assertRaisesRegex(ValueError, message):
            check_bundle(value)

    def test_grounded_passes_with_legacy_origin_in_source_records(self):
        self.assertGreater(check_bundle(self.grounded)["sourcePointerChecks"], 100)

    def test_synthetic_passes(self):
        self.assertEqual(check_bundle(self.synthetic)["questions"], 2)

    def test_all_deterministic_exports_match(self):
        self.assertEqual(validate(self.grounded, self.synthetic, self.base)["status"], "passed")

    def test_candidate_factual_is_not_hypothesis(self):
        a = self.synthetic["assertions"]["fixture_candidate_affiliation@1"]
        self.assertEqual((a["epistemicCategory"], a["verification"]["state"]), ("factual", "candidate"))

    def test_two_axes_many_to_many_and_unassigned_signal(self):
        q = self.synthetic["questions"]["fixture_question_a"]
        self.assertEqual(len(q["threadIds"]), 2)
        self.assertGreater(len(self.synthetic["threads"][q["threadIds"][0]]["objectLinks"]), 2)
        self.assertEqual(self.synthetic["signals"]["fixture_signal_unassigned"]["threadIds"], [])
        self.assertEqual(self.synthetic["entities"]["fixture_person_b"]["tracking"], "not_tracked")

    def test_real_profile_remains_sparse(self):
        e = self.grounded["entities"]["person_lilian_weng"]
        self.assertEqual((e["portrait"], e["currentFactRefs"], e["tracking"]), (None, [], "unknown"))

    def test_react_groups_and_no_invented_news(self):
        search = self.grounded["searches"][0]
        self.assertEqual([i["object"]["id"] for i in search["groups"]["matches"]["items"]], [METHOD_ID, PAPER_ID])
        self.assertEqual([len(g["items"]) for g in search["groups"].values()], [2, 2, 2])
        self.assertTrue(all(i["object"]["kind"] == "document" for i in search["groups"]["mentioned_in"]["items"]))

    def test_strict_graph_does_not_promote_directory(self):
        strict, small, medium = self.grounded["neighborhoods"]
        self.assertEqual([len(g["nodes"]) for g in (strict, small, medium)], [1, 6, 15])
        self.assertFalse(strict["query"]["includeIdentityCandidates"])
        self.assertTrue(small["query"]["includeIdentityCandidates"])
        self.assertEqual(medium["query"]["maxHops"], 2)

    def test_missing_source_pointer_rejected(self):
        self.rejects(self.grounded, lambda b: b["entities"][METHOD_ID]["provenance"]["/displayName"][0].update(path="/missing"), "Missing source pointer")

    def test_changed_record_hash_rejected(self):
        self.rejects(self.grounded, lambda b: next(iter(b["provenanceRecords"].values()))["fields"].update(invented=True), "Record hash mismatch")

    def test_invented_name_rejected_by_rebuild(self):
        b = copy.deepcopy(self.grounded)
        b["entities"]["person_lilian_weng"]["displayName"] = "Invented biography"
        with self.assertRaisesRegex(ValueError, "Grounded fixture drifted"):
            validate(b, self.synthetic, self.base)

    def test_evidence_cannot_support_question(self):
        self.rejects(self.synthetic, lambda b: b["evidence"]["fixture_evidence_support"]["uses"][0]["target"].update(kind="question"), "cannot support a question")

    def test_temporal_projection_cannot_diverge(self):
        self.rejects(self.synthetic, lambda b: b["temporalFacts"]["fixture_affiliation_b@1"].update(predicate="authored"), "diverged")

    def test_missing_supported_factual_evidence_rejected(self):
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_b@1"].update(evidenceIds=[]), "lacks scoped evidence")

    def test_relation_cannot_collapse_category_and_state(self):
        self.rejects(self.synthetic, lambda b: b["relations"]["relation_fixture_candidate_affiliation_r1"].update(epistemicCategory="research_hypothesis"), "dimensions diverged")

    def test_invalid_supersession_rejected(self):
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_a@2"]["supersedes"].update(revision=3), "Invalid supersession")

    def test_historical_fact_not_current(self):
        self.rejects(self.synthetic, lambda b: b["entities"]["fixture_person_a"]["currentFactRefs"].append({"id": "fixture_affiliation_a", "revision": 2}), "promoted to current")

    def test_year_precision_not_midnight(self):
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_a@1"]["validFrom"].update(value="2023-01-01T00:00:00Z"), "precision/value mismatch")

    def test_graph_find_cannot_leak_mentions(self):
        def edit(b):
            graph_find = b["searches"][1]
            graph_find["groups"]["mentioned_in"] = b["searches"][0]["groups"]["mentioned_in"]
        self.rejects(self.grounded, edit, "Graph Find leaked body results")

    def test_duplicate_search_object_rejected(self):
        def edit(b):
            item = copy.deepcopy(b["searches"][0]["groups"]["matches"]["items"][0])
            item.update(group="related", rankTier=5)
            b["searches"][0]["groups"]["related"]["items"].append(item)
            b["searches"][0]["groups"]["related"]["total"] += 1
        self.rejects(self.grounded, edit, "Duplicate object")

    def test_graph_hop_count_rejected(self):
        self.rejects(self.grounded, lambda b: b["neighborhoods"][1]["nodes"][1].update(hopCount=3), "hop bounds")

    def test_candidate_browsing_requires_explicit_flag(self):
        self.rejects(self.grounded, lambda b: b["neighborhoods"][1]["query"].update(includeIdentityCandidates=False), "promoted candidate")

    def test_hypothesis_requires_explicit_query(self):
        self.rejects(self.synthetic, lambda b: b["neighborhoods"][1]["query"].update(includeHypotheses=False), "includes hypothesis")

    def test_unresolved_homepage_diff_cannot_revise_fact(self):
        self.rejects(self.synthetic, lambda b: b["monitoringCases"][0].update(revisedFactRef={"id": "fixture_candidate_affiliation", "revision": 1}), "promoted to fact")

    def test_synthetic_origin_cannot_enter_real_bundle(self):
        self.rejects(self.grounded, lambda b: b["entities"][METHOD_ID].update(origin="synthetic_contract_case"), "Fictional view")

    def test_disputed_answer_cannot_resolve_question(self):
        self.rejects(self.synthetic, lambda b: b["questions"]["fixture_question_a"].update(status="resolved"), "without supported answer")

    def test_directory_cannot_establish_authorship(self):
        def edit(b):
            a = next(a for a in b["assertions"].values() if a["verification"]["basis"] == "catalogue_assignment")
            a["predicate"] = "authored"
            for r in b["relations"].values():
                if r["assertion"]["id"] == a["id"]:
                    r["meaning"] = "authored"
        self.rejects(self.grounded, edit, "Catalogue assignment")

    def test_snapshot_and_facts_expose_cutoff_and_freshness(self):
        for b in (self.grounded, self.synthetic):
            for value in list(b["entities"].values()) + list(b["temporalFacts"].values()):
                self.assertIsNotNone(value["asOf"])
                self.assertIn(value["freshness"], ("unknown", "historical", "recent_observation"))

    def test_snapshot_missing_freshness_rejected(self):
        self.rejects(self.grounded, lambda b: b["entities"][METHOD_ID].pop("freshness"), "Snapshot cutoff/freshness missing")

    def test_fact_missing_cutoff_rejected(self):
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_b@1"].pop("asOf"), "Assertion cutoff/freshness missing")

    def test_correction_and_retraction_preserve_prior_revision(self):
        a = self.synthetic["assertions"]
        self.assertEqual(a["fixture_affiliation_a@2"]["revisionAction"], "correction")
        self.assertEqual(a["fixture_candidate_affiliation@2"]["revisionAction"], "retraction")
        self.assertIn("fixture_candidate_affiliation@1", a)
        self.assertNotEqual(a["fixture_candidate_affiliation@2"]["verification"]["state"], "refuted")

    def test_revision_action_requires_prior_and_reason(self):
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_a@2"].update(supersedes=None), "Revision action requires prior revision")
        self.rejects(self.synthetic, lambda b: b["assertions"]["fixture_affiliation_a@2"].update(revisionReason=""), "Revision action requires reason")

    def test_explicit_supersession_supported(self):
        b = copy.deepcopy(self.synthetic)
        for table in ("assertions", "temporalFacts"):
            b[table]["fixture_affiliation_a@2"]["revisionAction"] = "supersession"
        self.assertEqual(check_bundle(b)["datasetClass"], "synthetic")

    def test_retraction_not_current(self):
        self.rejects(self.synthetic, lambda b: b["entities"]["fixture_person_b"]["currentFactRefs"].append({"id": "fixture_candidate_affiliation", "revision": 2}), "promoted to current")

    def test_supported_page_change_still_requires_verified_signal(self):
        def edit(b):
            c = b["monitoringCases"][0]
            c["candidateChange"]["state"] = "supported"
            c["revisedFactRef"] = {"id": "fixture_affiliation_a", "revision": 2}
        self.rejects(self.synthetic, edit, "Assertion revision requires verified Signal")

    def test_signal_cannot_skip_candidate_or_capture(self):
        self.rejects(self.synthetic, lambda b: b["monitoringCases"][0].update(candidateChange=None, verifiedSignalId="fixture_signal_unassigned"), "Signal requires supported CandidateChange")
        def edit(b):
            c = b["monitoringCases"][0]
            c["capture"]["state"] = "failed"
            c["candidateChange"]["state"] = "supported"
            c["verifiedSignalId"] = "fixture_signal_unassigned"
        self.rejects(self.synthetic, edit, "Observation requires successful CaptureResult")

    def test_search_match_explanation_required(self):
        for field in ("matchReason", "matchedField"):
            for value in ("", "   ", 1):
                self.rejects(self.grounded, lambda b: b["searches"][0]["groups"]["matches"]["items"][0].update({field: value}), "Search explanation/group missing")

    def test_neighborhood_exposes_mixed_history_and_current_basis(self):
        node = self.synthetic["neighborhoods"][0]["nodes"][1]
        self.assertEqual({c["temporalStatus"] for c in node["relationContext"]}, {"current", "historical"})
        self.assertTrue(all(c["evidenceIds"] and c["verification"]["state"] == "supported" for c in node["relationContext"]))

    def test_neighborhood_relation_context_cannot_diverge(self):
        self.rejects(self.synthetic, lambda b: b["neighborhoods"][0]["nodes"][1].update(relationContext=[]), "Neighborhood relation context incomplete")
        self.rejects(self.synthetic, lambda b: b["neighborhoods"][0]["nodes"][1]["relationContext"][0].update(temporalStatus="current"), "Neighborhood relation context diverged")


if __name__ == "__main__":
    unittest.main()
