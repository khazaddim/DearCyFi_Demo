"""Standalone native viewer for a validated notebook research snapshot.

The GUI event loop is owned by this process.  ``build_view`` also supports
constructing the same charts without initializing a viewport, for local tests.
"""

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile

import dearcygui as dcg
from dearcyfi import AnalyticsConvention, AnalyticsTrace, DearCyFi, PlotAnalyticsSeries, PlotQuoteSeries

if __package__:
    from .inspector import ResearchInspector
    from .snapshot import load_snapshot
else:  # The controller launches this file by absolute path.
    from inspector import ResearchInspector
    from snapshot import load_snapshot


def _timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _utc(value):
    return datetime.fromtimestamp(float(value), timezone.utc).isoformat().replace("+00:00", "Z")


def _text(value):
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _numeric(value):
    return value is not None and isinstance(value, (int, float)) and math.isfinite(value)


def _convention_key(calculation):
    convention = calculation["convention"]
    return (calculation["kind"], convention.get("unit"), convention.get("sign"), convention.get("normalization"))


def _candle_columns(view):
    rows = view["plot_values"]
    return {"dates": [_timestamp(t) for t in view["plot_times_utc"]],
            "opens": [row["open"] for row in rows], "highs": [row["high"] for row in rows],
            "lows": [row["low"] for row in rows], "closes": [row["close"] for row in rows],
            "volume": [row.get("volume") for row in rows]}


