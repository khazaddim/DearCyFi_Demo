"""Versioned, bounded application snapshots (not DearCyFi chart documents)."""

from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

FORMAT = "dearcyfi-notebook-chart-snapshot"
VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
MAX_RECORDS = 10_000
MAX_WINDOWS = 256


def _fail(path, message):
    raise ValueError(f"{path}: {message}")


def _object(value, path):
    if not isinstance(value, dict):
        _fail(path, "expected object")
    return value


def _array(value, path, limit=MAX_RECORDS):
    if not isinstance(value, list):
        _fail(path, "expected array")
    if len(value) > limit:
        _fail(path, f"exceeds limit of {limit}")
    return value


def _text(value, path, *, nullable=False):
    if value is None and nullable:
        return
    if not isinstance(value, str) or not value.strip():
        _fail(path, "expected nonempty string" + (" or null" if nullable else ""))


def _number(value, path, *, nullable=False):
    if value is None and nullable:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "expected finite number" + (" or null" if nullable else ""))
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        _fail(path, "expected finite number" + (" or null" if nullable else ""))


def _timestamp(value, path, *, nullable=False):
    if value is None and nullable:
        return
    _text(value, path)
    if "T" not in value or not value.endswith("Z"):
        _fail(path, "expected ISO 8601 UTC timestamp ending in Z")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        _fail(path, "invalid ISO 8601 UTC timestamp")
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        _fail(path, "timestamp must be UTC")
    return parsed


def _json_value(value, path="$", depth=0):
    if depth > 64:
        _fail(path, "nesting exceeds 64 levels")
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, (int, float)):
        _number(value, path)
    elif isinstance(value, list):
        if len(value) > MAX_RECORDS:
            _fail(path, "array exceeds 10000 entries")
        for i, item in enumerate(value):
            _json_value(item, f"{path}[{i}]", depth + 1)
    elif isinstance(value, dict):
        if len(value) > MAX_RECORDS:
            _fail(path, "object exceeds 10000 members")
        for key, item in value.items():
            if not isinstance(key, str):
                _fail(path, "object keys must be strings")
            _json_value(item, f"{path}.{key}", depth + 1)
    else:
        _fail(path, "only JSON data values are permitted")


def _field(obj, key, path):
    if key not in obj:
        _fail(path, f"missing required field {key!r}")
    return obj[key]


