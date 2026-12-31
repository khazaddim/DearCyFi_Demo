"""Offline quote/Greek fixtures and deterministic event playback."""

from dataclasses import dataclass, replace
import math
from types import MappingProxyType

from dearcyfi import GreekCandle

from .base import DataRequest


TIMES = (0, 12, 25, 39, 52, 68)
REFERENCE_TIMES = (-3, 16, 25, 34, 63, 72)
BIDS = (2.10, 2.16, 2.32, 2.27, 2.18, 2.24)
ASKS = (2.22, 2.29, 2.49, 2.42, 2.30, 2.38)
BID_SIZES = (10, 30, 20, None, 0, 0)
ASK_SIZES = (10, 10, 40, 30, 30, 0)
METRICS = {
    "Delta": ("signed long-put delta / share", (-.180, -.190, -.224, -.216, -.199, -.207),
              (-.183, -.187, -.217, -.223, -.203, -.211), (-.24, -.16)),
    "IV": ("implied volatility (%)", (20.4, 20.7, 22, 21.5, 20.8, 21.1),
           (20.6, 20.5, 21.6, 21.9, 21, 21.3), (19.8, 22.5)),
    "Vega": ("premium $ / volatility percentage point / share", (.074, .076, .081, .080, .077, .078),
             (.075, .075, .080, .081, .078, .079), (.071, .084)),
    "Gamma": ("gamma / share / $", (.012, .014, .016, .015, .014, .013),
              (.013, .014, .015, .016, .014, .014), (.01, .02)),
    "Theta": ("premium $ / calendar day / share", (-.04, -.042, -.045, -.043, -.041, -.042),
              (-.041, -.041, -.044, -.044, -.042, -.043), (-.05, -.035)),
    "Rho": ("premium $ / rate percentage point / share", (-.02, -.021, -.024, -.023, -.021, -.022),
            (-.021, -.020, -.023, -.024, -.022, -.023), (-.03, -.015)),
}
SCENARIOS = ("V2 visual", "Baseline", "Asynchronous receipts/revisions", "Gaps/quote quality",
             "Dense/equal-time", "Units/scales", "Exact-input provenance", "Lifecycle/replacement",
             "Greek candle sensitivity")
PROFILES = {"baseline": (0, 0), "underlying +1": (0, 1), "option +1": (1, 0),
            "joint +1": (1, 1), "empty window": (100, 100)}


@dataclass(frozen=True)
class FixtureRecord:
    id: str
    kind: str
    event: float | None
    receipt: float
    values: tuple
    quality: str = "synthetic"
    inputs: tuple = ()
    revision: int = 0
    metadata: tuple = ()
    greek_candles: tuple = ()


@dataclass(frozen=True)
class FixtureBatch:
    identity: str
    generation: int
    records: tuple
    row_ids: dict
    profile: str
    scenario: str
    boundary: int


def _distribution(median, scale, skew):
    points, quantiles = [], []
    for i in range(65):
        p = .01 + .98 * i / 64
        logit = math.log(p / (1 - p))
        offset = logit if skew == 0 else math.expm1(skew * logit) / skew
        points.append((median + scale * offset, p * (1 - p) / (scale * math.exp(skew * logit))))
    for p in (.05, .25, .5, .75, .95):
        logit = math.log(p / (1 - p))
        offset = logit if skew == 0 else math.expm1(skew * logit) / skew
        quantiles.append(median + scale * offset)
    return tuple(points), tuple(quantiles)


def _greek_candles(index, times, scenario):
    result = []
    for name, (_, _, values, limits) in METRICS.items():
        estimate = values[index]
        scale = (limits[1] - limits[0]) * .12
        candle = dict(interval_start=times[index], interval_end=times[index] + 10,
                      open=estimate + scale * .35, high=estimate - scale * .75,
                      low=estimate + scale, close=estimate - scale * .2,
                      midpoint=estimate if index != 4 else estimate + scale * .15,
                      underlying_open=450 + index * .1, underlying_high=450.2 + index * .1,
                      underlying_low=449.9 + index * .1, underlying_close=450.1 + index * .1,
                      underlying_midpoint=450.05 + index * .1,
                      midpoint_basis="synthetic underlying candle midpoint", source="synthetic candle",
                      calculation="hypothetical Greek sensitivity; not a pricing model")
        if name != "Delta":
            candle["high"], candle["low"] = estimate + scale * .75, estimate - scale
        if scenario == "Greek candle sensitivity":
            if index == 1:
                candle["high"] = None
            if index == 3:
                candle["midpoint"] = None
                candle["underlying_midpoint"] = None
            if index == 5:
                candle["open"] = candle["close"] = None
        result.append((name, GreekCandle(**candle)))
    return tuple(result)


