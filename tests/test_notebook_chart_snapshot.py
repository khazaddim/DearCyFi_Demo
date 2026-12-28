"""Focused tests for the standalone synthetic handoff and study policies."""

import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from notebook_chart_demo.fixtures import (
    WINDOW_IDS, candle_eligibility, comparison_diagnostic, make_snapshot,
    select_candle_revisions, select_quote_pair,
)
from notebook_chart_demo.snapshot import (
    MAX_BYTES, MAX_RECORDS, MAX_WINDOWS, export_snapshot, load_snapshot, validate_snapshot,
)


def iso(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


class FixturePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = make_snapshot()
        cls.windows = {item["window_id"]: item for item in cls.document["windows"]}
        cls.records = {item["record_id"]: item for item in cls.document["records"]}
        cls.calculations = {item["calculation_id"]: item for item in cls.document["analytics"]}

    def test_identity_selection_and_reproducibility(self):
        first = make_snapshot("dataset", 7, ["both", "neither"])
        second = make_snapshot("dataset", 7, ["both", "neither"])
        self.assertEqual(first, second)
        self.assertEqual(first["dataset_id"], "dataset")
        self.assertEqual(first["dataset_generation"], 7)
        self.assertEqual(first["scope"]["selected_window_ids"], ["both", "neither"])
        self.assertEqual(len(first["windows"]), 2)
        self.assertEqual(make_snapshot(window_ids=["neither", "both"])["scope"]["selected_window_ids"], ["neither", "both"])
        for ids in ([], ["both", "both"], ["absent"], "both", [None]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                make_snapshot(window_ids=ids)
        self.assertEqual([w["window_id"] for w in self.document["windows"]], list(WINDOW_IDS))

    def test_all_change_classes_and_distinct_revisions(self):
        for case in ("both", "neither", "option_only", "spy_only"):
            self.assertEqual(self.windows[case]["close_changes"]["class"], case)
        for case in ("volume_only", "repeated"):
            w = self.windows[case]
            self.assertEqual(w["close_changes"]["class"], "neither")
            self.assertNotEqual(w["option_early_id"], w["option_late_id"])
            early, late = (self.records[w[f"option_{name}_id"]]["values"] for name in ("early", "late"))
            self.assertEqual(early["close"], late["close"])
            self.assertEqual(early == late, case == "repeated")
        canonical = self.windows["both"]
        self.assertEqual([self.records[canonical[f"option_{r}_id"]]["values"]["close"] for r in ("early", "late")], [2.71, 2.69])
        self.assertEqual([self.records[canonical[f"spy_{r}_id"]]["values"]["close"] for r in ("early", "late")], [759.6301, 759.66])
        self.assertAlmostEqual(canonical["close_changes"]["option"]["value"], -0.02)
        self.assertAlmostEqual(canonical["close_changes"]["spy"]["value"], 0.0299)
        self.assertTrue(canonical["eligibility"]["option_late"]["eligible"])
        early = self.records[canonical["option_early_id"]]
        late = self.records[canonical["option_late_id"]]
        self.assertEqual(early["observation_status"], "not_completed_with_grace")
        self.assertEqual(late["event_time_utc"], canonical["boundary_utc"])
        self.assertNotEqual(late["event_time_utc"], late["receipt_time_utc"])

    def test_missing_and_shared_revisions(self):
        missing = self.windows["missing_early"]
        self.assertIsNone(missing["option_early_id"])
        self.assertIsNotNone(missing["option_late_id"])
        self.assertIsNone(missing["close_changes"]["option"]["value"])
        self.assertTrue(missing["close_changes"]["option"]["reason"])
        shared = self.windows["shared_revision"]
        self.assertEqual(shared["option_early_id"], shared["option_late_id"])
        self.assertFalse(shared["eligibility"]["option_late"]["eligible"])
        self.assertIsNone(shared["close_changes"]["option"]["value"])

    def test_one_minute_intervals_and_late_cutoff(self):
        for window in self.document["windows"]:
            boundary = datetime.fromisoformat(window["boundary_utc"].replace("Z", "+00:00"))
            for instrument in ("option", "spy"):
                for role in ("early", "late"):
                    rid = window[f"{instrument}_{role}_id"]
                    if rid is None:
                        continue
                    row = self.records[rid]
                    self.assertEqual(row["interval_start_utc"], iso(boundary - timedelta(seconds=60)))
                    self.assertEqual(row["interval_end_utc"], iso(boundary))
        for name, eligible in (("below_15", False), ("at_15", True), ("above_15", True)):
            self.assertEqual(self.windows[name]["eligibility"]["option_late"]["eligible"], eligible)
        self.assertIn("15-second", self.windows["below_15"]["eligibility"]["option_late"]["reason"])

    def test_invalid_latest_never_rescues_older_revision(self):
        for name, expected_reason in (("invalid_latest", "quality"), ("invalid_volume", "Volume"),
                                      ("invalid_count", "Count"), ("invalid_ohlc", "OHLC")):
            window = self.windows[name]
            self.assertFalse(window["eligibility"]["option_late"]["eligible"])
            self.assertIn(expected_reason, window["eligibility"]["option_late"]["reason"])
            self.assertTrue(window["option_late_id"].endswith(":late"))
            self.assertIsNone(window["close_changes"]["option"]["value"])
            view = next(v for v in self.document["series_views"] if v["chart_role"] == "option" and v["series_id"] == "late_candles")
            late_views = [v for v in self.document["series_views"] if v["chart_role"] == "option" and v["series_id"].startswith("late_candles")]
            self.assertNotIn(window["option_late_id"], [rid for v in late_views for rid in v["record_ids"]])
            self.assertIn(window["option_late_id"], [item["record_id"] for item in view["omitted"]])
        window = self.windows["invalid_latest"]
        revisions = [r for r in self.document["records"] if r["record_id"].startswith("invalid_latest:option:candle:")]
        _, latest = select_candle_revisions(window["boundary_utc"], list(reversed(revisions)))
        self.assertEqual(latest["record_id"], window["option_late_id"])
        older = next(r for r in revisions if r["record_id"].endswith(":older-valid"))
        self.assertTrue(candle_eligibility(older, window["boundary_utc"], late=True)["eligible"])

    def test_single_record_supplemental_views_preserve_exact_ids_and_times(self):
        for chart in ("option", "spy"):
            views = [v for v in self.document["series_views"]
                     if v["chart_role"] == chart and v["series_id"].startswith("late_candles")]
            self.assertEqual([v["series_id"] for v in views],
                             ["late_candles"] + [f"late_candles:{i}" for i in range(1, len(views))])
            self.assertTrue(all(len(v["record_ids"]) <= 1 for v in views))
            self.assertTrue(all(not v["omitted"] for v in views[1:]))
            expected = []
            for window in self.document["windows"]:
                rid = window[f"{chart}_late_id"]
                if rid and candle_eligibility(self.records[rid], window["boundary_utc"], late=False)["eligible"]:
                    expected.append(rid)
            self.assertEqual([rid for v in views for rid in v["record_ids"]], expected)
            for view in views:
                if view["record_ids"]:
                    row = self.records[view["record_ids"][0]]
                    self.assertEqual(view["plot_times_utc"], [row["interval_start_utc"]])
                    self.assertEqual(view["plot_values"], [row["values"]])

    def test_exact_quote_cutoffs_ties_and_policy(self):
        t = datetime(2025, 1, 1, tzinfo=timezone.utc)
        def quote(name, seconds, sequence=0):
            return {"record_id": name, "receipt_time_utc": iso(t + timedelta(seconds=seconds)), "receipt_sequence": sequence}
        # t is excluded; exactly two seconds is included; later sequence wins ties.
        options = [quote("at-boundary", 0), quote("old", -2.000001), quote("eligible", -2, 1), quote("tie", -2, 2)]
        spies = [quote("too-old", -4.000001), quote("exact", -4), quote("same", -2, 1)]
        option, spy, skew = select_quote_pair(iso(t), options, spies)
        self.assertEqual((option["record_id"], spy["record_id"], skew), ("tie", "same", 0))
        _, spy, skew = select_quote_pair(iso(t), options, spies[:2])
        self.assertEqual((spy["record_id"], skew), ("exact", 2))
        self.assertEqual(select_quote_pair(iso(t), [options[0], options[1]], spies), (None, None, None))
        option, spy, skew = select_quote_pair(iso(t), [quote("eligible", -1)], [quote("too-old", -3.000001)])
        self.assertEqual(option["record_id"], "eligible")
        self.assertIsNone(spy)
        self.assertIsNone(skew)
        self.assertIsNone(self.windows["out_of_policy"]["option_quote_id"])
        self.assertEqual(self.windows["below_15"]["quote_skew_seconds"], 2)
        self.assertTrue(self.windows["both"]["option_quote_id"].endswith("tie-b"))

    def test_quote_quality_and_equal_time_rows(self):
        def selected(case):
            return self.records[self.windows[case]["option_quote_id"]]
        self.assertEqual(selected("neither")["values"]["bid"], 0.0)
        self.assertGreater(selected("spy_only")["values"]["bid"], selected("spy_only")["values"]["ask"])
        self.assertIsNone(selected("option_only")["values"]["bid"])
        self.assertIsNone(selected("both")["event_time_utc"])
        a, b = (self.records[f"both:option:quote:tie-{suffix}"] for suffix in ("a", "b"))
        self.assertEqual(a["receipt_time_utc"], b["receipt_time_utc"])
        self.assertNotEqual(a["input_row_id"], b["input_row_id"])
        view = next(v for v in self.document["series_views"] if v["chart_role"] == "option" and v["series_id"] == "quotes")
        self.assertLess(view["record_ids"].index(a["record_id"]), view["record_ids"].index(b["record_id"]))

    def test_analytics_lineage_availability_and_units(self):
        late = self.calculations["both:iv:late"]
        self.assertEqual(late["input_ids"], [self.windows["both"]["option_late_id"], self.windows["both"]["spy_late_id"]])
        self.assertEqual(late["diagnostic"]["direction"], "toward")
        self.assertEqual(late["diagnostic"]["unit"], "decimal")
        self.assertIn("synthetic", late["provenance"])
        self.assertIn("not a BSM solve", late["model"])
        percent = self.calculations["above_15:iv:late"]
        self.assertEqual((percent["convention"]["unit"], percent["result"]), ("percent", 26.0))
        self.assertIsNone(percent["diagnostic"]["direction"])
        self.assertIn("Incompatible", percent["diagnostic"]["reason"])
        missing = self.calculations["missing_early:delta:early"]
        self.assertEqual(missing["status"], "unavailable")
        self.assertIsNone(missing["result"])
        self.assertIn("unavailable", missing["reason"])
        ref = self.calculations["both:iv:quote_reference"]
        self.assertEqual(comparison_diagnostic(ref, ref, ref)["direction"], "tie")
        self.assertEqual(comparison_diagnostic(ref, late, self.calculations["both:iv:early"])["direction"], "away")


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.document = make_snapshot(window_ids=["both", "invalid_latest"])

    def test_exclusive_export_round_trip_and_deterministic_bytes(self):
        with tempfile.TemporaryDirectory(prefix="snapshot path with spaces ") as directory:
            a = export_snapshot(self.document, directory)
            b = export_snapshot(copy.deepcopy(self.document), directory)
            self.assertTrue(a.is_absolute())
            self.assertNotEqual(a, b)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(load_snapshot(a), self.document)
            before = a.read_bytes()
            with self.assertRaises(FileExistsError):
                export_snapshot(self.document, directory, filename=a.name)
            self.assertEqual(a.read_bytes(), before)
            with self.assertRaises(ValueError):
                export_snapshot(self.document, directory, filename="../escape.json")

    def test_strict_version_duplicate_ids_and_nonnumeric_json(self):
        for change in (lambda d: d.update(version=2), lambda d: d.update(format="other"),
                       lambda d: d["records"].append(copy.deepcopy(d["records"][0])),
                       lambda d: d["records"][0]["values"].update(bid=float("nan")),
                       lambda d: d["records"][0]["values"].update(bid=float("inf"))):
            doc = copy.deepcopy(self.document)
            change(doc)
            with self.subTest(doc=change), self.assertRaises(ValueError):
                validate_snapshot(doc)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            for raw in (b'{"format":"a","format":"b"}', b'{"x":NaN}', b'{"x":Infinity}', b'\xff', b'{'):
                path.write_bytes(raw)
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    load_snapshot(path)

    def test_limits_are_enforced_on_both_paths(self):
        too_many = copy.deepcopy(self.document)
        too_many["records"] = [None] * (MAX_RECORDS + 1)
        with self.assertRaisesRegex(ValueError, "10000"):
            validate_snapshot(too_many)
        too_many = copy.deepcopy(self.document)
        too_many["windows"] = [None] * (MAX_WINDOWS + 1)
        with self.assertRaisesRegex(ValueError, "256"):
            validate_snapshot(too_many)
        oversized = copy.deepcopy(self.document)
        oversized["time_policy"] = "x" * (MAX_BYTES + 1)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "exceeds"):
                export_snapshot(oversized, directory, filename="large.json")
            self.assertFalse((Path(directory) / "large.json").exists())
            path = Path(directory) / "oversized.json"
            path.write_bytes(b" " * (MAX_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "exceeds"):
                load_snapshot(path)

    def test_exact_byte_limit_is_accepted(self):
        document = make_snapshot(window_ids=["both"])
        encoded = (json.dumps(document, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        document["time_policy"] += "x" * (MAX_BYTES - len(encoded))
        with tempfile.TemporaryDirectory() as directory:
            path = export_snapshot(document, directory)
            self.assertEqual(path.stat().st_size, MAX_BYTES)
            self.assertEqual(load_snapshot(path), document)

    def test_exact_record_limit_is_accepted(self):
        document = make_snapshot(window_ids=["both"])
        sample = document["records"][0]
        # Distinct unselected receipts remain older than the pairing window.
        for index in range(MAX_RECORDS - len(document["records"])):
            document["records"].append(dict(
                sample, record_id=f"extra:option:quote:{index}",
                input_row_id=f"extra-row:{index}", receipt_sequence=index,
                receipt_time_utc="2025-01-02T14:59:50.000000Z"))
        self.assertEqual(len(document["records"]), MAX_RECORDS)
        with tempfile.TemporaryDirectory() as directory:
            path = export_snapshot(document, directory)
            self.assertEqual(len(load_snapshot(path)["records"]), MAX_RECORDS)

    def test_exact_window_limit_is_accepted(self):
        document = make_snapshot(window_ids=["both"])
        # Multiple identified comparisons may refer to the same exact inputs.
        template = document["windows"][0]
        document["windows"] = [dict(template, window_id=f"comparison-{index}")
                               for index in range(MAX_WINDOWS)]
        ids = [window["window_id"] for window in document["windows"]]
        document["scope"]["selected_window_ids"] = ids
        document["fixture_config"]["window_ids"] = ids
        with tempfile.TemporaryDirectory() as directory:
            path = export_snapshot(document, directory)
            self.assertEqual(len(load_snapshot(path)["windows"]), MAX_WINDOWS)

    def test_references_and_explicit_unresolved(self):
        validate_snapshot(self.document)
        doc = copy.deepcopy(self.document)
        doc["analytics"][0]["input_ids"].append("not-declared")
        with self.assertRaisesRegex(ValueError, "dangling"):
            validate_snapshot(doc)
        doc["windows"][0]["unresolved_inputs"].append({"id": "not-declared", "reason": "deliberate test"})
        validate_snapshot(doc)
        doc["windows"][0]["unresolved_inputs"][-1]["reason"] = ""
        with self.assertRaises(ValueError):
            validate_snapshot(doc)
        doc = copy.deepcopy(self.document)
        doc["windows"][0]["option_early_id"] = doc["windows"][0]["spy_early_id"]
        with self.assertRaisesRegex(ValueError, "wrong type or series"):
            validate_snapshot(doc)

    def test_plot_maps_must_match_exact_order_and_values(self):
        for mutation in (lambda v: v["plot_values"].pop(),
                         lambda v: v["plot_values"][0].update(close=12345),
                         lambda v: v["record_ids"].reverse(),
                         lambda v: v["record_ids"].__setitem__(0, "unknown")):
            doc = copy.deepcopy(self.document)
            view = next(v for v in doc["series_views"] if v["chart_role"] == "option" and v["series_id"] == "candles")
            mutation(view)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate_snapshot(doc)

    def test_supplemental_registration_constraints(self):
        document = copy.deepcopy(self.document)
        base = next(v for v in document["series_views"] if v["chart_role"] == "spy" and v["series_id"] == "late_candles")
        extra = next(v for v in document["series_views"] if v["chart_role"] == "spy" and v["series_id"] == "late_candles:1")
        for key in ("record_ids", "plot_times_utc", "plot_values"):
            base[key].extend(extra[key])
        with self.assertRaisesRegex(ValueError, "at most one"):
            validate_snapshot(document)
        for bad_id in ("late_candles:0", "late_candles:01", "late_candles:bad"):
            document = copy.deepcopy(self.document)
            extra = next(v for v in document["series_views"] if v["chart_role"] == "spy" and v["series_id"] == "late_candles:1")
            extra["series_id"] = bad_id
            with self.subTest(series_id=bad_id), self.assertRaisesRegex(ValueError, "unknown price series"):
                validate_snapshot(document)

    def test_unrenderable_plotted_rows_are_rejected_without_repair(self):
        for field, value in (("open", None), ("high", -100), ("volume", 0), ("count", 0)):
            document = copy.deepcopy(self.document)
            view = next(v for v in document["series_views"]
                        if v["chart_role"] == "option" and v["series_id"] == "candles")
            record = next(r for r in document["records"] if r["record_id"] == view["record_ids"][0])
            record["values"][field] = value
            view["plot_values"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "not drawable"):
                validate_snapshot(document)
        document = copy.deepcopy(self.document)
        view = next(v for v in document["series_views"]
                    if v["chart_role"] == "option" and v["series_id"] == "candles")
        record = next(r for r in document["records"] if r["record_id"] == view["record_ids"][0])
        record["quality"] = {"valid": False, "reason": "invalid synthetic row"}
        with self.assertRaisesRegex(ValueError, "not drawable"):
            validate_snapshot(document)
        document = copy.deepcopy(self.document)
        view = next(v for v in document["series_views"]
                    if v["chart_role"] == "option" and v["series_id"] == "quotes")
        record = next(r for r in document["records"] if r["record_id"] == view["record_ids"][0])
        record["values"].update(bid=None, ask=None)
        view["plot_values"][0].update(bid=None, ask=None)
        with self.assertRaisesRegex(ValueError, "not drawable"):
            validate_snapshot(document)
        record["values"]["bid"] = view["plot_values"][0]["bid"] = 0
        validate_snapshot(document)

    def test_malformed_fields_and_analytics_maps_rejected(self):
        for mutate in (lambda d: d["records"][0].pop("event_time_utc"),
                       lambda d: d["windows"][0]["eligibility"]["option_late"].update(eligible="yes"),
                       lambda d: d["scope"].update(selected_window_ids=[]),
                       lambda d: d["records"][0].update(receipt_time_utc="yesterday"),
                       lambda d: d["records"][0].update(receipt_time_utc="2025-01-01Z"),
                       lambda d: d["windows"][0].update(quote_skew_seconds=1),
                       lambda d: d["windows"][0].update(option_quote_id="both:option:quote:at-boundary"),
                       lambda d: d["analytics"][0].update(result=10**1000),
                       lambda d: d["analytics"][0].update(result=None),
                       lambda d: d["series_views"][-1]["plot_values"].append(99)):
            doc = copy.deepcopy(self.document)
            mutate(doc)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                validate_snapshot(doc)


if __name__ == "__main__":
    unittest.main()
