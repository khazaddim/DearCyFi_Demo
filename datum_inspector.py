"""Provider-neutral read-only inspection of chart datum click events."""

from datetime import datetime, timezone

import dearcygui as dcg

from dearcyfi import CandleDatum, DatumClickEvent, PointDatum, QuoteDatum


def _literal(value):
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = " / ".join(text.split("\n"))
    for character in ("\\", "`", "*", "_", "[", "]", "<", ">", "#"):
        text = text.replace(character, "\\" + character)
    return text


class DatumInspector(dcg.ChildWindow):
    """Present an event and an optional record resolved by the demo host."""

    def __init__(self, context, **kwargs):
        super().__init__(context, **kwargs)
        self.event = None
        self.record = None
        self.stale = False
        self._markdown = getattr(dcg, "MarkDownText", None)
        with self:
            self.message = dcg.Text(context, value="Click a candle, quote or analytics point to inspect it.", wrap=280)
            self.identity = self._section(context)
            self.identity_separator = dcg.Separator(context, show=False)
            self.values = self._section(context)
            self.values_separator = dcg.Separator(context, show=False)
            self.metadata = self._section(context)

    def _section(self, context):
        if self._markdown is not None:
            return self._markdown(context, value="", width="fillx",
                                  heading_scales=[1.4, 1.3, 1.15, 1.1, 1.05, 1.0])
        return dcg.Text(context, value="", wrap=280)

    def _section_text(self, title, lines):
        if not lines:
            return ""
        heading = f"### {title}" if self._markdown is not None else title.upper()
        separator = "  \n" if self._markdown is not None else "\n"
        return heading + "\n\n" + separator.join(lines)

    @staticmethod
    def _utc(timestamp):
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")

    def show_event(self, event: DatumClickEvent, record=None) -> None:
        self.event = event
        self.record = record
        self.stale = False
        self.message.value = "Latest datum click"
        self.identity.value = self._section_text("Identity", [
            f"Series: {_literal(event.series_id)}",
            f"Input index: {event.index}",
            f"Source (UTC): {self._utc(event.source_timestamp)}",
            f"Source (POSIX seconds): {event.source_timestamp}",
            f"Rendered X: {event.plot_x}",
        ])
        if isinstance(event.datum, CandleDatum):
            datum = event.datum
            volume = "absent" if datum.volume is None else str(datum.volume)
            values = [f"Open: {datum.open}", f"High: {datum.high}", f"Low: {datum.low}",
                      f"Close: {datum.close}", f"Volume: {volume}"]
        elif isinstance(event.datum, QuoteDatum):
            datum = event.datum
            values = [f"Bid: {'absent' if datum.bid is None else datum.bid}",
                      f"Ask: {'absent' if datum.ask is None else datum.ask}",
                      f"Midpoint: {'absent' if datum.midpoint is None else datum.midpoint}"]
        elif isinstance(event.datum, PointDatum):
            values = [f"Value: {event.datum.value}"]
        else:
            raise TypeError(f"Unsupported datum payload: {type(event.datum).__name__}")
        self.values.value = self._section_text("Values", values)
        metadata = (["Record metadata absent for this series/index."] if record is None else
                    [f"{_literal(key)}: {_literal(value)}" for key, value in record.items()])
        self.metadata.value = self._section_text("Record metadata", metadata)
        self.identity_separator.show = self.values_separator.show = True

    def clear(self, series_id=None, *, reason="Data changed") -> None:
        if series_id is not None and (self.event is None or self.event.series_id != series_id):
            return
        if self.event is None:
            self.message.value = "Click a candle, quote or analytics point to inspect it."
            return
        self.stale = True
        self.message.value = f"Stale inspection: {reason}. Click a current datum to refresh."

    def clear_all(self, *, reason="Chart restored") -> None:
        self.event = None
        self.record = None
        self.stale = False
        self.message.value = f"{reason}. Click a candle, quote or analytics point to inspect it."
        self.identity.value = ""
        self.values.value = ""
        self.metadata.value = ""
        self.identity_separator.show = self.values_separator.show = False