def validate_snapshot(document):
    """Validate the entire document, returning it unchanged or raising ValueError.

    Callers own the returned mutable dictionary; an exported file is never edited.
    Reference resolution never falls back to timestamps or values.
    """
    _json_value(document)
    root = _object(document, "$")
    if root.get("format") != FORMAT:
        _fail("$.format", "unsupported snapshot format")
    if type(root.get("version")) is not int or root["version"] != VERSION:
        _fail("$.version", "unsupported snapshot version")
    _text(root.get("dataset_id"), "$.dataset_id")
    generation = root.get("dataset_generation")
    if type(generation) is not int or generation < 0:
        _fail("$.dataset_generation", "expected nonnegative integer")
    _object(_field(root, "fixture_config", "$"), "$.fixture_config")
    _text(root.get("time_policy"), "$.time_policy")
    scope = _object(root.get("scope"), "$.scope")
    contract = _object(scope.get("option_contract"), "$.scope.option_contract")
    for key in ("symbol", "expiration", "right", "currency"):
        _text(contract.get(key), f"$.scope.option_contract.{key}")
    for key in ("strike", "multiplier"):
        _number(contract.get(key), f"$.scope.option_contract.{key}")
        if contract[key] <= 0:
            _fail(f"$.scope.option_contract.{key}", "must be positive")
    _text(scope.get("underlying"), "$.scope.underlying")
    _text(scope.get("run_id"), "$.scope.run_id")
    raw_records = _array(root.get("records"), "$.records")
    raw_windows = _array(root.get("windows"), "$.windows", MAX_WINDOWS)
    if not raw_windows:
        _fail("$.windows", "at least one window is required")
    raw_analytics = _array(root.get("analytics"), "$.analytics")
    raw_views = _array(root.get("series_views"), "$.series_views")
    records, calculations = {}, {}
    for index, record in enumerate(raw_records):
        p = f"$.records[{index}]"
        _object(record, p)
        rid = record.get("record_id")
        _text(rid, p + ".record_id")
        if rid in records:
            _fail(p + ".record_id", "duplicate record ID")
        records[rid] = record
        kind = record.get("kind")
        if kind not in ("quote", "candle"):
            _fail(p + ".kind", "expected quote or candle")
        for key in ("series_id", "source_id", "input_row_id"):
            _text(record.get(key), p + "." + key)
        if record["series_id"] not in ("option_" + kind + "s", "spy_" + kind + "s"):
            _fail(p + ".series_id", "record must belong to option or SPY of this kind")
        if type(record.get("receipt_sequence")) is not int or record["receipt_sequence"] < 0:
            _fail(p + ".receipt_sequence", "expected nonnegative integer")
        _timestamp(_field(record, "event_time_utc", p), p + ".event_time_utc", nullable=True)
        _timestamp(record.get("receipt_time_utc"), p + ".receipt_time_utc")
        if kind == "candle":
            start = _timestamp(record.get("interval_start_utc"), p + ".interval_start_utc")
            end = _timestamp(record.get("interval_end_utc"), p + ".interval_end_utc")
            if (end - start).total_seconds() != 60:
                _fail(p, "candle interval must be exactly one minute")
        values = _object(record.get("values"), p + ".values")
        keys = ("open", "high", "low", "close", "volume", "count") if kind == "candle" else ("bid", "ask")
        for key in keys:
            _number(_field(values, key, p + ".values"), p + ".values." + key, nullable=True)
        quality = _object(record.get("quality"), p + ".quality")
        if type(quality.get("valid")) is not bool:
            _fail(p + ".quality.valid", "expected boolean")
        _text(_field(quality, "reason", p + ".quality"), p + ".quality.reason", nullable=True)
        if not quality["valid"] and not quality["reason"]:
            _fail(p + ".quality.reason", "invalid quality requires a reason")
    for index, calculation in enumerate(raw_analytics):
        p = f"$.analytics[{index}]"
        _object(calculation, p)
        cid = calculation.get("calculation_id")
        _text(cid, p + ".calculation_id")
        if cid in calculations or cid in records:
            _fail(p + ".calculation_id", "duplicate calculation/record ID")
        calculations[cid] = calculation
        if calculation.get("kind") not in ("iv", "delta"):
            _fail(p + ".kind", "expected iv or delta")
        _text(calculation.get("role"), p + ".role")
        _timestamp(calculation.get("plot_time_utc"), p + ".plot_time_utc")
        for key in ("provenance", "model", "status"):
            _text(calculation.get(key), p + "." + key)
        if calculation["status"] not in ("available", "unavailable"):
            _fail(p + ".status", "expected available or unavailable")
        _object(calculation.get("configuration"), p + ".configuration")
        convention = _object(calculation.get("convention"), p + ".convention")
        for key in ("unit", "sign", "normalization"):
            _text(convention.get(key), p + ".convention." + key)
        _number(_field(calculation, "result", p), p + ".result", nullable=True)
        _text(_field(calculation, "reason", p), p + ".reason", nullable=True)
        if calculation["status"] == "available" and calculation["result"] is None:
            _fail(p, "available calculation requires a result")
        if calculation["status"] == "unavailable" and (calculation["result"] is not None or calculation["reason"] is None):
            _fail(p, "unavailable calculation requires null result and a reason")
        _array(calculation.get("input_ids"), p + ".input_ids")
        diagnostic = _field(calculation, "diagnostic", p)
        if diagnostic is not None:
            _object(diagnostic, p + ".diagnostic")
            for key in ("early_difference", "late_difference", "change_in_absolute_difference"):
                _number(_field(diagnostic, key, p + ".diagnostic"), p + ".diagnostic." + key, nullable=True)
            for key in ("direction", "unit", "reason"):
                _text(_field(diagnostic, key, p + ".diagnostic"), p + ".diagnostic." + key, nullable=True)
            if diagnostic["direction"] not in (None, "toward", "away", "tie"):
                _fail(p + ".diagnostic.direction", "expected toward, away, tie or null")
            if diagnostic["direction"] is None and diagnostic["reason"] is None:
                _fail(p + ".diagnostic.reason", "unavailable diagnostic requires a reason")
    series_records = {}
    for rid, record in records.items():
        series_records.setdefault(record["series_id"], set()).add(rid)
    window_ids, unresolved = [], {}
    for index, window in enumerate(raw_windows):
        p = f"$.windows[{index}]"
        _object(window, p)
        wid = window.get("window_id")
        _text(wid, p + ".window_id")
        if wid in window_ids:
            _fail(p + ".window_id", "duplicate window ID")
        window_ids.append(wid)
        _timestamp(window.get("boundary_utc"), p + ".boundary_utc")
        _text(window.get("matching_policy"), p + ".matching_policy")
        for unresolved_index, entry in enumerate(_array(window.get("unresolved_inputs"), p + ".unresolved_inputs")):
            q = f"{p}.unresolved_inputs[{unresolved_index}]"
            _object(entry, q)
            _text(entry.get("id"), q + ".id")
            _text(entry.get("reason"), q + ".reason")
            if entry["id"] in records or entry["id"] in calculations:
                _fail(q + ".id", "unresolved ID is already known")
            if entry["id"] in unresolved and unresolved[entry["id"]] != entry["reason"]:
                _fail(q, "conflicting unresolved reasons")
            unresolved[entry["id"]] = entry["reason"]
    selected = _array(scope.get("selected_window_ids"), "$.scope.selected_window_ids", MAX_WINDOWS)
    if selected != window_ids:
        _fail("$.scope.selected_window_ids", "must match ordered windows exactly")
    if root["fixture_config"].get("window_ids") != window_ids:
        _fail("$.fixture_config.window_ids", "must match ordered windows exactly")

    def reference(value, path, *, nullable=False, allowed=None):
        _text(value, path, nullable=nullable)
        if value is None:
            return
        if value not in records and value not in calculations and value not in unresolved:
            _fail(path, f"dangling reference {value!r} (declare deliberately unresolved IDs)")
        if allowed is not None and value not in unresolved and value not in allowed:
            _fail(path, "reference has the wrong type or series")

    for index, window in enumerate(raw_windows):
        p = f"$.windows[{index}]"
        boundary = _timestamp(window["boundary_utc"], p + ".boundary_utc")
        for instrument in ("option", "spy"):
            for role in ("quote", "early", "late"):
                key = f"{instrument}_{role}_id"
                rid = _field(window, key, p)
                kind = "quote" if role == "quote" else "candle"
                allowed = series_records.get(f"{instrument}_{kind}s", set())
                reference(rid, p + "." + key, nullable=True, allowed=allowed)
                if rid in records and kind == "candle":
                    if _timestamp(records[rid]["interval_end_utc"], p) != boundary:
                        _fail(p + "." + key, "candle interval does not end at window boundary")
                    if role == "early" and _timestamp(records[rid]["receipt_time_utc"], p) > boundary:
                        _fail(p + "." + key, "early revision was received after the boundary")
        _number(_field(window, "quote_skew_seconds", p), p + ".quote_skew_seconds", nullable=True)
        skew = window["quote_skew_seconds"]
        if skew is not None and not 0 <= skew <= 2:
            _fail(p + ".quote_skew_seconds", "must be between zero and two seconds")
        option_id, spy_id = window["option_quote_id"], window["spy_quote_id"]
        if option_id in records:
            option_time = _timestamp(records[option_id]["receipt_time_utc"], p)
            if not 0 < (boundary - option_time).total_seconds() <= 2:
                _fail(p + ".option_quote_id", "option receipt violates strict-before/two-second policy")
        if option_id is None or spy_id is None:
            if skew is not None:
                _fail(p + ".quote_skew_seconds", "a missing quote pair cannot have a skew")
        elif option_id in records and spy_id in records:
            spy_time = _timestamp(records[spy_id]["receipt_time_utc"], p)
            actual_skew = (option_time - spy_time).total_seconds()
            if not 0 <= actual_skew <= 2 or skew != actual_skew:
                _fail(p + ".quote_skew_seconds", "skew does not match the selected receipt times")
        eligibility = _object(window.get("eligibility"), p + ".eligibility")
        for role in ("option_early", "option_late", "spy_early", "spy_late"):
            item = _object(eligibility.get(role), p + ".eligibility." + role)
            if type(item.get("eligible")) is not bool:
                _fail(p + ".eligibility." + role, "eligible must be boolean")
            _text(_field(item, "reason", p), p + ".eligibility." + role + ".reason", nullable=True)
            if not item["eligible"] and item["reason"] is None:
                _fail(p + ".eligibility." + role, "ineligibility requires a reason")
        changes = _object(window.get("close_changes"), p + ".close_changes")
        if changes.get("class") not in ("neither", "spy_only", "option_only", "both", "unavailable"):
            _fail(p + ".close_changes.class", "invalid comparison class")
        for instrument in ("option", "spy"):
            item = _object(changes.get(instrument), p + ".close_changes." + instrument)
            _number(_field(item, "value", p), p + ".close_changes." + instrument + ".value", nullable=True)
            _text(_field(item, "reason", p), p + ".close_changes." + instrument + ".reason", nullable=True)
            if item["value"] is None and item["reason"] is None:
                _fail(p + ".close_changes." + instrument, "unavailable change requires a reason")
        for i, cid in enumerate(_array(window.get("analytics_ids"), p + ".analytics_ids")):
            reference(cid, f"{p}.analytics_ids[{i}]", allowed=calculations)
    for index, calc in enumerate(raw_analytics):
        for j, rid in enumerate(calc["input_ids"]):
            reference(rid, f"$.analytics[{index}].input_ids[{j}]")
    seen_views = set()
    for index, view in enumerate(raw_views):
        p = f"$.series_views[{index}]"
        _object(view, p)
        chart = view.get("chart_role")
        if chart not in ("option", "spy", "analytics"):
            _fail(p + ".chart_role", "invalid chart role")
        _text(view.get("series_id"), p + ".series_id")
        _text(view.get("role"), p + ".role")
        key = (chart, view["series_id"])
        if key in seen_views:
            _fail(p, "duplicate chart/series registration")
        seen_views.add(key)
        ids = _array(view.get("record_ids"), p + ".record_ids")
        times = _array(view.get("plot_times_utc"), p + ".plot_times_utc")
        values = _array(view.get("plot_values"), p + ".plot_values")
        if not len(ids) == len(times) == len(values):
            _fail(p, "plot arrays and record ID map lengths differ")
        if any(not isinstance(rid, str) for rid in ids) or len(set(ids)) != len(ids):
            _fail(p + ".record_ids", "plotted record IDs must be unique strings")
        if chart != "analytics":
            series = view["series_id"]
            is_late = series == "late_candles" or re.fullmatch(r"late_candles:[1-9][0-9]*", series) is not None
            if series not in ("candles", "quotes") and not is_late:
                _fail(p + ".series_id", "unknown price series")
            if is_late and len(ids) > 1:
                _fail(p + ".record_ids", "supplemental candle registration must contain at most one row")
            if is_late and series != "late_candles" and view.get("omitted"):
                _fail(p + ".omitted", "late candle omissions belong to the base registration")
        previous = None
        signature = None
        for i, (rid, time, value) in enumerate(zip(ids, times, values)):
            q = f"{p}.record_ids[{i}]"
            reference(rid, q, allowed=calculations if chart == "analytics" else records)
            if rid in unresolved:
                _fail(q, "unresolved IDs cannot be plotted")
            actual_time = _timestamp(time, f"{p}.plot_times_utc[{i}]")
            if previous is not None and actual_time < previous:
                _fail(p + ".plot_times_utc", "plot coordinates must be in stable time order")
            previous = actual_time
            if chart == "analytics":
                item = calculations[rid]
                current_signature = (item["kind"], item["role"], item["convention"], item["provenance"])
                if item["role"] != view["role"]:
                    _fail(p, "analytics trace role does not match calculation")
                if signature is not None and current_signature != signature:
                    _fail(p, "analytics trace mixes conventions, kind, role or provenance")
                signature = current_signature
                if item["status"] != "available" or item["plot_time_utc"] != time or item["result"] != value:
                    _fail(p, "analytics map does not match plotted time/value")
            else:
                item = records[rid]
                kind = "quote" if view["series_id"] == "quotes" else "candle"
                if item["series_id"] != f"{chart}_{kind}s":
                    _fail(q, "record belongs to a different chart or series")
                expected_time = item["receipt_time_utc"] if kind == "quote" else item["interval_start_utc"]
                if expected_time != time or item["values"] != value:
                    _fail(p, "record map does not match plotted time/value")
                if kind == "quote":
                    if value["bid"] is None and value["ask"] is None:
                        _fail(q, "quote is not drawable without either side")
                else:
                    o, h, low, c = (value[k] for k in ("open", "high", "low", "close"))
                    if (not item["quality"]["valid"] or any(v is None for v in (o, h, low, c))
                            or not (low <= o <= h and low <= c <= h)
                            or value["volume"] is None or value["volume"] <= 0
                            or value["count"] is None or value["count"] <= 0):
                        _fail(q, "candle is not drawable with invalid OHLC, volume, count or quality")
        plotted_ids = set(ids)
        for i, entry in enumerate(_array(view.get("omitted"), p + ".omitted")):
            q = f"{p}.omitted[{i}]"
            _object(entry, q)
            reference(entry.get("record_id"), q + ".record_id", allowed=calculations if chart == "analytics" else records)
            _text(entry.get("reason"), q + ".reason")
            if entry["record_id"] in plotted_ids:
                _fail(q, "an omitted ID cannot also be plotted in the same series")
    for chart, series in seen_views:
        if chart in ("option", "spy") and series.startswith("late_candles:") and (chart, "late_candles") not in seen_views:
            _fail("$.series_views", "numbered supplemental candle registrations require a base registration")
    return document


