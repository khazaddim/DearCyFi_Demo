"""Exact-ID inspection for the immutable notebook chart handoff.

A binding describes one published view, not a timestamp matching scheme.  The
host captures it in every callback so queued work from an old view is harmless.
"""

from copy import deepcopy
from dataclasses import dataclass
import json
from uuid import uuid4

if __package__:
    from .snapshot import validate_snapshot
else:  # Running the sibling child_chart.py directly.
    from snapshot import validate_snapshot


@dataclass(frozen=True)
class Binding:
    dataset_id: str
    dataset_generation: int
    view_token: str


class ResearchInspector:
    """Resolve plot indices and comparison roles against a single snapshot."""

    def __init__(self, snapshot):
        # Do not let caller mutations change the identity/order behind a binding.
        self.snapshot = deepcopy(validate_snapshot(snapshot))
        self.binding = Binding(self.snapshot["dataset_id"], self.snapshot["dataset_generation"], uuid4().hex)
        self.records = {row["record_id"]: row for row in self.snapshot["records"]}
        self.calculations = {row["calculation_id"]: row for row in self.snapshot["analytics"]}
        self.windows = {row["window_id"]: row for row in self.snapshot["windows"]}
        self.maps = {}
        self.locations = {}
        self.omitted = {}
        for view in self.snapshot["series_views"]:
            for row in view.get("omitted", []):
                self.omitted.setdefault(row["record_id"], []).append(row["reason"])
            role = view["chart_role"]
            if role == "analytics":
                ids = view["record_ids"]
                # Empty traces are not clickable and need no chart registration.
                if not ids:
                    continue
                role = self.calculations[ids[0]]["kind"]
            key = (role, view["series_id"])
            if key in self.maps:
                raise ValueError(f"duplicate chart series: {key}")
            ids = tuple(view["record_ids"])
            self.maps[key] = ids
            for index, record_id in enumerate(ids):
                self.locations.setdefault(record_id, []).append((role, view["series_id"], index))
        self.unresolved = {item["id"]: item["reason"] for window in self.windows.values()
                           for item in window.get("unresolved_inputs", [])}
        self.pin = None
        self.selected_window = None
        self.valid = True

    def current(self, binding):
        return self.valid and binding == self.binding

    def resolve(self, binding, chart_role, series_id, index):
        """Return the exact ID, or None for stale/unmapped/out-of-range work."""
        if not self.current(binding) or not isinstance(index, int) or isinstance(index, bool) or index < 0:
            return None
        rows = self.maps.get((chart_role, series_id), ())
        return rows[index] if index < len(rows) else None

    def select_datum(self, binding, chart_role, series_id, index):
        record_id = self.resolve(binding, chart_role, series_id, index)
        if record_id is None:
            return False
        self.pin = record_id
        self.selected_window = None
        return True

    def select_record(self, binding, record_id):
        if not self.current(binding) or (record_id not in self.records and record_id not in self.calculations
                                         and record_id not in self.unresolved):
            return False
        self.pin = record_id
        self.selected_window = None
        return True

    def select_window(self, binding, window_id):
        if not self.current(binding) or window_id not in self.windows:
            return False
        self.pin = None
        self.selected_window = window_id
        return True

    def clear(self):
        self.pin = None
        self.selected_window = None

    def invalidate(self):
        self.clear()
        self.valid = False

    def selected_ids(self):
        if not self.valid:
            return ()
        if self.pin is not None:
            calc = self.calculations.get(self.pin)
            return tuple(dict.fromkeys([self.pin, *(calc.get("input_ids", ()) if calc else ())]))
        if self.selected_window is None:
            return ()
        window = self.windows[self.selected_window]
        ids = [window.get(key) for key in ("option_quote_id", "spy_quote_id", "option_early_id",
                                           "option_late_id", "spy_early_id", "spy_late_id")]
        for calc_id in window.get("analytics_ids", []):
            ids.append(calc_id)
            calc = self.calculations.get(calc_id)
            if calc:
                ids.extend(calc.get("input_ids", ()))
        ids.extend(item["id"] for item in window.get("unresolved_inputs", []))
        return tuple(dict.fromkeys(record_id for record_id in ids if record_id is not None))

    def status(self, record_id, visible=lambda role, series: True):
        if record_id is None:
            return "unavailable (no input supplied)"
        if record_id not in self.records and record_id not in self.calculations:
            return "unresolved: " + self.unresolved.get(record_id, "unknown ID")
        locations = self.locations.get(record_id, ())
        if locations:
            return "visible" if any(visible(role, series) for role, series, _ in locations) else "hidden"
        reasons = self.omitted.get(record_id)
        return "unrendered: " + ("; ".join(reasons) if reasons else "not in a plotted series")

    def describe(self, visible=lambda role, series: True):
        if not self.valid:
            return "Research bindings invalidated by chart restore. Reopen the snapshot to inspect exact inputs."
        if self.pin is None and self.selected_window is None:
            return "No pin. Select a comparison window, record ID, or click a chart datum."
        lines = ["Synthetic diagnostics only; not empirical validation, broker output, or trading approval.",
                 "Quote coordinates use local receipt time, not provider simultaneity.",
                 "Late eligibility is a study rule, not provider-certified finality."]
        if self.selected_window is not None:
            window = self.windows[self.selected_window]
            lines.extend((f"WINDOW {self.selected_window}",
                          f"Boundary UTC: {window['boundary_utc']}",
                          f"Pairing: {window['matching_policy']}",
                          f"Receipt skew seconds: {window['quote_skew_seconds']}",
                          f"Close changes: {json.dumps(window['close_changes'], ensure_ascii=False)}"))
            for role in ("option_quote_id", "spy_quote_id", "option_early_id", "option_late_id", "spy_early_id", "spy_late_id"):
                record_id = window.get(role)
                eligibility = window["eligibility"].get(role.removesuffix("_id"))
                suffix = f"; eligibility: {eligibility}" if eligibility is not None else ""
                lines.append(f"{role}: {record_id if record_id is not None else 'absent'} - {self.status(record_id, visible)}{suffix}")
            for calc_id in window.get("analytics_ids", []):
                calc = self.calculations.get(calc_id)
                if calc and calc.get("diagnostic") is not None:
                    lines.append(f"Synthetic diagnostic {calc_id}: {json.dumps(calc['diagnostic'], ensure_ascii=False)}")
            lines.extend(("Full comparison:", json.dumps(window, indent=2, ensure_ascii=False)))
        else:
            lines.append(f"PIN {self.pin}")
        for record_id in self.selected_ids():
            row = self.records.get(record_id, self.calculations.get(record_id))
            lines.append(f"\n{record_id} - {self.status(record_id, visible)}")
            if row is not None:
                lines.append(json.dumps(row, indent=2, ensure_ascii=False))
        return "\n".join(lines)