class ChartView:
    """Publish plots and exact research bindings as one replaceable view."""

    def __init__(self, context, snapshot, parent=None):
        self.context = context
        self.window = parent if parent is not None else dcg.Window(
            context, label="Synthetic option and SPY study", primary=True, width="fillx", height="filly")
        self.inspector = None
        self.root = None
        self.charts = {}
        self.layers = {}
        self.late_layers = {}
        self._visibility = None
        self.replace(snapshot)

    def _chart(self, parent, label, binding, role, height=265):
        chart = DearCyFi(
            self.context, parent=parent, label=label, width="fillx", height=height,
            prewarm=False, allow_time_collapse=False, collapsed_time_cursor_tag=False,
            use_local_time=False, use_24_hour=True, use_iso8601=True, apply_date_context_labels=False,
            on_datum_click=lambda event: self._datum(binding, role, event),
            on_chart_restored=lambda chart: self._restored(binding),
        )
        chart.X1.label = "UTC: candle interval start; quote local receipt"
        chart.Y1.label = label
        return chart

    def replace(self, snapshot):
        """Prepare hidden charts first; leave the current view intact on failure."""
        model = ResearchInspector(snapshot)
        context = self.context
        binding = model.binding
        root = dcg.ChildWindow(context, parent=self.window, width="fillx", height="filly", show=False)
        charts, layers, late_layers, by_series = {}, {}, {}, {}
        try:
            with root:
                dcg.Text(context, value=("Synthetic data only | local receipt pairing, not provider simultaneity | "
                                         "late eligibility is a study rule"), wrap=1400)
                with dcg.HorizontalLayout(context, no_wrap=True):
                    with dcg.ChildWindow(context, width="viewport.width-465", height="filly") as chart_area:
                        for role, title in (("option", "Option premium / USD per share"),
                                            ("spy", "SPY price / USD")):
                            charts[role] = self._chart(chart_area, title, binding, role)
                        charts["spy"].X1.linked_axis = charts["option"].X1
                        # Separate scales for incompatible units/sign conventions, not implicit conversion.
                        groups = {}
                        for view in model.snapshot["series_views"]:
                            if view["chart_role"] == "analytics" and view["record_ids"]:
                                first = model.calculations[view["record_ids"][0]]
                                groups.setdefault(_convention_key(first), []).append(view)
                        for group, views in groups.items():
                            kind, unit, sign, normalization = group
                            title = "Synthetic " + kind.upper() + " / " + str(unit)
                            if sign:
                                title += " / " + str(sign)
                            if normalization:
                                title += " / " + str(normalization)
                            chart = self._chart(chart_area, title, binding, kind, height=230)
                            chart.X1.linked_axis = charts["option"].X1
                            charts[group] = chart
                            for view in views:
                                by_series[(kind, view["series_id"])] = chart
                    with dcg.ChildWindow(context, width=435, height="filly"):
                        dcg.Text(context, value="Exact research inputs", wrap=410)
                        dcg.Text(context, value=("Choose a comparison or exact ID. Early candles use the legend; orange rings mark late closes. "
                                                 "Glyph width is not interval duration. Brackets are bid/ask; diamonds are eligible midpoints."), wrap=410)
                        with dcg.HorizontalLayout(context):
                            for instrument in ("option", "spy"):
                                dcg.Checkbox(context, label=f"{instrument.upper()} late revisions", value=True,
                                             callback=lambda s, t, v, r=instrument: self._toggle_late(binding, r, s.value))
                        windows = list(model.windows)
                        window_selector = dcg.Combo(context, label="Comparison window", items=windows,
                                                    value=windows[0] if windows else "", width=275,
                                                    callback=lambda sender, target, value: self._window(binding, sender.value))
                        ids = list(model.records) + list(model.calculations) + list(model.unresolved)
                        record_selector = dcg.Combo(context, label="Exact ID", items=list(dict.fromkeys(ids)), width=275,
                                                    callback=lambda sender, target, value: self._record(binding, sender.value))
                        dcg.Button(context, label="Clear pin", callback=lambda s, t, v: self._clear(binding))
                        status_text = dcg.Text(context, value="", wrap=410)
                        detail_text = dcg.Text(context, value="", wrap=410)
            for role in ("option", "spy"):
                by_series.update({(role, view["series_id"]): charts[role] for view in model.snapshot["series_views"]
                                  if view["chart_role"] == role})
            for view in model.snapshot["series_views"]:
                role = view["chart_role"]
                series_id = view["series_id"]
                if role == "analytics":
                    if not view["record_ids"]:
                        continue
                    calculation = model.calculations[view["record_ids"][0]]
                    kind = calculation["kind"]
                    chart = by_series[(kind, series_id)]
                    convention = calculation["convention"]
                    trace = AnalyticsTrace(origin=str(calculation["role"]), source=_text(calculation["provenance"]),
                                           model=_text(calculation.get("model")), configuration=_text(calculation.get("configuration")))
                    item = PlotAnalyticsSeries(
                        context, parent=chart, dates=[_timestamp(t) for t in view["plot_times_utc"]],
                        values=view["plot_values"],
                        convention=AnalyticsConvention(kind.upper(), str(convention["unit"]),
                                                       normalization=convention.get("normalization"), sign=convention.get("sign")),
                        trace=trace, label=f"Synthetic {calculation['role']} {kind.upper()} ({convention['unit']})",
                        marker_shape="circle" if calculation["role"] in ("quote_reference", "broker_style") else "square",
                        show_pair_links=False, time_formatter=_utc,
                    )
                    chart.register_time_series(series_id, item)
                elif series_id == "candles" or series_id == "late_candles" or series_id.startswith("late_candles:"):
                    chart = charts[role]
                    columns = _candle_columns(view)
                    if series_id == "candles":
                        # Public set_data cannot construct an empty primary candle series.
                        if columns["dates"]:
                            dates = columns["dates"]
                            spacing = dates[1] - dates[0] if len(dates) > 1 else 1
                            weight = min(0.45, 28 / spacing) if len(dates) > 1 and spacing > 0 else 28
                            chart.set_data(**columns, candle_label="Early / primary candles", candle_weight=weight,
                                           volume_kwargs={"show": False}, time_formatter=_utc)
                    elif columns["dates"]:
                        # Each immutable one-row layer avoids the core renderer's
                        # gap-derived wick width. The shared checkbox controls all
                        # of these exact, independently registered late sources.
                        item = chart.set_candle_layer(series_id, **columns, label="Late / revision candles")
                        item.no_legend = True
                elif series_id == "quotes":
                    chart = charts[role]
                    values = view["plot_values"]
                    item = PlotQuoteSeries(context, parent=chart,
                                           dates=[_timestamp(t) for t in view["plot_times_utc"]],
                                           bids=[row.get("bid") for row in values],
                                           asks=[row.get("ask") for row in values],
                                           label=f"{role.upper()} quote / local receipt", units="USD",
                                           time_formatter=_utc, show_weighted_midpoint=False)
                    chart.register_time_series(series_id, item)
            # Linked charts must start on the same real elapsed range.  Initial
            # automatic fits on several linked axes can otherwise race each other.
            times = [_timestamp(time) for v in model.snapshot["series_views"] for time in v["plot_times_utc"]]
            if not times:
                times = [_timestamp(w["boundary_utc"]) for w in model.snapshot["windows"]]
            start, end = min(times), max(times)
            margin = max(60.0, (end - start) * 0.03)
            for key, chart in charts.items():
                chart.X1.configure(min=start - margin, max=end + margin, no_initial_fit=True)
                values = []
                for v in model.snapshot["series_views"]:
                    role = v["chart_role"]
                    if role == "analytics":
                        if not v["record_ids"]:
                            continue
                        role = model.calculations[v["record_ids"][0]]["kind"]
                    if by_series.get((role, v["series_id"])) is not chart:
                        continue
                    for row in v["plot_values"]:
                        if role in ("iv", "delta"):
                            values.append(row)
                        elif v["series_id"] == "quotes":
                            values.extend((row.get("bid"), row.get("ask")))
                        else:
                            values.extend((row.get("low"), row.get("high")))
                values = [value for value in values if _numeric(value)]
                if values:
                    low, high = min(values), max(values)
                    padding = max((high - low) * 0.08, abs(low) * 0.001, 0.01)
                    chart.Y1.configure(min=low - padding, max=high + padding, no_initial_fit=True)
                if key in ("option", "spy"):
                    late_layers[key] = dcg.DrawInPlot(context, parent=chart, no_legend=True, ignore_fit=True)
                layers[key] = dcg.DrawInPlot(context, parent=chart, no_legend=True, ignore_fit=True)
        except Exception:
            root.delete_item()
            raise
        old_root, old_model = self.root, self.inspector
        self.root, self.inspector = root, model
        self.charts, self.layers, self.late_layers, self.by_series = charts, layers, late_layers, by_series
        self.window_selector, self.record_selector = window_selector, record_selector
        self.status_text, self.detail_text = status_text, detail_text
        self._visibility = None
        if old_model is not None:
            old_model.invalidate()
        if old_root is not None:
            old_root.show = False
        root.show = True
        if old_root is not None:
            old_root.delete_item()
        if windows:
            model.select_window(binding, windows[0])
        self.refresh()

    def _is_current(self, binding):
        return self.inspector is not None and self.inspector.current(binding)

    def _datum(self, binding, role, event):
        if self._is_current(binding) and self.inspector.select_datum(binding, role, event.series_id, event.index):
            self.record_selector.value = self.inspector.pin
            self.refresh()

    def _record(self, binding, record_id):
        if self._is_current(binding) and self.inspector.select_record(binding, record_id):
            self.refresh()

    def _window(self, binding, window_id):
        if self._is_current(binding) and self.inspector.select_window(binding, window_id):
            self.refresh()

    def _clear(self, binding):
        if self._is_current(binding):
            self.inspector.clear()
            self.refresh()

    def _toggle_late(self, binding, role, visible):
        if not self._is_current(binding):
            return
        chart = self.charts[role]
        for chart_role, series_id in self.inspector.maps:
            if chart_role == role and (series_id == "late_candles" or series_id.startswith("late_candles:")):
                if series_id in chart.time_series_ids:
                    chart.get_time_series(series_id).show = visible
        self.refresh()

    def _restored(self, binding):
        if self._is_current(binding):
            self.inspector.invalidate()
            self.refresh()

    def _visible(self, role, series_id):
        chart = self.by_series.get((role, series_id))
        if chart is None or series_id not in chart.time_series_ids:
            return False
        item = chart.get_time_series(series_id)
        # Composite quote/analytics legends toggle enabled, not show.
        return bool(chart.show and item.show and getattr(item, "enabled", True))

    def refresh_if_visibility_changed(self):
        if self.inspector is None:
            return
        visible = tuple((key, self._visible(*key)) for key in self.inspector.maps)
        if visible != self._visibility:
            self.refresh()

    def refresh(self):
        model = self.inspector
        self._visibility = tuple((key, self._visible(*key)) for key in model.maps)
        self.status_text.value = (f"Dataset {model.binding.dataset_id} | generation {model.binding.dataset_generation}\n"
                                  "Exact selected IDs are highlighted only when their original registered source is visible.\n"
                                  "Primary candles cannot be constructed empty by the public API; absent early rows stay absent.\n"
                                  "Coincident glyphs may not be individually clickable; choose their IDs in the list.")
        self.detail_text.value = model.describe(self._visible)
        for layer in (*self.layers.values(), *self.late_layers.values()):
            layer.children = []
        if not model.valid:
            return
        # Passive, fixed-pixel close markers make the one-record candle layers
        # visible at ordinary zoom without changing source time, bounds or hits.
        for view in model.snapshot["series_views"]:
            role, series_id = view["chart_role"], view["series_id"]
            if role not in self.late_layers or not (series_id == "late_candles" or series_id.startswith("late_candles:")):
                continue
            if not self._visible(role, series_id):
                continue
            for time, row in zip(view["plot_times_utc"], view["plot_values"]):
                if _numeric(row.get("close")):
                    dcg.DrawCircle(self.context, parent=self.late_layers[role], center=(_timestamp(time), row["close"]),
                                   radius=-5, color=(255, 164, 71, 255), fill=0, thickness=-2)
        for record_id in model.selected_ids():
            for role, series_id, index in model.locations.get(record_id, ()):
                if not self._visible(role, series_id):
                    continue
                view = next(v for v in model.snapshot["series_views"]
                            if v["series_id"] == series_id and
                            (v["chart_role"] == role or v["chart_role"] == "analytics" and role in ("iv", "delta")))
                x = _timestamp(view["plot_times_utc"][index])
                value = view["plot_values"][index]
                if role in ("iv", "delta"):
                    ys = (value,)
                elif series_id == "quotes":
                    ys = (value.get("bid"), value.get("ask"))
                else:
                    ys = (value.get("close"),)
                chart = self.by_series[(role, series_id)]
                layer = next(layer for key, layer in self.layers.items() if self.charts[key] is chart)
                for y in dict.fromkeys(y for y in ys if _numeric(y)):
                    dcg.DrawCircle(self.context, parent=layer, center=(x, y), radius=-10,
                                   color=(255, 255, 255, 255), fill=0, thickness=-2)


