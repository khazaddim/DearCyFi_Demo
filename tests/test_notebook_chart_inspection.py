from copy import deepcopy
import os
from types import SimpleNamespace

import dearcygui as dcg
import pytest

from notebook_chart_demo.child_chart import build_view
from notebook_chart_demo.fixtures import make_snapshot
from notebook_chart_demo.inspector import ResearchInspector


def _view(snapshot, role, series):
    return next(row for row in snapshot["series_views"]
                if row["chart_role"] == role and row["series_id"] == series)


def _click(view, role, series, index):
    view._datum(view.inspector.binding, role, SimpleNamespace(series_id=series, index=index))


def test_exact_chart_scoped_maps_preserve_coincident_and_supplemental_ids():
    snapshot = make_snapshot(window_ids=["both", "neither"])
    model = ResearchInspector(snapshot)
    binding = model.binding
    for role in ("option", "spy"):
        for plotted in (row for row in snapshot["series_views"] if row["chart_role"] == role):
            ids = plotted["record_ids"]
            assert [model.resolve(binding, role, plotted["series_id"], i) for i in range(len(ids))] == ids
    assert model.resolve(binding, "option", "candles", 0) != model.resolve(binding, "spy", "candles", 0)
    quotes = _view(snapshot, "option", "quotes")
    assert quotes["plot_times_utc"][0] == quotes["plot_times_utc"][1]
    assert model.resolve(binding, "option", "quotes", 0) != model.resolve(binding, "option", "quotes", 1)
    assert model.resolve(binding, "option", "candles", 0) != model.resolve(binding, "option", "late_candles", 0)
    assert model.resolve(binding, "option", "quotes", -1) is None
    assert model.resolve(binding, "option", "quotes", 99999) is None
    # The model owns a detached handoff, not an alias to mutable notebook data.
    first_id = quotes["record_ids"][0]
    quotes["record_ids"].clear()
    assert model.resolve(binding, "option", "quotes", 0) == first_id


def test_window_roles_expose_absent_unrendered_unresolved_and_diagnostics():
    snapshot = make_snapshot(window_ids=["missing_early", "invalid_latest", "above_15"])
    model = ResearchInspector(snapshot)
    assert model.select_window(model.binding, "missing_early")
    description = model.describe()
    assert "option_early_id: absent" in description
    assert "option_late_id" in description
    assert model.select_window(model.binding, "invalid_latest")
    late_id = model.windows["invalid_latest"]["option_late_id"]
    assert model.status(late_id).startswith("unrendered:")
    unknown = model.windows["invalid_latest"]["unresolved_inputs"][0]["id"]
    assert "unresolved:" in model.status(unknown)
    assert model.select_record(model.binding, unknown)
    assert unknown in model.describe()
    assert model.select_window(model.binding, "above_15")
    description = model.describe()
    assert "percent" in description and "decimal" in description
    assert "incompatible" in description.lower()
    assert "not empirical validation" in description


def test_viewport_free_construction_selection_visibility_and_clear():
    snapshot = make_snapshot(window_ids=["both", "above_15"])
    context = dcg.Context()
    view = build_view(context, snapshot)
    option, spy = view.charts["option"], view.charts["spy"]
    for chart in (option, spy):
        assert {"candles", "late_candles", "quotes"} <= set(chart.time_series_ids)
    assert spy.X1.linked_axis == option.X1
    assert ("iv", "percent", "nonnegative", "per option") in view.charts
    assert ("iv", "decimal", "nonnegative", "per option") in view.charts
    limits = (option.X1.min, option.X1.max, option.Y1.min, option.Y1.max)
    ids = _view(snapshot, "option", "quotes")["record_ids"]
    _click(view, "option", "quotes", 1)
    assert view.inspector.pin == ids[1]
    assert view.layers["option"].ignore_fit
    assert view.layers["option"].children
    assert limits == (option.X1.min, option.X1.max, option.Y1.min, option.Y1.max)
    option.get_time_series("quotes").show = False
    view.refresh_if_visibility_changed()
    assert view.inspector.status(ids[1], view._visible) == "hidden"
    assert not view.layers["option"].children
    quote = option.get_time_series("quotes")
    quote.show = True
    quote.enabled = False  # The public legend changes enabled, not show.
    view.refresh_if_visibility_changed()
    assert view.inspector.status(ids[1], view._visible) == "hidden"
    assert not view.layers["option"].children
    quote.enabled = True
    view._clear(view.inspector.binding)
    assert view.inspector.pin is None and not view.layers["option"].children
    _click(view, "option", "late_candles:1", 0)
    late_id = _view(snapshot, "option", "late_candles:1")["record_ids"][0]
    assert view.inspector.pin == late_id
    assert view.late_layers["option"].ignore_fit and len(view.late_layers["option"].children) == 2
    view._toggle_late(view.inspector.binding, "option", False)
    assert view.inspector.status(late_id, view._visible) == "hidden"
    assert not view.late_layers["option"].children and not view.layers["option"].children
    assert all(not option.get_time_series(series).show for series in option.time_series_ids
               if series.startswith("late_candles"))
    view._toggle_late(view.inspector.binding, "option", True)
    assert view.inspector.status(late_id, view._visible) == "visible"
    _click(view, "spy", "candles", 0)
    assert view.inspector.pin == _view(snapshot, "spy", "candles")["record_ids"][0]


