# DearCyFi_Demo

## Notebook-launched quote and candle viewer

This standalone synthetic study is separate from the desktop **Quotes & Greeks
(Synthetic)** tab. Jupyter prepares a bounded immutable JSON snapshot; a local
native window runs in a separate process, leaving the kernel responsive. There
are no market services, credentials, pricing engines or private data. A remote
kernel cannot open a native window on the browser's machine. The synthetic
quote reference and broker-style/calculated-style analytics are illustrative,
not ground truth, a real broker output, a model solve or trading approval.

### Local Windows setup

Use a local 64-bit Windows Python environment and select that environment's
Jupyter kernel. The notebook requires the current DearCyFi checkout and a
**compatible custom DearCyGui build**, including `PlotColorBars`; the desktop
`requirements.txt` pins stock `dearcygui==0.1.7`, which does not supply the
required APIs. Do not install that requirements file for this notebook.

#### Existing `.venv-dcg` environment

If the checkout's `.venv-dcg` already contains the custom DearCyGui build and
editable DearCyFi checkout, register it for the notebook from the checkout root:

```powershell
$Py = (Resolve-Path .\.venv-dcg\Scripts\python.exe).Path
& $Py -m pip install -r .\examples\DearCyFi_Demo\requirements-notebook.txt
$env:DEAR_CYFI_DEMO = (Resolve-Path .\examples\DearCyFi_Demo).Path
& $Py -c "import os, pathlib, site; pathlib.Path(site.getsitepackages()[0], 'dearcyfi_demo.pth').write_text(os.environ['DEAR_CYFI_DEMO'] + '\n', encoding='utf-8')"
& $Py -m ipykernel install --user --name dearcyfi-venv-dcg --display-name "DearCyFi (.venv-dcg)"
& $Py -m jupyter lab
```

Open `examples/DearCyFi_Demo/notebooks/linked_quote_candle_smoke.ipynb`,
select **DearCyFi (.venv-dcg)**, and run the cells in order. An already-running
notebook must switch or restart its kernel; changing notebook metadata does not
switch an active kernel. The first cell prints the executable and checks for
`PlotColorBars`. The native child uses that same interpreter.

#### Alternative isolated environment