def build_fixture(request):
    filters = request.filters
    seed = int(filters.get("seed", 2026))
    scenario = str(filters.get("scenario", "V2 visual"))
    contract = str(filters.get("contract", "SPY 15 DTE put"))
    profile = str(filters.get("profile", "baseline"))
    generation = int(filters.get("generation", 1))
    boundary = int(filters.get("boundary", 6))
    if scenario not in SCENARIOS or profile not in PROFILES:
        raise ValueError("unknown fixture scenario or comparison profile")
    if not 0 <= boundary <= 6:
        raise ValueError("fixture boundary must be between 0 and 6")
    offset = 0 if seed == 2026 else ((seed % 17) - 8) * .0001
    times = list(TIMES)
    refs = list(REFERENCE_TIMES)
    bids, asks = list(BIDS), list(ASKS)
    bid_sizes, ask_sizes = list(BID_SIZES), list(ASK_SIZES)
    if scenario == "Dense/equal-time":
        times[1] = times[0]
    if scenario == "Gaps/quote quality":
        asks[2] = None
        bids[3], asks[3] = 2.5, 2.3
        bid_sizes[4], ask_sizes[4] = 0, 0
        bid_sizes[5], ask_sizes[5] = 0, 20
        bid_sizes[3] = 10
    if scenario == "Asynchronous receipts/revisions":
        refs[3] = 44
    records = []
    row_ids = {key: [] for key in ("spot", "option", "candle", "reference", "estimate", "difference")}
    for i in range(boundary):
        suffix = f"{contract}:{seed}:{i}"
        event = times[i] if scenario != "Asynchronous receipts/revisions" or i != 2 else None
        receipt = times[i] + (2 if scenario == "Asynchronous receipts/revisions" else 1)
        option_id, spot_id, candle_id = f"option:{suffix}", f"spot:{suffix}", f"candle:{suffix}"
        ref_id, est_id, diff_id = f"reference:{suffix}", f"estimate:{suffix}", f"difference:{suffix}"
        row_ids["option"].append(option_id)
        row_ids["spot"].append(spot_id)
        row_ids["candle"].append(candle_id)
        row_ids["reference"].append(ref_id)
        row_ids["estimate"].append(est_id)
        row_ids["difference"].append(diff_id)
        records.extend((
            FixtureRecord(option_id, "quote", event, receipt, (bids[i] + offset,
                          asks[i] + offset if asks[i] is not None else None,
                          bid_sizes[i], ask_sizes[i]), metadata=(("source", "synthetic option"),)),
            FixtureRecord(spot_id, "quote", event, receipt, (450 + i * .1, 450.1 + i * .1, 10, 10),
                          metadata=(("source", "synthetic underlying"),)),
            FixtureRecord(candle_id, "candle", times[i], receipt, (450 + i * .1, 450.2 + i * .1,
                          449.9 + i * .1, 450.1 + i * .1), revision=1 if i == 3 else 0,
                          metadata=(("interval", (times[i], times[i] + 10)),),
                          greek_candles=_greek_candles(i, times, scenario)),
            FixtureRecord(ref_id, "reference", refs[i], refs[i] + 1, (), metadata=(("origin", "reported synthetic"),)),
            FixtureRecord(est_id, "estimate", times[i], times[i] + 3, (),
                          inputs=(option_id, spot_id, candle_id, ref_id), metadata=(
                              ("profile", profile), ("offsets", PROFILES[profile]),
                              ("model", "synthetic fixture, not a financial model"), ("terms", contract),
                              ("IV origin", "supplied"), ("basis", "per share"))),
            FixtureRecord(diff_id, "difference", times[i], times[i] + 3, (),
                          inputs=(est_id, ref_id), metadata=(("profile", profile), ("basis", "path minus reference"))),
        ))
        if scenario == "Exact-input provenance" and i == 4:
            records.append(FixtureRecord(f"option:{suffix}:closer-unused", "quote", times[i] + 2, receipt + 3,
                                         (bids[i] + .01, asks[i] + .01, 10, 10),
                                         metadata=(("source", "synthetic option; after cutoff"),)))
        if scenario == "Asynchronous receipts/revisions" and i == 3:
            records.append(FixtureRecord(f"{candle_id}:revision:0", "candle", times[i], receipt - 1,
                                         (449.9, 450.3, 449.8, 450.0), revision=0,
                                         metadata=(("interval", (times[i], times[i] + 10)),
                                                   ("selection", "older completed revision"))))
            records[-5] = replace(records[-5], revision=2, quality="invalid revision; excluded",
                                  metadata=(("interval", (times[i], times[i] + 10)),
                                            ("selection", "invalid selected revision; no fallback")))
    option_offset, spot_offset = PROFILES[profile]
    options = [row for row in records if row.id.startswith("option:")]
    spots = [row for row in records if row.id.startswith("spot:")]
    for i, record in enumerate(records):
        if record.kind != "estimate":
            continue
        index = int(record.id.rsplit(":", 1)[1])
        valuation = times[index] + 3
        def selected(rows, offset, window):
            if profile == "empty window":
                return None
            eligible = [row for row in rows if row.receipt <= valuation + offset
                        and row.receipt >= valuation + offset - window]
            return max(eligible, key=lambda row: (row.receipt, row.id)) if eligible else None
        option = selected(options, option_offset, 2)
        spot = selected(spots, spot_offset, 5)
        records[i] = replace(record, inputs=tuple(key for key in (
            option.id if option else None, spot.id if spot else None, record.inputs[2], record.inputs[3])
            if key is not None))
        if scenario == "Asynchronous receipts/revisions" and index == 3:
            records[i] = replace(records[i], quality="invalid selected candle revision; excluded",
                                 metadata=(*records[i].metadata, ("selection", "no older fallback")))
    records.sort(key=lambda row: (row.receipt, row.id))
    return FixtureBatch(f"{contract}:{seed}:{scenario}", generation, tuple(records),
                        MappingProxyType({key: tuple(ids) for key, ids in row_ids.items()}),
                        profile, scenario, boundary)


