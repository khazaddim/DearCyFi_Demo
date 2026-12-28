"""Self-contained synthetic linked workspace widget."""

import asyncio
import math
from dataclasses import asdict

import dearcygui as dcg
import numpy as np

from dearcyfi import AnalyticsConvention, AnalyticsTrace, DearCyFi, PlotAnalyticsSeries, PlotQuoteSeries
from dearcyfi.analytics_series import ANALYTICS_COLORS, ANALYTICS_FLAGS, ANALYTICS_SIZES
from dearcyfi.quote_series import QUOTE_COLORS, QUOTE_FLAGS, QUOTE_SIZES

from .quote_fixture import (FixturePlayback, METRICS, PROFILES, SCENARIOS, build_fixture, columns, request)


class QuoteControlsWindow:
    """A reusable secondary viewport; closing hides it without discarding controls."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.context = dcg.Context()
        self.context.queue = workspace.context.queue
        self.initialized = False
        self.shown = False
        self.window = dcg.Window(self.context, parent=self.context.viewport,
                                 label="Quote controls", primary=True)

    def open(self):
        if not self.initialized:
            self.context.viewport.initialize(title="DearCyFi | Quote controls", width=760, height=720,
                                             close_callback=self.hide)
            self.context.viewport.wait_for_input = False
            self.initialized = True
        self.shown = True
        self.context.running = True
        self.window.show = True
        self.context.viewport.visible = True
        self.context.viewport.wake()

    def hide(self):
        if self.initialized:
            self.shown = False
            self.context.running = True
            self.window.show = False
            self.context.viewport.visible = False
            self.workspace.context.viewport.wake()

    def render(self):
        if self.initialized:
            self.context.viewport.render_frame()

    def destroy(self):
        if self.initialized:
            self.context.viewport.destroy()
            self.initialized = False


class QuotesWorkspace(dcg.ChildWindow):
    provider_id = "synthetic-quotes"
    display_name = "Quotes & Greeks (Synthetic)"

    def __init__(self, context, *, on_load_requested=None, on_status=None, on_datum_click=None,
                 on_inspection_stale=None, views=None,
                 controls_window=False, **kwargs):
        super().__init__(context, **kwargs)
        self.on_load_requested = on_load_requested
        self.on_status = on_status
        self.on_datum_click = on_datum_click
        self.on_inspection_stale = on_inspection_stale
        self.batch = None
        self.pin = None
        self.pin_batch = None
        self._pin_point = None
        self.generation = 0
        self.metric = "Delta"
        self.playback = FixturePlayback()
        self.task = None
        self.plots = {}
        self.series = {}
        self.colors = {}
        self.color_controls = {}
        self.component_controls = {}
        self._building = False
        self._last_x = None
        self._initial_view = True
        self.cursor_tags = {}
        self.highlights = {}
        self.controls_window = None
        if views is None:
            with dcg.TabBar(context, parent=self):
                views = {}
                tabs = [("overview", "Overview"), ("details", "Underlying & Difference")]
                if not controls_window:
                    tabs.append(("controls", "Controls"))
                for name, title in tabs:
                    views[name] = dcg.Tab(context, label=title)
        if controls_window:
            self.controls_window = QuoteControlsWindow(self)
            controls_parent = self.controls_window.window
            context = self.controls_window.context
        else:
            controls_parent = dcg.ChildWindow(context, parent=views["controls"], width="fillx", height="filly")
        with controls_parent:
            dcg.Text(context, value="Offline synthetic SPY options / underlying. No market data or pricing model.")
            with dcg.HorizontalLayout(context):
                self.scenario = dcg.Combo(context, label="Scenario", items=list(SCENARIOS), value="V2 visual",
                                          width=210, callback=self._control(self._reload))
                self.contract = dcg.Combo(context, label="Contract", items=["SPY 15 DTE put", "QQQ 30 DTE call"],
                                          value="SPY 15 DTE put", width=170, callback=self._control(self._reload))
                self.metric_control = dcg.Combo(context, label="Metric", items=list(METRICS), value="Delta",
                                                width=115, callback=self._control(self._change_metric))
                self.profile = dcg.Combo(context, label="Profile", items=list(PROFILES), value="baseline",
                                         width=150, callback=self._control(self._reload))
                self.basis = dcg.Combo(context, label="Time basis", items=["Native", "Matched"],
                                       value="Native", width=115, callback=self._control(self._change_basis))
                self.seed = dcg.InputValue(context, label="Seed", value=2026, width=90, callback=self._control(self._reload))
            with dcg.HorizontalLayout(context):
                dcg.Button(context, label="Play/Pause", callback=self._control(self._play))
                dcg.Button(context, label="Step", callback=self._control(self._step))
                dcg.Button(context, label="Reset fixture", callback=self._control(self._reset))
                dcg.Button(context, label="Reset view", callback=self._control(self._reset_view))
                dcg.Button(context, label="Clear pin", callback=self._control(self._clear))
                dcg.Button(context, label="Reveal inputs", callback=self._control(self._reveal))
            dcg.Text(context, value="Playback reveals fixture batches; Play restarts at the end. Reset fixture clears to boundary 0.", wrap=700)
            with dcg.HorizontalLayout(context):
                for name, default, callback in (
                    ("markers", True, self._component), ("weighted", True, self._component),
                    ("pair links", True, self._component), ("guides", False, self._component),
                    ("details", True, self._component), ("tooltips", True, self._component),
                    ("step quotes", False, self._component), ("reference source", True, self._source),
                    ("option source", True, self._source), ("underlying source", True, self._source),
                    ("candle source", True, self._source),
                ):
                    dcg.Checkbox(context, label=name, value=default, user_data=name, callback=self._control(callback))
            with dcg.HorizontalLayout(context):
                for title, name, default in (("Violin", "violins", False), ("Quantiles", "quantiles", True),
                                              ("Greek candle", "greek candles", False)):
                    with dcg.ChildWindow(context, width=220, height=125 if name == "greek candles" else 75):
                        dcg.Text(context, value=title)
                        self.component_controls[name] = dcg.Checkbox(
                            context, label=name, value=default, user_data=name, callback=self._control(self._component))
                        if name == "greek candles":
                            dcg.Slider(context, label="Midpoint radius px", value=6, min_value=3, max_value=12,
                                       width=180, print_format="%.0f",
                                       callback=self._control(lambda s, a, u: self._style(
                                           "analytics", greek_candle_midpoint_radius=s.value)))
            with dcg.HorizontalLayout(context):
                self.quote_weight = dcg.Slider(context, label="Quote glyph weight", width=140, value=.25,
                                               min_value=.1, max_value=.45, print_format="%.2f",
                                               callback=self._control(lambda s, a, u: self._style("quote", glyph_weight=s.value)))
                self.analytics_weight = dcg.Slider(context, label="Analytics glyph weight", width=140, value=.25,
                                                   min_value=.1, max_value=.45, print_format="%.2f",
                                                   callback=self._control(lambda s, a, u: self._style("analytics", glyph_weight=s.value)))
                self.gap = dcg.Slider(context, label="Quote label gap px", width=140, value=6, min_value=0,
                                      max_value=30, print_format="%.0f",
                                      callback=self._control(lambda s, a, u: self._style("quote", quote_label_gap=s.value)))
                self.hold = dcg.Slider(context, label="Step hold seconds", width=140, value=8, min_value=1,
                                       max_value=60, print_format="%.0f", callback=self._control(self._reload))
            with dcg.CollapsingHeader(context, label="Role RGB / alpha (presentation only)", value=False):
                with dcg.HorizontalLayout(context):
                    groups = [("Quote", QUOTE_COLORS, "quote"),
                              ("Analytics shared", {key: value for key, value in ANALYTICS_COLORS.items()
                                                    if not key.startswith(("violin_", "outer_", "inner_", "median",
                                                                           "greek_candle_"))}, "analytics"),
                              ("Violin", {key: value for key, value in ANALYTICS_COLORS.items()
                                          if key.startswith("violin_")}, "analytics"),
                              ("Quantiles", {key: value for key, value in ANALYTICS_COLORS.items()
                                             if key.startswith(("outer_", "inner_", "median"))}, "analytics"),
                              ("Greek candle", {key: value for key, value in ANALYTICS_COLORS.items()
                                                if key.startswith("greek_candle_")}, "analytics")]
                    for title, colors, owner in groups:
                        with dcg.ChildWindow(context, width=340, height=250):
                            dcg.Text(context, value=title)
                            for name, default in colors.items():
                                self.color_controls[(owner, name)] = dcg.ColorEdit(
                                    context, label=name, value=default, width=260, user_data=(owner, name),
                                    callback=self._control(self._color),
                                )
            self.status = dcg.Text(context, value="Paused | native elapsed seconds | baseline | generation 0")
        context = self.context
        for view, charts in (("overview", (("price", "Option premium ($ / share)"),
                                           ("metric", "Delta / signed long-put delta / share"))),
                             ("details", (("underlying", "Underlying / synthetic candles"),
                                          ("difference", "Matched difference (synthetic)")))):
            if self.controls_window is not None:
                dcg.Button(context, parent=views[view], label="Quote controls...", callback=self._open_controls)
            with dcg.HorizontalLayout(context, parent=views[view], no_wrap=True):
                with dcg.ChildWindow(context, label=f"{view}_area",
                                     width="fillx" if view == "overview" else "viewport.width-700",
                                     height="filly"):
                    for name, label in charts:
                        chart = DearCyFi(context, label=label, width="fillx", height="viewport.height/2-65",
                                         allow_time_collapse=False, on_datum_click=self._datum,
                                         on_chart_restored=self._restored, prewarm=False,
                                         collapsed_time_cursor_tag=False, apply_date_context_labels=False)
                        chart.X1.label = "Elapsed seconds (synthetic)"
                        chart.X1.scale = dcg.AxisScale.LINEAR
                        chart.Y1.label = label
                        with chart.X1:
                            tag = dcg.AxisTag(context, coord=0, text="", bg_color=(50, 70, 95, 255))
                            tag.show = False
                        self.cursor_tags[name] = tag
                        self.highlights[name] = dcg.DrawInPlot(context, parent=chart, no_legend=True, ignore_fit=True)
                        self.plots[name] = chart
                if view == "details":
                    self.inspector = dcg.ChildWindow(context, width=330, height="filly")
                    with self.inspector:
                        dcg.Text(context, value="Exact record inspector")
                        self.record_selector = dcg.Combo(context, label="Record ID", items=[], width=300,
                                                         callback=self._select_record)
                        self.pin_text = dcg.Text(context, value="No pin. Click a quote or estimate; sizes are displayed, not executed.", wrap=310)
                        self.record_text = dcg.Text(context, value="Inputs and profile appear here.", wrap=310)
        for name in ("underlying", "metric", "difference"):
            self.plots[name].X1.linked_axis = self.plots["price"].X1
        for chart in self.plots.values():
            chart.handlers = [*chart.handlers, dcg.AxesResizeHandler(context, callback=self._axes_changed),
                              dcg.MouseMoveHandler(context, callback=self._cursor)]
        self._reload()
        self.render_controls()

    def _control(self, callback):
        def invoke(sender, target, value):
            callback(sender, target, value)
            self.context.viewport.wake(full_refresh=True)
        return invoke

    def _open_controls(self, sender=None, target=None, value=None):
        if self.controls_window is not None:
            self.controls_window.open()

    def hide_controls(self):
        if self.controls_window is not None:
            self.controls_window.hide()

    def render_controls(self):
        if self.controls_window is not None:
            self.controls_window.render()

    def close_controls(self):
        if self.controls_window is not None:
            self.controls_window.destroy()

    def build_request(self):
        return request(seed=int(self.seed.value), scenario=self.scenario.value, contract=self.contract.value,
                       profile=self.profile.value, generation=self.generation + 1,
                       boundary=6 if self.batch is None else self.playback.boundary)

    def load(self, request):
        return build_fixture(request)

    def _reload(self, sender=None, target=None, value=None):
        if self._building:
            return
        self._building = True
        try:
            self.generation += 1
            req = self.build_request()
            if callable(self.on_load_requested):
                self.on_load_requested(self, req)
            else:
                self.publish(self.load(req))
        finally:
            self._building = False

    def publish(self, batch):
        if self.batch is not None and batch.generation < self.batch.generation:
            return
        old = self.batch
        if old is not None and callable(self.on_inspection_stale):
            for key, old_ids in old.row_ids.items():
                new_ids = batch.row_ids.get(key, ())
                if (old.identity != batch.identity or old.profile != batch.profile
                        or any(record_id not in new_ids for record_id in old_ids)):
                    self.on_inspection_stale(key)
        if old is not None and old.identity != batch.identity:
            self.pin = None
            self.pin_batch = None
            self._pin_point = None
        elif old is not None and old.profile != batch.profile and self.pin is not None:
            self.pin_batch = old
        if self.batch is None:
            self.playback.boundary = 6
            batch = build_fixture(request(seed=int(self.seed.value), scenario=self.scenario.value,
                                           contract=self.contract.value, profile=self.profile.value,
                                           generation=batch.generation, boundary=6))
        self.batch = batch
        for chart in self.plots.values():
            chart._quote_fixture_identity = batch.identity
        if old is not None and self.pin is not None:
            if self.pin not in {row.id for row in batch.records} and self.pin_batch is None:
                self.pin_batch = old
                self._pin_point = None
        data = columns(batch, self.metric)
        try:
            self._publish_series(data)
        except Exception:
            self.batch = old
            raise
        self._status()
        self.record_selector.items = [row.id for row in batch.records]
        self._show_pin()

    def _publish_series(self, data):
        context = self.context
        display_times = data["times"]
        if self.basis.value == "Matched":
            display_times = [i * 12 if math.isfinite(t) else float("nan") for i, t in enumerate(data["times"])]
        for name, chart in self.plots.items():
            if name == "price":
                if "quote" not in self.series:
                    item = PlotQuoteSeries(context, parent=chart, dates=display_times, source_dates=data["times"], bids=data["bids"],
                                           asks=data["asks"], bid_sizes=data["bid_sizes"], ask_sizes=data["ask_sizes"],
                                           label="Option quote", show_details=True, glyph_weight=self.quote_weight.value,
                                           quote_label_gap=self.gap.value, units="$ / share",
                                           time_formatter=lambda t: f"{t:g}s",
                                           tooltip_formatter=self._tooltip("option"))
                    chart.register_time_series("option", item)
                    self.series["quote"] = item
                else:
                    self.series["quote"].update_all(dates=display_times, source_dates=data["times"], bids=data["bids"], asks=data["asks"],
                                                    bid_sizes=data["bid_sizes"], ask_sizes=data["ask_sizes"])
            elif name == "underlying":
                if "spot" not in self.series:
                    item = PlotQuoteSeries(context, parent=chart, dates=display_times, source_dates=data["times"], bids=data["spot_bids"],
                                           asks=data["spot_asks"], label="Underlying quote",
                                           tooltip_formatter=self._tooltip("spot"))
                    chart.register_time_series("spot", item)
                    self.series["spot"] = item
                    chart.set_candle_layer("candle", dates=data["candle_times"], opens=data["opens"],
                                           highs=data["highs"], lows=data["lows"], closes=data["closes"],
                                           label="Synthetic candle")
                else:
                    self.series["spot"].update_all(dates=display_times, source_dates=data["times"], bids=data["spot_bids"], asks=data["spot_asks"])
                    chart.set_candle_layer("candle", dates=data["candle_times"], opens=data["opens"],
                                           highs=data["highs"], lows=data["lows"], closes=data["closes"],
                                           label="Synthetic candle")
            elif name == "metric":
                convention = AnalyticsConvention(self.metric, METRICS[self.metric][0], "per share")
                if "analytics" not in self.series:
                    self.series["analytics"] = PlotAnalyticsSeries(
                        context, parent=chart, dates=display_times, source_dates=data["times"], values=data["values"], convention=convention,
                        trace=AnalyticsTrace("calculated", "synthetic"), reference_dates=data["reference_dates"],
                        reference_values=data["reference_values"], reference_convention=convention,
                        reference_trace=AnalyticsTrace("reported", "synthetic"), profiles=data["profiles"],
                        quantiles=data["quantiles"], label="Estimate", show_quantiles=True, show_details=True,
                        show_reference_markers=False, greek_candles=data["greek_candles"],
                        show_greek_candles=self.component_controls["greek candles"].value,
                        glyph_weight=self.analytics_weight.value, tooltip_formatter=self._tooltip("estimate"))
                    chart.register_time_series("estimate", self.series["analytics"])
                    self.series["reference"] = PlotAnalyticsSeries(
                        context, parent=chart, dates=data["reference_dates"], values=data["reference_values"],
                        convention=convention, trace=AnalyticsTrace("reported", "synthetic"), label="Reference",
                        estimate_color=(111, 168, 255, 255), marker_shape="circle", show_pair_links=False, show_details=True,
                        tooltip_formatter=self._tooltip("reference"))
                    chart.register_time_series("reference", self.series["reference"])
                    self.series["analytics"].set_reference_source(self.series["reference"])
                else:
                    self.series["analytics"]._convention = convention
                    self.series["analytics"]._reference_convention = convention
                    self.series["analytics"].update_all(
                        dates=display_times, source_dates=data["times"], values=data["values"], reference_dates=data["reference_dates"],
                        reference_values=data["reference_values"], reference_convention=convention,
                        reference_trace=AnalyticsTrace("reported", "synthetic"), profiles=data["profiles"],
                        quantiles=data["quantiles"], greek_candles=data["greek_candles"])
                    self.series["reference"]._convention = convention
                    self.series["reference"].update_all(dates=data["reference_dates"], values=data["reference_values"])
            elif name == "difference":
                convention = AnalyticsConvention(self.metric, METRICS[self.metric][0] + " difference", "per share")
                differences = [None if a is None or b is None else a - b
                               for a, b in zip(data["values"], data["reference_values"])]
                if "difference" not in self.series:
                    self.series["difference"] = PlotAnalyticsSeries(
                        context, parent=chart, dates=display_times, source_dates=data["times"], values=differences, convention=convention,
                        trace=AnalyticsTrace("difference", "synthetic", minuend="estimate", reference="reference"),
                        label="Estimate - reference", show_pair_links=False, connect=True)
                    chart.register_time_series("difference", self.series["difference"])
                else:
                    self.series["difference"]._convention = convention
                    self.series["difference"].update_all(dates=display_times, source_dates=data["times"], values=differences)
        if self._initial_view:
            self._reset_view()
            self._initial_view = False

    def _change_metric(self, sender=None, target=None, value=None):
        self.metric = self.metric_control.value
        if self.batch is not None:
            record = next((row for row in self.batch.records if row.id == self.pin), None)
            if record is not None and record.kind != "quote":
                self._pin_point = None
        if self.batch is not None:
            self._publish_series(columns(self.batch, self.metric))
            self._show_pin()
        self.plots["metric"].Y1.label = f"{self.metric} / {METRICS[self.metric][0]}"
        self.plots["difference"].Y1.label = f"{self.metric} difference / {METRICS[self.metric][0]}"
        limits = METRICS[self.metric][3]
        self.plots["metric"].Y1.configure(min=limits[0], max=limits[1], no_initial_fit=True)
        delta = (limits[1] - limits[0]) / 4
        self.plots["difference"].Y1.configure(min=-delta, max=delta, no_initial_fit=True)

    def _change_basis(self, sender=None, target=None, value=None):
        if self.batch is not None:
            self._publish_series(columns(self.batch, self.metric))
        self._status()
        self._show_pin()

    def _component(self, sender, target, value):
        name = sender.user_data
        if name == "markers":
            for item in ("quote", "spot", "analytics"):
                self._style("quote" if item != "analytics" else "analytics", markers=value)
        elif name == "weighted":
            self._style("quote", show_weighted_midpoint=value)
        elif name == "pair links":
            self._style("analytics", show_pair_links=value)
        elif name == "violins":
            self._style("analytics", show_violins=value)
        elif name == "quantiles":
            self._style("analytics", show_quantiles=value)
        elif name == "greek candles":
            self._style("analytics", show_greek_candles=value)
        elif name == "guides":
            self._style("analytics", show_guides=value)
        elif name == "details":
            self._style("quote", show_details=value)
            self._style("analytics", show_details=value)
        elif name == "tooltips":
            self._style("quote", tooltip=value)
            self._style("analytics", tooltip=value)
        elif name == "step quotes":
            item = self.series.get("quote")
            if item is not None:
                item._mode = "step" if value else "observations"
                item._max_hold_seconds = float(self.hold.value)
                item.render()

    def _source(self, sender, target, value):
        name = sender.user_data
        if name == "reference source":
            item = self.series.get("analytics")
            if item is not None:
                self.series["reference"].show = value
                item._reference_visibility_changed()
        else:
            key = {"option source": "quote", "underlying source": "spot", "candle source": "candle"}[name]
            if key == "candle":
                item = self.plots["underlying"].get_time_series("candle")
            else:
                item = self.series.get(key)
            if item is not None:
                item.show = value
        self._show_pin()

    def _color(self, sender, target, value):
        owner, name = sender.user_data
        rgba = tuple(dcg.color_as_ints(value))
        self.colors[(owner, name)] = rgba
        self._style(owner, **{name: rgba})

    def _style(self, owner, **options):
        for key, item in self.series.items():
            if (owner == "quote" and key in ("quote", "spot")) or (owner == "analytics" and key in ("analytics", "difference")):
                if key == "difference" and "show_greek_candles" in options:
                    continue
                item.configure_display(**options)

    def _reset_view(self, sender=None, target=None, value=None):
        for chart in self.plots.values():
            chart.X1.configure(min=-5, max=74, no_initial_fit=True)
        self.plots["price"].Y1.configure(min=2.02, max=2.57, no_initial_fit=True)
        self.plots["underlying"].Y1.configure(min=449.5, max=451, no_initial_fit=True)
        limits = METRICS[self.metric][3]
        self.plots["metric"].Y1.configure(min=limits[0], max=limits[1], no_initial_fit=True)
        delta = (limits[1] - limits[0]) / 4
        self.plots["difference"].Y1.configure(min=-delta, max=delta, no_initial_fit=True)

    def _axes_changed(self, sender, target, value):
        chart = target
        if chart not in self.plots.values() or self._last_x == (chart.X1.min, chart.X1.max):
            return
        self._last_x = (chart.X1.min, chart.X1.max)
        for item in self.series.values():
            if hasattr(item, "_update_glyphs"):
                item._update_glyphs()

    def _cursor(self, sender, chart, value):
        if chart not in self.plots.values():
            return
        position = chart.state.content_pos
        size = chart.state.content_region_avail
        if not value:
            return
        x, y = value
        inside = position[0] <= x < position[0] + size[0] and position[1] <= y < position[1] + size[1]
        for tag in self.cursor_tags.values():
            tag.show = inside
        if not inside or self.batch is None:
            return
        coord = float(chart.X1.mouse_coord)
        if not math.isfinite(coord):
            return
        rows = [row for row in self.batch.records if row.kind == "quote"
                and row.event is not None and 0 <= coord - row.event <= 5]
        row = max(rows, key=lambda row: (row.event, row.id)) if rows else None
        for name, tag in self.cursor_tags.items():
            tag.coord = coord
            tag.text = f"{coord:.2f}s | " + (f"{row.id} age {coord-row.event:.2f}s" if row else "absent (5s)")

    def _datum(self, event):
        if self.batch is None or event.series_id not in self.batch.row_ids:
            return
        if event.index >= len(self.batch.row_ids[event.series_id]):
            return
        record_id = self.batch.row_ids[event.series_id][event.index]
        self.pin = record_id
        self.pin_batch = None
        series = next((chart.get_time_series(event.series_id) for chart in self.plots.values()
                       if event.series_id in chart.time_series_ids), None)
        last_point = getattr(series, "_last_datum_point", None)
        point = last_point[1] if last_point is not None and last_point[0] == event.index else None
        self._pin_point = point
        self._show_pin(point)
        if callable(self.on_datum_click):
            record = next((row for row in self.batch.records if row.id == record_id), None)
            self.on_datum_click(event, record)

    def _select_record(self, sender=None, target=None, value=None):
        if self.batch is not None and self.record_selector.value in {row.id for row in self.batch.records}:
            self.pin = self.record_selector.value
            self.pin_batch = None
            self._pin_point = None
            self._show_pin()

    def _tooltip(self, source):
        def formatter(index, timestamp, datum):
            if self.batch is None or index >= len(self.batch.row_ids[source]):
                return "Stale record"
            text = f"{self.batch.row_ids[source][index]} | {timestamp:.3f}s | {datum}"
            if source == "estimate" and self.component_controls["greek candles"].value:
                candle_id = self.batch.row_ids["candle"][index]
                record = next(row for row in self.batch.records if row.id == candle_id)
                candle = dict(record.greek_candles)[self.metric]
                if candle is not None:
                    text += (f"\nGreek at underlying midpoint: {candle.midpoint} | {candle.midpoint_basis}"
                             f"\nCandle input: {candle_id} | {candle.calculation}")
            return text
        return formatter

    def _show_pin(self, point=None):
        if self.batch is None:
            return
        source = self.pin_batch or self.batch
        record = next((row for row in source.records if row.id == self.pin), None)
        stale = " (stale profile/generation)" if self.pin_batch is not None else ""
        self.pin_text.value = "No pin." if record is None else f"Pinned{stale}: {record.id}\n{record.kind} | {record.quality}"
        self.record_text.value = "No exact inputs." if record is None else (
            f"Event: {record.event} | Receipt: {record.receipt}\n"
            f"Values: {record.values}\nInputs: {', '.join(record.inputs) or 'none'}\n"
            f"Metadata: {record.metadata}\nBasis: {self.basis.value}")
        self._highlight(record, point if point is not None else self._pin_point)

    def _highlight(self, record, point=None):
        for layer in self.highlights.values():
            layer.children = []
        if record is None or self.pin_batch is not None or self.batch is None:
            return
        rows = {row.id: row for row in self.batch.records}
        for row in (record, *(rows[key] for key in record.inputs if key in rows)):
            if row.event is None:
                continue
            pane = {"quote": "price" if row.id.startswith("option:") else "underlying",
                    "candle": "underlying", "reference": "metric", "estimate": "metric"}.get(row.kind)
            if pane is None:
                continue
            if pane == "metric" and row.kind == "reference" and not self.series["reference"].show:
                continue
            if row.kind == "quote" and not self.series["quote" if row.id.startswith("option:") else "spot"].show:
                continue
            if row.kind == "candle" and not self.plots["underlying"].get_time_series("candle").show:
                continue
            if row.kind == "quote":
                values = [value for value in row.values[:2] if value is not None and math.isfinite(value)]
                value = sum(values) / len(values) if values else None
            elif row.kind == "candle":
                value = row.values[3]
            else:
                metric = METRICS[self.metric]
                index = int(row.id.rsplit(":", 1)[1])
                value = metric[1 if row.kind == "reference" else 2][index]
            if row.id == record.id and point is not None:
                if point[0] == row.event and math.isfinite(point[1]):
                    value = point[1]
            if value is not None:
                selected = row.id == record.id
                dcg.DrawCircle(self.context, parent=self.highlights[pane], center=(row.event, value),
                               radius=-10 if selected else -14,
                               color=(255, 255, 255, 255) if selected else (140, 155, 177, 180),
                               fill=0, thickness=-2 if selected else -1)

    def _clear(self, sender=None, target=None, value=None):
        self.pin = None
        self.pin_batch = None
        self._pin_point = None
        self._show_pin()

    def _reveal(self, sender=None, target=None, value=None):
        if self.batch is None or self.pin is None:
            return
        if self.pin_batch is not None:
            self.record_text.value = "Pinned inputs are stale; clear or select a current-generation record."
            return
        rows = {row.id: row for row in self.batch.records}
        selected = rows.get(self.pin)
        if selected is None:
            return
        candidates = [rows[key] for key in selected.inputs if key in rows and rows[key].event is not None]
        def visible(row):
            if row.kind == "reference":
                return self.series["reference"].show and self.series["reference"].enabled
            if row.kind == "quote":
                return self.series["quote" if row.id.startswith("option:") else "spot"].show
            if row.kind == "candle":
                return self.plots["underlying"].get_time_series("candle").show
            return True
        inputs = [row for row in candidates if visible(row)]
        if not inputs:
            self.record_text.value = "Unavailable or hidden exact inputs; no nearest substitution."
            return
        if len(inputs) != len(selected.inputs):
            self.record_text.value = "Some exact inputs are hidden, unavailable, or out of the selected time basis."
        low, high = min(row.event for row in inputs), max(row.event for row in inputs)
        for chart in self.plots.values():
            chart.X1.configure(min=low - 2, max=high + 2, no_initial_fit=True)

    def _restored(self, chart):
        if self.batch is None:
            return
        if getattr(chart, "_quote_fixture_identity", None) != self.batch.identity:
            self.pin = None
            self.status.value = "Provenance unresolved: fixture identity differs."
            return
        data = columns(self.batch, self.metric)
        expected = {
            "option": (data["times"], data["bids"], data["asks"]),
            "spot": (data["times"], data["spot_bids"], data["spot_asks"]),
            "estimate": (data["times"], data["values"]),
            "reference": (data["reference_dates"], data["reference_values"]),
            "candle": (data["candle_times"], data["opens"], data["highs"], data["lows"], data["closes"]),
            "difference": (data["times"], [a - b for a, b in zip(data["values"], data["reference_values"])]),
        }
        for key in self.batch.row_ids:
            if key in chart.time_series_ids:
                item = chart.get_time_series(key)
                actual = [item.source_dates]
                if key in ("option", "spot"):
                    actual.extend([item.bids, item.asks])
                elif key in ("estimate", "reference", "difference"):
                    actual.append(item.values)
                elif key == "candle":
                    actual.extend([item.opens, item.highs, item.lows, item.closes])
                if len(item.source_dates) != len(self.batch.row_ids[key]) or any(
                        not np.array_equal(left, right, equal_nan=True)
                        for left, right in zip(actual, expected[key])):
                    self.pin = None
                    self.status.value = "Provenance unresolved: restored chart contents differ."
                    return
                name = {"option": "quote", "spot": "spot", "estimate": "analytics",
                        "reference": "reference", "candle": "candle", "difference": "difference"}.get(key)
                if name is not None:
                    self.series[name] = item
        if "difference" in chart.time_series_ids:
            self.series["difference"] = chart.get_time_series("difference")
        if chart is self.plots["metric"] and "analytics" in self.series and "reference" in self.series:
            self.series["analytics"].set_reference_source(self.series["reference"])
        self.status.value = "Provenance rebound only for matching fixture order/identity."

    def _status(self):
        self.status.value = (f"{'Playing' if self.playback.playing else 'Paused'} | {self.basis.value} elapsed | "
                             f"{self.profile.value} | generation {self.generation} | boundary {self.playback.boundary} | "
                             f"records {len(self.batch.records) if self.batch else 0}")
        if callable(self.on_status):
            self.on_status(self.status.value)

    def _step(self, sender=None, target=None, value=None):
        self.playback.step()
        self._reload()

    def _play(self, sender=None, target=None, value=None):
        restart = not self.playback.playing and self.playback.boundary == 6
        self.playback.toggle()
        if restart:
            self.playback.boundary = 0
            self._reload()
        if self.playback.playing and (self.task is None or self.task.done()):
            self.task = asyncio.get_running_loop().create_task(self._run())
        elif not self.playback.playing and self.task is not None:
            self.task.cancel()
            self.task = None
        self._status()

    async def _run(self):
        while self.playback.playing:
            await asyncio.sleep(.5)
            if self.playback.playing:
                self._step()
                if self.playback.boundary == 6:
                    self.playback.playing = False
                    self._status()

    def _reset(self, sender=None, target=None, value=None):
        self.dispose()
        self.playback.reset()
        self._reload()

    def dispose(self):
        self.playback.playing = False
        if self.task is not None and not self.task.done():
            self.task.cancel()
        self.task = None