def build_view(context, snapshot, parent=None):
    """Construct the viewer without initializing or running a native viewport."""
    return ChartView(context, snapshot, parent=parent)


def _publish_ready(path, token, snapshot):
    path = Path(path)
    payload = {"token": token, "dataset_id": snapshot["dataset_id"],
               "dataset_generation": snapshot["dataset_generation"]}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open an immutable notebook chart snapshot")
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--ready-file", required=True, type=Path)
    parser.add_argument("--token", required=True)
    args = parser.parse_args(argv)
    if not args.snapshot.is_absolute() or not args.ready_file.is_absolute() or not args.token:
        parser.error("--snapshot and --ready-file must be absolute paths and --token must be nonempty")
    snapshot = load_snapshot(args.snapshot)
    context = dcg.Context()
    initialized = False
    try:
        view = build_view(context, snapshot)
        context.viewport.initialize(title="DearCyFi | Synthetic option revision study", width=1600, height=1000)
        initialized = True
        context.viewport.render_frame()
        if not context.running:
            raise RuntimeError("Native window closed before its first rendered frame")
        _publish_ready(args.ready_file, args.token, snapshot)
        while context.running:
            view.refresh_if_visibility_changed()
            context.viewport.render_frame()
    finally:
        if initialized:
            context.viewport.destroy()


if __name__ == "__main__":
    main()