def columns(batch, metric="Delta"):
    by_id = {row.id: row for row in batch.records}
    quote = [by_id[key] for key in batch.row_ids["option"]]
    spot = [by_id[key] for key in batch.row_ids["spot"]]
    candles = [by_id[key] for key in batch.row_ids["candle"]]
    refs = [by_id[key] for key in batch.row_ids["reference"]]
    estimates = [by_id[key] for key in batch.row_ids["estimate"]]
    differences = [by_id[key] for key in batch.row_ids["difference"]]
    _, reference, values, limits = METRICS[metric]
    profiles, quantiles = [], []
    for i, estimate in enumerate(values[:len(estimates)]):
        if (batch.profile == "empty window" or
                any("excluded" in row.quality for row in estimates[i:i + 1])):
            profiles.append(None)
            quantiles.append(None)
            continue
        median = estimate + (-.2, .15, 0, .2, -.1, .1)[i] * (limits[1] - limits[0]) * .03
        scale = (limits[1] - limits[0]) * .03 * (.75 + .05 * i)
        profile, qs = _distribution(median, scale, (0, .12, -.12, .18, -.08, .1)[i])
        profiles.append(profile)
        quantiles.append(qs)
    rendered_values = [None if batch.profile == "empty window" or "excluded" in row.quality else value
                       for row, value in zip(estimates, values)]
    def event_time(row):
        return row.event if row.event is not None else float("nan")

    return {
        "times": [event_time(row) for row in quote],
        "spot_times": [event_time(row) for row in spot],
        "estimate_times": [event_time(row) for row in estimates],
        "difference_times": [event_time(row) for row in differences],
        "bids": [row.values[0] for row in quote], "asks": [row.values[1] for row in quote],
        "bid_sizes": [row.values[2] for row in quote], "ask_sizes": [row.values[3] for row in quote],
        "spot_bids": [row.values[0] for row in spot], "spot_asks": [row.values[1] for row in spot],
        "candle_times": [event_time(row) for row in candles],
        "opens": [row.values[0] for row in candles], "highs": [row.values[1] for row in candles],
        "lows": [row.values[2] for row in candles], "closes": [row.values[3] for row in candles],
        "reference_dates": [event_time(row) for row in refs], "reference_values": list(reference[:len(estimates)]),
        "values": rendered_values, "profiles": profiles, "quantiles": quantiles,
        "differences": [None if a is None or b is None else a - b
                        for a, b in zip(rendered_values, reference)],
        "greek_candles": [dict(row.greek_candles)[metric] for row in candles],
    }


def request(**filters):
    return DataRequest("synthetic-quotes", "quotes-greeks", filters=filters)


class FixturePlayback:
    def __init__(self):
        self.reset()

    def reset(self):
        self.boundary = 0
        self.playing = False

    def step(self):
        self.boundary = min(6, self.boundary + 1)
        return self.boundary

    def toggle(self):
        self.playing = not self.playing
        return self.playing
