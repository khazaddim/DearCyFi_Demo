# DearCyFi_Demo

## Quotes & Greeks (Synthetic)

Open **Quotes & Greeks (Synthetic)** for option quotes and the selected metric.
**Quotes: Details** contains the underlying/candle pane, matched difference,
and exact-record inspector. Select **Quote controls...** on either tab to open
the separate controls window; it stays open beside the charts and contains
fixture, playback, presentation and color controls. Close its title-bar X to
hide it without resetting anything; select **Quote controls...** again to
reopen it. Leaving the quotes group hides the controls window. The workspace is offline and starts paused,
with six reproducible observations. The panes share X only; metric Y scales
are independent. Switching between the two chart tabs keeps playback and selection;
leaving the quotes group pauses playback. The fixture is not market data,
an execution record, a pricing model or a claim about broker assumptions.
The floating collapsed-time diagnostic overlay is visible only on **Collapsed
Time Chart** and is click-through, so it does not block chart interaction.

- Choose a scenario, contract, seed, metric (Delta, IV, Vega, Gamma, Theta or
  Rho), native/matched time basis and a frozen comparison profile. The V2
  visual fixture starts with markers, weighted midpoint, pair links, quantiles
  and numerical detail on; violins, Greek candles and dotted guides start off.
  Choose **Greek candle sensitivity** for explicit missing endpoint/midpoint
  examples. Its candle inputs are labeled hypothetical, not a pricing model.
- Bid legs face up, ask legs face down; the smaller filled diamond is the
  arithmetic midpoint. The larger hollow diamond is opposite-side displayed
  size weighting, not traded volume. A quote's spread is instantaneous; short
  bracket legs do not encode duration.
- Estimate squares and reference circles remain at their own timestamps.
  Solid links show only supplied selected pairs (including deliberately
  non-nearest pairs); dotted guides are chronological and distinct. The
  supplied skewed violin shows Q01–Q99 plotted probability support, not hard
  bounds; thin/thick spines identify 90%/50%, and the contrasting widest tick
  is Q50. The preferred estimate need not equal Q50.
- The **Violin**, **Quantiles** and **Greek candle** controls are independently
  selectable and grouped with their own role colors. Greek candles show
  host-supplied Greek values at underlying open/high/low/close; they do not
  imply uncertainty, an interpolation, or a continuous Greek trajectory. The
  preferred midpoint-based estimate is a square, while the supplied Greek
  candle midpoint is a larger filled diamond (drawn behind a coincident square).
  Candle bodies are hollow with gold outlines and wicks matching the violin and
  quantiles by default; their colors remain independently editable. A missing
  midpoint stays absent. The put-delta fixture deliberately makes
  Greek-at-underlying-high numerically lower than Greek-at-underlying-low;
  labels preserve those roles. At close-up, labels include the Greek value and
  units, underlying price when supplied, candle interval and midpoint basis.
- Use **Play/Pause**, **Step**, and **Reset fixture** for deterministic receipt
  playback. Leaving the quotes group pauses it; switching between the two
  quotes chart tabs does not. The initial view shows all six batches; **Play**
  from the end restarts at boundary 0, **Step** adds one batch, and **Reset
  fixture** clears back to boundary 0. Existing demo tabs have separate state.
- Click an estimate to pin exact option/underlying/candle/reference IDs.
  **Reveal inputs** explicitly navigates to resolvable visible inputs; **Clear
  pin** removes selection. Hidden, unavailable or unmatched inputs are not
  substituted. Presentation controls do not regenerate records or clear pins.
  The clicked record has a bright, smaller circle; its stored inputs have
  larger, muted circles. Clicking a source quote pins only that quote and
  replaces the previous analytic pin; clicking an estimate pins it and
  highlights its stored quote inputs. The latest click always owns the pin.
- Change quote/analytics glyph weights independently (0.10–0.45), quote label
  gap (0–30 px), markers, overlays, details and RGB/alpha per role. Zoom
  above 70 px/second to see native numerical detail. **Reset view** explicitly
  restores the linked X and metric Y ranges without regenerating records.
- Save/open a single chart through its context menu. The fixture rebinds exact
  record maps only when order and identity match; an incompatible restore is
  explicitly unresolved. The snapshot does not store research lineage.

## Datum Inspector Walkthrough

1. Open the **Datum Inspector** section in the left control pane. It starts
   with a prompt to click a candle, quote or analytics point. The inspector
   separates identity, raw values and record metadata into labeled sections.
2. Click a candle body/wick: inspect its registration ID, input index, UTC
   and POSIX source time, rendered X, raw OHLCV, toy symbol, and candle index
   label. Click a weekly marker (or an observation with markers off in a
   host) to inspect the scalar and demo-owned dataset/seed/UTC row metadata.
3. Hover, drag, or click empty space: the latest valid inspection stays.
   Reload candles or weekly data, or select **Remove Weekly Series**, and
   verify the previous inspection is marked stale when its series changed.
4. Save and reopen a chart through its context menu. The inspector clears on
   successful restore; a later click shows the restored event, and reports
   absent metadata explicitly when the demo no longer knows its provenance.