The notebook and rendered viewer were tested on Windows x64 with CPython 3.11.9,
this DearCyFi 0.1.0 checkout, NumPy 2.4.2, JupyterLab 4.7.0, ipywidgets 8.1.9,
and the custom `dearcygui-0.1.8+multicontroller.1-cp311-cp311-win_amd64.whl`.
The tested wheel's SHA-256 is
`e30fc4ecd9b71bc22d3320c750737e2d86d4f8e415acb7be35bad4081bb17f90`.
The wheel was available locally; a permanent public download or reproducible
source revision for this exact build has not been established. A related
[Windows wheel artifact](https://github.com/khazaddim/DearCyGui/actions/runs/46067354364/artifacts/15231823486)
is available from a public CI run, but requires GitHub sign-in, expires on
2027-02-25, and has not been verified against the tested wheel. Compare its hash
before using it, or obtain the matching wheel from its maintainer. The branch
[`integrate/replay-upstream-2026-06-20`](https://github.com/khazaddim/DearCyGui/tree/integrate/replay-upstream-2026-06-20)
is a possible source lead, not a tested build recipe.

From the DearCyFi checkout root, set `$Wheel` to the verified local wheel path
before running these commands. This avoids silently installing stock DearCyGui:

```powershell
py -3.11 -m venv .venv-notebook
$Py = (Resolve-Path .\.venv-notebook\Scripts\python.exe).Path
$Wheel = 'C:\path\to\dearcygui-0.1.8+multicontroller.1-cp311-cp311-win_amd64.whl'
Get-FileHash -Algorithm SHA256 $Wheel
& $Py -m pip install $Wheel
& $Py -m pip install numpy pandas pillow pytz requests
& $Py -m pip install --no-deps -e .
& $Py -m pip install -r .\examples\DearCyFi_Demo\requirements-notebook.txt
# Add this demo checkout to the kernel environment, not the current directory.
$env:DEAR_CYFI_DEMO = (Resolve-Path .\examples\DearCyFi_Demo).Path
& $Py -c "import os, pathlib, site; pathlib.Path(site.getsitepackages()[0], 'dearcyfi_demo.pth').write_text(os.environ['DEAR_CYFI_DEMO'] + '\n', encoding='utf-8')"
& $Py -m ipykernel install --user --name dearcyfi-notebook-demo --display-name "DearCyFi notebook demo"
& $Py -m jupyter lab
```

Open `examples/DearCyFi_Demo/notebooks/linked_quote_candle_smoke.ipynb`,
select **DearCyFi notebook demo** instead of the notebook's default kernel, and
run the cells in order. The `.pth` registration lets the selected kernel import
this demo checkout even when
Jupyter starts in a different working directory; move the checkout only after
updating the registration. The notebook prints the executable, installed
versions and public API checks. Missing or incompatible components need to be
corrected in the *selected kernel*, then the kernel restarted. A successful
headless construction is not evidence that a native viewport can render.
Jupyter and ipywidgets are optional and are not imported by the existing
standalone desktop application.

### Walkthrough and replay

1. Select fixture windows and an output directory, export a snapshot, then run
   the viewport-free construction cell. Export uses a new exclusive filename;
   previous JSON files are retained. The format is application data, not a
   DearCyFi Save Chart document. Limits are 8 MiB, 10,000 records and 256
   windows, for one synthetic option/run and underlying.
2. Launch from the widget and observe **starting** then **running** only after
   a rendered frame. PID, snapshot, log, exit code and failure details appear
   in status. Run another cell while the native window is open. A second Launch
   will not start another child. Re-exporting does not change an active child;
   stop it before launching the new snapshot. The notebook also shows the same
   controller calls without widgets.
3. In the native viewer select windows and exact record IDs, including
   coincident or unrenderable rows. The comparison uses supplied local receipt
   pairing, not provider simultaneity: option receipt is strictly before the
   boundary and at most two seconds old, with SPY at or before that receipt
   and within two seconds. Candles span `[boundary - 60s, boundary)`; a late
   revision must arrive at least 15 seconds after the boundary and pass the
   other displayed study eligibility checks. A latest invalid revision is not
   replaced with an older one. Eligibility is not provider-certified finality.
   Inspect neither/SPY-only/option-only/both close changes, volume-only and
   repeated rows, missing early rows, invalid/latest and timing cases, and
   the supplied synthetic analytics/absence reasons. IDs, not matching chart
   coordinates, are the source of inspection identity. Public chart composition
   can mark visible mapped inputs without affecting fits or clicks, but a
   glyph cannot distinguish perfectly coincident IDs or decorate hidden or
   unrenderable rows. Use the exact-ID list for those records; selection does
   not reveal a hidden series or substitute a neighbor. The public `set_data`
   API rejects empty primary candle arrays, so an all-missing early layer is
   unregistered and explicitly absent; the late layer remains available. The
   public `set_candle_layer` API does not expose a body-width setting. Sparse
   late candles are registered individually and marked by rings; use the
   inspector's exact interval rather than interpreting glyph width as duration.
4. Close the window normally, relaunch, press Stop and run the cleanup cell;
   rerunning the controls cell also disposes the previous controller. Stop is
   asynchronous, and on Windows termination is forceful rather than a promise
   of GUI cleanup. If the kernel dies, it cannot guarantee child cleanup: use
   the last displayed PID and Windows Task Manager (or `Stop-Process -Id <PID>`)
   to close an orphan. Logs and exported JSON remain for diagnosis/replay.

A snapshot can be replayed independently with the same environment, using
absolute paths. The child writes its readiness artifact after the first frame:

```powershell
$Demo = (Resolve-Path .\examples\DearCyFi_Demo).Path
$Snapshot = (Resolve-Path .\path\to\exported-snapshot.json).Path
$Ready = Join-Path $env:TEMP ("dearcyfi-ready-" + [guid]::NewGuid().ToString() + ".json")
& $Py (Join-Path $Demo 'notebook_chart_demo\child_chart.py') --snapshot $Snapshot --ready-file $Ready --token ([guid]::NewGuid().ToString())
Remove-Item $Ready -ErrorAction SilentlyContinue
```

For acceptance, perform the walkthrough in an actual local Windows Jupyter
session from a different working directory and a checkout path containing
spaces. Verify the rendered window, responsive kernel, all fixture selections,
exact-ID pins/Clear and hidden-source behavior without axis movement, normal
close/relaunch/Stop/rerun/cleanup, retained replay, and the unchanged desktop
demo. Headless checks and helper children alone do not satisfy this acceptance.

## Quotes & Greeks (Synthetic)

Open **Quotes & Greeks (Synthetic)** for option quotes and the selected metric.
**Quotes: Details** contains the underlying/candle pane, selected-pair difference,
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
  Rho), and a frozen comparison profile. Every series retains its own original
  event coordinates in synthetic elapsed seconds; missing events stay absent
  and receipts are shown separately. No Native/Matched mode or uniform timestamp
  remapping is available. Host comparison boundaries do not move observations,
  and broker valuation times remain unknown. The V2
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
  linked difference pane shows supplied comparison results without moving
  either endpoint. The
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