def _reject_constant(value):
    raise ValueError(f"non-standard JSON constant {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def load_snapshot(path):
    """Read at most 8 MiB before decoding/parsing, then validate completely."""
    with open(path, "rb") as stream:
        payload = stream.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError(f"snapshot exceeds {MAX_BYTES} bytes")
    try:
        text = payload.decode("utf-8")
        document = json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"invalid UTF-8 JSON snapshot: {exc}") from exc
    return validate_snapshot(document)


def export_snapshot(document, output_dir, *, filename=None):
    """Exclusively create and close a complete deterministic JSON export.

    Default filenames are unique and do not participate in snapshot identity.
    Explicit filenames are useful for replay workflows and never overwrite.
    """
    validate_snapshot(document)
    try:
        payload = (json.dumps(document, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise ValueError(f"snapshot is not valid UTF-8 JSON: {exc}") from exc
    if len(payload) > MAX_BYTES:
        raise ValueError(f"snapshot exceeds {MAX_BYTES} bytes")
    directory = Path(output_dir).expanduser().resolve()
    if filename is None:
        filename = f"snapshot-{uuid4().hex}.json"
    if not isinstance(filename, str) or not filename or Path(filename).name != filename or filename in (".", ".."):
        raise ValueError("filename must be a single filename, not a path")
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / filename
    # O_EXCL prevents replacing any existing path, including a symlink.
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
    except BaseException:
        try:
            destination.unlink()
        except OSError:
            pass
        raise
    return destination