The inspector is a read-only, provider-neutral demo widget, not a provider.
It never accesses drawing children or requires an external data source.
The custom DearCyGui build renders these sections with its native Markdown
widget (compiled MD4C; no Python Markdown dependency). Older builds fall back
to plain text with the same headings.

## Chart Snapshot Walkthrough

1. On the DearCyFi tab, load candles and bars, add two SMAs and a box, then
   collapse time and zoom. Hide one series by clicking its legend entry.
2. Start the synthetic stream. Right-click the plot, choose **Save Chart...**,
   enter a local path, and save. Saving does not stop the stream. Repeat with
   the same path and cancel at the overwrite prompt to keep the first file.
3. Right-click and choose **Open Chart...**. Try a missing file and verify the
   error allows a retry and the stream continues. Choose the saved file and
   cancel at the replacement prompt; the chart and stream should be unchanged.
4. Open the saved file and confirm replacement. The stream stops, the saved
   view returns, and the restored boxes and SMA controls are usable. The series
   hidden in step 1 is visible again and can still be toggled from the legend.
   Check the original-time tab: Open did not replace that plot.
5. Toggle collapse off, try the remaining right-click controls, and reload
   candles or econometric data explicitly to resume normal provider workflows.

The JSON contains the saved observations. Use synthetic data for files you
intend to share, or verify your data-sharing rights first.
A GUI App for testing and showcasing DearCyFi

This demo requires the custom DearCyGui build that provides
`dcg.PlotColorBars`. Candle volume is direction-colored and normalized to a
stable bottom-anchored fraction of plot height. The **Bar Length Mode** control
switches the sample horizontal overlay between data and normalized lengths.
Horizontal sizing is intentionally approximate until volume-weighted price
sampling is implemented.

## Econometric Collapse Scenario

Run `DearCyFi_Demo.py`. The initial chart loads hourly candles as the
`"candles"` collapse source and a deterministic 52-observation weekly liquidity
line as the `"toy-econometric"` follower. The Econometric Data panel can reload
the weekly series with a chosen observation count and seed. Collapse and gap
controls are owned by the chart's native plot context menu.

Right-click a candle or liquidity legend entry to see that series' label and
unique item ID immediately. Select **Identify this series** to show the
originating plot, label, and ID in that menu and the Status Text panel. The
original-time candle legend has the same probe.

Candles use the price scale on `Y1`. The weekly line and its markers use the
enabled, independently fitted `Y3` scale labeled "Econometric Value". Optional
date-label diagnostics retain their existing `Y2` reservation.

Right-click the chart and use **Collapse Time** to project both series through
the candle-derived map. **Vectorized Collapse** is selected by default; clearing
it makes the next collapse use the scalar method. Hover a weekly marker to inspect
its original source date and value. Uncheck **Collapse Time** to restore real
coordinates without reloading or discarding streamed data. The current view is
not automatically fitted, so pan or fit the chart if restored data moves outside
the visible range.

## Synthetic Candle Streaming Walkthrough

1. Load a candle dataset with at least two observations, then note the displayed
   candle interval. The stream uses a seeded, repeatable synthetic generator
   and does not connect to a provider.
2. Set **Synthetic stream update period** to a short delay and start the stream.
   The latest candle is revised several times before a new candle is appended.
   The original-time comparison plot receives the same OHLCV observations.
3. Toggle **Gap next appended candle** before the next append to add a 2.5
   interval gap. Collapse time before or after streaming to inspect the new
   source-map tail and the weekly econometric follower. Also try `previous` /
   `next` follower behavior by changing its registration policy in the demo
   source.
4. Click **Restore Time** and verify that the source timestamps, streamed
   candles, and both plots remain synchronized. Start and stop repeatedly, then
   reload candles or select a different toy symbol while streaming; the producer
   must stop before the replacement data is loaded.

The stream never auto-fits or scrolls either chart. Its status control reports
running, stopped, and mutation-error states. A failed chart update stops the
producer rather than skipping the event.

## Candle Indicator Walkthrough

1. Open **Candle Indicators** in the left panel. SMA is selected by default;
   choose a period and `Open`, `High`, `Low`, or `Close`, then select **Add**.
   Choose a line color with the color editor; each added indicator keeps its
   own color.
   Repeat to add another independent instance, including matching parameters.
   The legend entry appears immediately, but the SMA has no values until it
   has a full period of candle observations.
2. Right-click an indicator legend entry. Use **Edit indicator** to open a
   prefilled popup, change the period, OHLC field, or line color, and select
   **Apply**.
   Invalid Apply values remain in the popup and report an error. **Cancel**
   leaves the instance unchanged.
3. Start synthetic streaming, or toggle **Gap next appended candle**, while
   indicator popups and legend menus are open. Revisions and appends keep the
   indicator values synchronized; gap timestamps do not create extra SMA
   observations.
4. Collapse time and restore time while indicators remain present. An indicator
   follows the active collapse map and tooltip dates remain original candle
   timestamps. Reload candles or change the toy symbol to recalculate indicators
   from replacement data.
5. Select **Remove indicator** from the legend menu to unregister, delete, and
   clean up only that instance. The original-time comparison plot never gains
   indicator items.