def test_missing_primary_and_atomic_replacement_and_stale_callback():
    context = dcg.Context()
    snapshot = make_snapshot(window_ids=["missing_early"])
    view = build_view(context, snapshot)
    assert "candles" not in view.charts["option"].time_series_ids
    assert "late_candles" in view.charts["option"].time_series_ids
    assert "option_early_id: absent" in view.detail_text.value
    old_model, old_root, old_binding = view.inspector, view.root, view.inspector.binding
    bad = deepcopy(snapshot)
    bad["version"] = -1
    with pytest.raises(ValueError):
        view.replace(bad)
    assert view.inspector is old_model and view.root is old_root
    assert view.inspector.selected_window == "missing_early"
    replacement = make_snapshot(dataset_generation=2, window_ids=["both"])
    view.replace(replacement)
    assert view.inspector.binding.dataset_generation == 2
    assert not old_model.current(old_binding)
    new_selection = view.inspector.selected_window
    view._datum(old_binding, "option", SimpleNamespace(series_id="candles", index=0))
    assert view.inspector.pin is None and view.inspector.selected_window == new_selection
    _click(view, "option", "candles", 0)
    assert view.inspector.pin == _view(replacement, "option", "candles")["record_ids"][0]


def test_chart_restore_invalidates_research_binding():
    view = build_view(dcg.Context(), make_snapshot(window_ids=["both"]))
    binding = view.inspector.binding
    _click(view, "option", "candles", 0)
    chart = view.charts["option"]
    chart.restore_chart_state(chart.capture_chart_state())
    assert not view.inspector.current(binding)
    assert "invalidated" in view.detail_text.value
    assert all(not layer.children for layer in (*view.layers.values(), *view.late_layers.values()))
    view._datum(binding, "spy", SimpleNamespace(series_id="candles", index=0))
    assert view.inspector.pin is None


@pytest.mark.skipif(os.environ.get("NOTEBOOK_CHART_RENDER_TESTS") != "1", reason="requires a local native display")
def test_rendered_candle_and_quote_clicks_resolve_exact_chart_ids():
    context = dcg.Context()
    snapshot = make_snapshot(window_ids=["both"])
    view = build_view(context, snapshot)
    context.viewport.initialize(visible=False, width=1400, height=900)
    try:
        def frame():
            context.viewport.render_frame()
            context.queue.submit(lambda: None).result(timeout=3)

        def click(x, y):
            context.inject_mouse_pos(x, y)
            frame()
            frame()
            context.inject_mouse_down(dcg.MouseButton.LEFT)
            frame()
            context.inject_mouse_up(dcg.MouseButton.LEFT)
            frame()
            frame()

        for _ in range(4):
            frame()
        for role, series_id in (("option", "late_candles"), ("option", "candles"),
                                ("spy", "late_candles"), ("spy", "candles")):
            chart = view.charts[role]
            series = chart.get_time_series(series_id)
            target = next(item for item in series.children if isinstance(item, dcg.DrawInvisibleButton))
            x, y = target.state.pos_to_viewport
            width, height = target.state.rect_size
            assert width > 0 and height > 0
            # The primary overlaps the late body and the legend at the left;
            # its right edge hits only the intended primary candle.
            px = x + (width - min(3, width / 3) if series_id == "candles" else width / 2)
            click(px, y + height / 2)
            assert view.inspector.pin == _view(snapshot, role, series_id)["record_ids"][0]
        quote = view.charts["option"].get_time_series("quotes")
        target = next(item for item in quote.children
                      if isinstance(item, dcg.DrawInvisibleButton) and item.user_data == 2)
        x, y = target.state.pos_to_viewport
        width, height = target.state.rect_size
        assert width > 0 and height > 0
        # Nearby equal-time observations have overlapping eight-pixel hit boxes.
        click(x + width - 1, y + height / 2)
        assert view.inspector.pin == _view(snapshot, "option", "quotes")["record_ids"][2]
        spy_quote = view.charts["spy"].get_time_series("quotes")
        target = next(item for item in spy_quote.children
                      if isinstance(item, dcg.DrawInvisibleButton) and item.user_data == 1)
        x, y = target.state.pos_to_viewport
        width, height = target.state.rect_size
        assert width > 0 and height > 0
        click(x + width / 2, y + height / 2)
        assert view.inspector.pin == _view(snapshot, "spy", "quotes")["record_ids"][1]
    finally:
        context.viewport.destroy()


