"""Provider-neutral read-only inspection of chart datum click events."""

from datetime import datetime, timezone

import dearcygui as dcg

from dearcyfi import CandleDatum, DatumClickEvent


class DatumInspector(dcg.ChildWindow):
    """Present an event and an optional record resolved by the demo host."""

    def __init__(self, context, **kwargs):
        super().__init__(context, **kwargs)
        self.event = None
        self.record = None
        self.stale = False
        with self:
            self.message = dcg.Text(context, value="Click a candle or toy liquidity point to inspect it.", wrap=280)
            self.identity = dcg.Text(context, value="", wrap=280)
            self.values = dcg.Text(context, value="", wrap=280)
            self.metadata = dcg.Text(context, value="", wrap=280)

    @staticmethod
    def _utc(timestamp):
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")

    def show_event(self, event: DatumClickEvent, record=None) -> None:
        self.event = event
        self.record = record
        self.stale = False
        self.message.value = "Latest datum click"
        self.identity.value = (
            f"Series: {event.series_id}\nInput index: {event.index}\n"
            f"Source (UTC): {self._utc(event.source_timestamp)}\n"
            f"Source (POSIX seconds): {event.source_timestamp}\nRendered X: {event.plot_x}"
        )
        if isinstance(event.datum, CandleDatum):
            datum = event.datum
            volume = "absent" if datum.volume is None else str(datum.volume)
            self.values.value = (
                f"Open: {datum.open}\nHigh: {datum.high}\nLow: {datum.low}\n"
                f"Close: {datum.close}\nVolume: {volume}"
            )
        else:
            self.values.value = f"Value: {event.datum.value}"
        self.metadata.value = (
            "Record metadata absent for this series/index."
            if record is None else
            "\n".join(f"{key}: {value}" for key, value in record.items())
        )

    def clear(self, series_id=None, *, reason="Data changed") -> None:
        if series_id is not None and (self.event is None or self.event.series_id != series_id):
            return
        if self.event is None:
            self.message.value = "Click a candle or toy liquidity point to inspect it."
            return
        self.stale = True
        self.message.value = f"Stale inspection: {reason}. Click a current datum to refresh."

    def clear_all(self, *, reason="Chart restored") -> None:
        self.event = None
        self.record = None
        self.stale = False
        self.message.value = f"{reason}. Click a candle or toy liquidity point to inspect it."
        self.identity.value = ""
        self.values.value = ""
        self.metadata.value = ""
