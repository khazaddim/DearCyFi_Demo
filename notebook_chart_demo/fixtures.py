"""Deterministic, synthetic receipt-time comparison data for the notebook demo.

These policies are illustrative study rules, not provider finality or a pricing
model. No market data or external services are used.
"""

from datetime import datetime, timedelta, timezone
import math

WINDOW_IDS = (
    "both", "neither", "spy_only", "option_only", "volume_only", "repeated",
    "missing_early", "shared_revision", "invalid_latest", "below_15", "at_15",
    "above_15", "out_of_policy", "invalid_volume", "invalid_count", "invalid_ohlc",
)
_BASE = datetime(2025, 1, 2, 15, 0, tzinfo=timezone.utc)
_PAIRING = (
    "Local receipt time: latest option strictly before boundary and at most 2 s old; "
    "latest SPY at or before option receipt and at most 2 s older. Equal receipt "
    "times use the highest stable receipt_sequence within this run. "
    "This does not establish provider simultaneity."
)


def _iso(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def select_quote_pair(boundary_utc, option_quotes, spy_quotes):
    """Select exact local-receipt records; equal-time ties use receipt_sequence."""
    boundary = _time(boundary_utc)
    options = [r for r in option_quotes if 0 < (boundary - _time(r["receipt_time_utc"])).total_seconds() <= 2]
    if not options:
        return None, None, None
    option = max(options, key=lambda r: (_time(r["receipt_time_utc"]), r["receipt_sequence"]))
    option_time = _time(option["receipt_time_utc"])
    spies = [r for r in spy_quotes if 0 <= (option_time - _time(r["receipt_time_utc"])).total_seconds() <= 2]
    if not spies:
        return option, None, None
    spy = max(spies, key=lambda r: (_time(r["receipt_time_utc"]), r["receipt_sequence"]))
    return option, spy, (option_time - _time(spy["receipt_time_utc"])).total_seconds()


def candle_eligibility(record, boundary_utc, *, late):
    """Return eligibility and a reason, without substituting an older revision."""
    if record is None:
        return {"eligible": False, "reason": "No revision is available for this role."}
    boundary = _time(boundary_utc)
    if (_time(record["interval_start_utc"]) != boundary - timedelta(seconds=60)
            or _time(record["interval_end_utc"]) != boundary):
        return {"eligible": False, "reason": "Candle interval is not [boundary - 60s, boundary)."}
    if late and (_time(record["receipt_time_utc"]) - boundary).total_seconds() < 15:
        return {"eligible": False, "reason": "Latest revision received before the 15-second study grace threshold."}
    values = record["values"]
    o, h, l, c = (values.get(k) for k in ("open", "high", "low", "close"))
    if not all(_finite_number(v) for v in (o, h, l, c)) or not (l <= o <= h and l <= c <= h):
        return {"eligible": False, "reason": "Invalid or unavailable OHLC values."}
    if not _finite_number(values.get("volume")) or values["volume"] <= 0:
        return {"eligible": False, "reason": "Volume must be positive."}
    if not _finite_number(values.get("count")) or values["count"] <= 0:
        return {"eligible": False, "reason": "Count must be positive."}
    if not record["quality"]["valid"]:
        return {"eligible": False, "reason": "Unclean quality: " + (record["quality"]["reason"] or "unspecified")}
    return {"eligible": True, "reason": None}


def select_candle_revisions(boundary_utc, revisions):
    """Select latest by boundary and latest observed, retaining ineligible latest."""
    boundary = _time(boundary_utc)
    ordered = sorted(revisions, key=lambda r: (_time(r["receipt_time_utc"]), r["receipt_sequence"]))
    early = [r for r in ordered if _time(r["receipt_time_utc"]) <= boundary]
    return (early[-1] if early else None, ordered[-1] if ordered else None)


def comparison_diagnostic(reference, early, late):
    """Compare supplied values only when all conventions match exactly."""
    result = {"early_difference": None, "late_difference": None,
              "change_in_absolute_difference": None, "direction": None,
              "unit": None, "reason": None}
    if not all(item and item.get("status") == "available" and _finite_number(item.get("result"))
               for item in (reference, early, late)):
        result["reason"] = "Required precomputed result is unavailable."
        return result
    if not (reference["convention"] == early["convention"] == late["convention"]):
        result["reason"] = "Incompatible analytics conventions or units; no conversion was supplied."
        return result
    e = early["result"] - reference["result"]
    l = late["result"] - reference["result"]
    change = abs(l) - abs(e)
    result.update(early_difference=e, late_difference=l,
                  change_in_absolute_difference=change,
                  direction="toward" if change < 0 else "away" if change > 0 else "tie",
                  unit=reference["convention"]["unit"])
    return result


def _record(window_id, instrument, kind, suffix, when, sequence, values, *, event=True,
            boundary=None, quality=True, reason=None):
    record_id = f"{window_id}:{instrument}:{kind}:{suffix}"
    row = {"record_id": record_id, "kind": kind, "series_id": f"{instrument}_{kind}s",
           "source_id": f"synthetic_{instrument}", "input_row_id": f"row:{record_id}",
           "receipt_sequence": sequence,
           "event_time_utc": _iso(boundary if kind == "candle" else when) if event else None,
           "receipt_time_utc": _iso(when), "values": values,
           "quality": {"valid": quality, "reason": reason}}
    if kind == "candle":
        row["interval_start_utc"] = _iso(boundary - timedelta(seconds=60))
        row["interval_end_utc"] = _iso(boundary)
        row["observation_status"] = "not_completed_with_grace" if when <= boundary else "retrospective_revision"
    return row


def _candle_values(close, instrument, *, volume=100, count=10):
    spread = 0.1 if instrument == "option" else 0.2
    return {"open": close, "high": close + spread, "low": close - spread,
            "close": close, "volume": volume, "count": count}


def make_snapshot(dataset_id="synthetic-option-study", dataset_generation=1, window_ids=None):
    """Build a reproducible snapshot; select windows by ID in the requested order."""
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise ValueError("dataset_id must be a nonempty string")
    if isinstance(dataset_generation, bool) or not isinstance(dataset_generation, int) or dataset_generation < 0:
        raise ValueError("dataset_generation must be a nonnegative integer")
    if window_ids is not None and not isinstance(window_ids, (list, tuple)):
        raise ValueError("window_ids must be a nonempty list of distinct known window IDs")
    selected = list(WINDOW_IDS if window_ids is None else window_ids)
    if not selected or any(not isinstance(w, str) or w not in WINDOW_IDS for w in selected) or len(set(selected)) != len(selected):
        raise ValueError("window_ids must be a nonempty list of distinct known window IDs")
    records, windows, analytics = [], [], []
    # Views are built from exact role IDs, not inferred from timestamps.
    view_ids = {(chart, series): [] for chart in ("option", "spy")
                for series in ("candles", "late_candles", "quotes")}
    omitted = {key: [] for key in view_ids}
    for window_id in selected:
        index = WINDOW_IDS.index(window_id)
        boundary = _BASE + timedelta(seconds=120 * index)
        boundary_s = _iso(boundary)
        local_records = []
        quotes = {}
        for instrument in ("option", "spy"):
            # Equal-time rows have separate IDs, with a deterministic later sequence.
            offset = -2 if window_id == "at_15" else -1
            if instrument == "spy" and window_id == "below_15":
                offset -= 2  # exactly two seconds before the option receipt
            if window_id == "out_of_policy":
                offset = -2.000001 if instrument == "option" else -4.1
            when = boundary + timedelta(seconds=offset)
            values = {"bid": 2.68 if instrument == "option" else 759.60,
                      "ask": 2.72 if instrument == "option" else 759.68}
            if instrument == "option" and window_id == "neither":
                values = {"bid": 0.0, "ask": 0.2}
            elif instrument == "option" and window_id == "spy_only":
                values = {"bid": 2.8, "ask": 2.7}
            elif instrument == "option" and window_id == "option_only":
                values = {"bid": None, "ask": 2.8}
            quality = not (window_id == "spy_only" and instrument == "option")
            reason = None if quality else "Crossed synthetic quote."
            first = _record(window_id, instrument, "quote", "tie-a", when, 1, dict(values),
                            event=False, quality=quality, reason=reason)
            chosen = _record(window_id, instrument, "quote", "tie-b", when, 2, dict(values),
                             event=False, quality=quality, reason=reason)
            rows = [first, chosen]
            if instrument == "option":
                rows.append(_record(window_id, instrument, "quote", "at-boundary", boundary, 3,
                                    dict(values), event=False))
            local_records.extend(rows)
            quotes[instrument] = rows
            view_ids[(instrument, "quotes")].extend(r["record_id"] for r in rows)
        oq, sq, skew = select_quote_pair(boundary_s, quotes["option"], quotes["spy"])
        roles = {}
        elig = {
            "option_quote": {"eligible": oq is not None, "reason": None if oq else "No option receipt meets the strict-before, two-second policy."},
            "spy_quote": {"eligible": sq is not None, "reason": None if sq else "No SPY receipt meets the at-or-before, two-second policy."},
        }
        for instrument in ("option", "spy"):
            early_close = 2.71 if instrument == "option" else 759.6301
            changed = window_id in (("both", "option_only") if instrument == "option" else ("both", "spy_only"))
            late_close = (2.69 if instrument == "option" else 759.66) if changed else early_close
            early = _record(window_id, instrument, "candle", "early", boundary, 1,
                            _candle_values(early_close, instrument), boundary=boundary,
                            reason="Forming-minute early observation; not completed with grace.")
            revisions = [] if (window_id == "missing_early" and instrument == "option") else [early]
            if window_id != "shared_revision" or instrument != "option":
                delay = {"below_15": 14.999999, "at_15": 15, "above_15": 15.000001}.get(window_id, 15.737)
                late_values = _candle_values(late_close, instrument,
                                             volume=125 if window_id == "volume_only" else 100,
                                             count=12 if window_id == "volume_only" else 10)
                if instrument == "option" and window_id == "invalid_volume":
                    late_values["volume"] = 0
                if instrument == "option" and window_id == "invalid_count":
                    late_values["count"] = 0
                if instrument == "option" and window_id == "invalid_ohlc":
                    late_values["high"] = late_values["low"] - 1
                clean = not (instrument == "option" and window_id == "invalid_latest")
                late = _record(window_id, instrument, "candle", "late", boundary + timedelta(seconds=delay), 2,
                               late_values, boundary=boundary, quality=clean,
                               reason=None if clean else "Synthetic quality rejection.")
                revisions.append(late)
                if not clean:
                    # A valid older late revision must not rescue the latest invalid one.
                    revisions.insert(-1, _record(window_id, instrument, "candle", "older-valid",
                                                boundary + timedelta(seconds=15), 2,
                                                _candle_values(early_close, instrument), boundary=boundary))
                    late["receipt_sequence"] = 3
            local_records.extend(revisions)
            selected_early, selected_late = select_candle_revisions(boundary_s, revisions)
            for name, row, is_late in (("early", selected_early, False), ("late", selected_late, True)):
                role = f"{instrument}_{name}"
                roles[role + "_id"] = row["record_id"] if row else None
                elig[role] = candle_eligibility(row, boundary_s, late=is_late)
                if row:
                    key = (instrument, "late_candles" if is_late else "candles")
                    # Timing ineligibility is still drawable; bad values/quality are not.
                    drawable = candle_eligibility(row, boundary_s, late=False)
                    if drawable["eligible"]:
                        view_ids[key].append(row["record_id"])
                    else:
                        omitted[key].append({"record_id": row["record_id"], "reason": drawable["reason"]})
        by_id = {r["record_id"]: r for r in local_records}
        changes = {}
        for instrument in ("option", "spy"):
            e, l = roles[f"{instrument}_early_id"], roles[f"{instrument}_late_id"]
            if e and l and elig[f"{instrument}_early"]["eligible"] and elig[f"{instrument}_late"]["eligible"]:
                changes[instrument] = {"value": by_id[l]["values"]["close"] - by_id[e]["values"]["close"], "reason": None}
            else:
                changes[instrument] = {"value": None, "reason": "Early and late candles must both be eligible."}
        if any(changes[k]["value"] is None for k in ("option", "spy")):
            changes["class"] = "unavailable"
        else:
            oc, sc = (changes[k]["value"] != 0 for k in ("option", "spy"))
            changes["class"] = "both" if oc and sc else "option_only" if oc else "spy_only" if sc else "neither"
        calculations = []
        for kind in ("iv", "delta"):
            convention = {"unit": "decimal" if kind == "iv" else "signed per share",
                          "sign": "nonnegative" if kind == "iv" else "signed",
                          "normalization": "per option" if kind == "iv" else "per share"}
            vals = (0.25, 0.27, 0.26, 0.255) if kind == "iv" else (0.51, 0.54, 0.52, 0.515)
            for role, value in zip(("quote_reference", "early", "late", "broker_style"), vals):
                if role in ("quote_reference", "broker_style"):
                    input_ids = [r["record_id"] for r in (oq, sq) if r is not None]
                    available = oq is not None and sq is not None
                else:
                    input_ids = [roles[instrument + "_" + role + "_id"] for instrument in ("option", "spy")]
                    available = all(input_ids) and all(elig[instrument + "_" + role]["eligible"] for instrument in ("option", "spy"))
                    input_ids = [item for item in input_ids if item is not None]
                calc_convention = dict(convention)
                if kind == "iv" and role == "late" and window_id == "above_15":
                    calc_convention["unit"] = "percent"
                    value = 26.0
                calculation = {"calculation_id": f"{window_id}:{kind}:{role}", "kind": kind, "role": role,
                               "plot_time_utc": boundary_s, "input_ids": input_ids,
                               "convention": calc_convention,
                               "provenance": "synthetic broker-style observation" if role == "broker_style" else "synthetic illustrative precomputed value",
                               "model": "illustrative fixed example; not a BSM solve", "configuration": {"fixture": "synthetic"},
                               "result": value if available else None, "status": "available" if available else "unavailable",
                               "reason": None if available else "Required exact input is unavailable or ineligible.", "diagnostic": None}
                calculations.append(calculation)
            ref, early_calc, late_calc, _ = calculations[-4:]
            late_calc["diagnostic"] = comparison_diagnostic(ref, early_calc, late_calc)
        unresolved = []
        if window_id == "invalid_latest":
            missing = "external:missing-synthetic-input"
            unresolved.append({"id": missing, "reason": "Deliberately unresolved illustrative input."})
            calculations[-1]["input_ids"].append(missing)
            calculations[-1].update(status="unavailable", result=None,
                                    reason="A deliberately unresolved exact input is unavailable.")
        analytics.extend(calculations)
        records.extend(local_records)
        windows.append({"window_id": window_id, "boundary_utc": boundary_s, "matching_policy": _PAIRING,
                        "option_quote_id": oq["record_id"] if oq else None,
                        "spy_quote_id": sq["record_id"] if sq else None, "quote_skew_seconds": skew,
                        **roles, "eligibility": elig, "close_changes": changes,
                        "analytics_ids": [c["calculation_id"] for c in calculations], "unresolved_inputs": unresolved})
    record_map = {r["record_id"]: r for r in records}
    views = []
    for (chart, series), ids in view_ids.items():
        ids.sort(key=lambda i: (record_map[i]["interval_start_utc"] if record_map[i]["kind"] == "candle" else record_map[i]["receipt_time_utc"], record_map[i]["receipt_sequence"]))
        # Single-record supplemental layers preserve real timestamps while avoiding
        # sparse-layer candle widths inferred from distant revision intervals.
        if series == "late_candles":
            groups = [[record_id] for record_id in ids] or [[]]
        else:
            groups = [ids]
        for index, group in enumerate(groups):
            registration = f"{series}:{index}" if series == "late_candles" and index else series
            views.append({"chart_role": chart, "series_id": registration,
                          "role": {"candles": "early candles", "late_candles": "late revisions", "quotes": "local receipt quotes"}[series],
                          "record_ids": group,
                          "plot_times_utc": [record_map[i].get("interval_start_utc", record_map[i]["receipt_time_utc"]) for i in group],
                          "plot_values": [record_map[i]["values"].copy() for i in group],
                          "omitted": omitted[(chart, series)] if index == 0 else []})
    for kind in ("iv", "delta"):
        for role in ("quote_reference", "early", "late", "broker_style"):
            group = [c for c in analytics if c["kind"] == kind and c["role"] == role]
            # Incompatible conventions are separate traces, never silently normalized.
            convention_groups = []
            for item in group:
                key = (tuple(item["convention"].items()), item["provenance"])
                if not any(k == key for k, _ in convention_groups):
                    convention_groups.append((key, []))
                next(rows for k, rows in convention_groups if k == key).append(item)
            for n, (_, rows) in enumerate(convention_groups):
                included = sorted((c for c in rows if c["status"] == "available"), key=lambda c: c["plot_time_utc"])
                views.append({"chart_role": "analytics", "series_id": f"{kind}_{role}" + (f"_{n}" if n else ""),
                              "role": role, "record_ids": [c["calculation_id"] for c in included],
                              "plot_times_utc": [c["plot_time_utc"] for c in included],
                              "plot_values": [c["result"] for c in included],
                              "omitted": [{"record_id": c["calculation_id"], "reason": c["reason"]}
                                          for c in rows if c["status"] != "available"]})
    document = {"format": "dearcyfi-notebook-chart-snapshot", "version": 1,
                "dataset_id": dataset_id, "dataset_generation": dataset_generation,
                "fixture_config": {"name": "synthetic receipt/revision study", "window_ids": selected},
                "time_policy": "All timestamps are UTC ISO 8601. Quotes plot at local receipt time; candles use [start,end).",
                "scope": {"option_contract": {"symbol": "SPY", "expiration": "2025-01-17", "right": "call", "strike": 760.0, "multiplier": 100, "currency": "USD"},
                          "underlying": "SPY", "run_id": "synthetic-run-001", "selected_window_ids": selected},
                "windows": windows, "records": records, "series_views": views, "analytics": analytics}
    from .snapshot import validate_snapshot
    return validate_snapshot(document)