@pytest.mark.skipif(os.environ.get("NOTEBOOK_CHART_RENDER_TESTS") != "1", reason="requires a local native display")
def test_rendered_controls_select_cases_exact_ids_hidden_and_clear():
    context = dcg.Context()
    snapshot = make_snapshot()
    view = build_view(context, snapshot)
    context.viewport.initialize(visible=False, width=1400, height=900)
    try:
        def frame():
            view.refresh_if_visibility_changed()
            context.viewport.render_frame()
            context.queue.submit(lambda: None).result(timeout=3)

        def click(x, y):
            context.inject_mouse_pos(x, y)
            frame()
            frame()
            context.inject_mouse_down(dcg.MouseButton.LEFT)
            frame()
            context.inject_mouse_up(dcg.MouseButton.LEFT)
            frame()
            frame()

        def click_item(item):
            x, y = item.state.pos_to_viewport
            width, height = item.state.rect_size
            assert width > 0 and height > 0
            click(x + min(60, width / 2), y + height / 2)

        def select(combo, index, bottom=False):
            x, y = combo.state.pos_to_viewport
            _, height = combo.state.rect_size
            click(x + 100, y + height / 2)
            context.inject_mouse_pos(x + 100, y + height + 15)
            frame()
            # The dropdown displays eight rows; wheel to its known end before
            # choosing either the first or the last eight entries.
            context.inject_mouse_wheel(0, -1000 if bottom else 1000)
            frame()
            frame()
            click(x + 60, y + height + 14 + 28 * index)

        for _ in range(5):
            frame()
        chart = view.charts["option"]
        axes = (chart.X1.min, chart.X1.max, chart.Y1.min, chart.Y1.max)
        windows = snapshot["windows"]
        assert len(windows) == 16
        expected_classes = {"both": "both", "neither": "neither", "spy_only": "spy_only",
                            "option_only": "option_only", "volume_only": "neither", "repeated": "neither"}
        for i, window in enumerate(windows):
            select(view.window_selector, i % 8, bottom=i >= 8)
            assert view.inspector.selected_window == window["window_id"]
            assert f"WINDOW {window['window_id']}" in view.detail_text.value
            assert f'"class": "{window["close_changes"]["class"]}"' in view.detail_text.value
            if window["window_id"] in expected_classes:
                assert f'"class": "{expected_classes[window["window_id"]]}"' in view.detail_text.value
            for role in ("option_early_id", "option_late_id", "spy_early_id", "spy_late_id"):
                assert f"{role}: {window[role] or 'absent'}" in view.detail_text.value
            if window["window_id"] == "both":
                for text in ('"close": 2.71', '"close": 2.69', '"close": 759.6301',
                             '"close": 759.66', '"direction": "toward"'):
                    assert text in view.detail_text.value
            if window["window_id"] == "neither":
                assert '"bid": 0.0' in view.detail_text.value
            if window["window_id"] == "spy_only":
                assert '"bid": 2.8' in view.detail_text.value and '"ask": 2.7' in view.detail_text.value
            if window["window_id"] == "option_only":
                assert '"bid": null' in view.detail_text.value
            if window["window_id"] == "above_15":
                assert "incompatible" in view.detail_text.value.lower()
            if window["window_id"] == "invalid_latest":
                assert "unrendered:" in view.detail_text.value and "unresolved:" in view.detail_text.value
            assert axes == (chart.X1.min, chart.X1.max, chart.Y1.min, chart.Y1.max)

        # First two option quotes have coincident receipt timestamps and values.
        rows = snapshot["records"]
        assert rows[0]["receipt_time_utc"] == rows[1]["receipt_time_utc"]
        assert rows[0]["values"] == rows[1]["values"]
        for index in (0, 1):
            select(view.record_selector, index)
            assert view.inspector.pin == rows[index]["record_id"]
            assert rows[index]["record_id"] in view.detail_text.value
            assert view.layers["option"].children

        controls = view.window_selector.parent.children
        layout = next(item for item in controls if isinstance(item, dcg.HorizontalLayout))
        checkbox = next(item for item in layout.children if getattr(item, "label", "") == "OPTION late revisions")
        click_item(checkbox)
        assert not checkbox.value
        select(view.record_selector, 6)
        late_id = rows[6]["record_id"]
        assert view.inspector.pin == late_id
        assert view.inspector.status(late_id, view._visible) == "hidden"
        assert f"{late_id} - hidden" in view.detail_text.value
        assert not view.layers["option"].children and not view.late_layers["option"].children
        assert axes == (chart.X1.min, chart.X1.max, chart.Y1.min, chart.Y1.max)

        clear = next(item for item in controls if getattr(item, "label", "") == "Clear pin")
        click_item(clear)
        assert view.inspector.pin is None and view.inspector.selected_window is None
        assert "No pin" in view.detail_text.value
        assert not view.layers["option"].children
        assert not checkbox.value
        # The deliberately unresolved ID is the last entry in the exact-ID list.
        select(view.record_selector, 7, bottom=True)
        unresolved = "external:missing-synthetic-input"
        assert view.inspector.pin == unresolved
        assert f"{unresolved} - unresolved:" in view.detail_text.value
        click_item(clear)
        assert view.inspector.pin is None and "No pin" in view.detail_text.value
    finally:
        context.viewport.destroy()
