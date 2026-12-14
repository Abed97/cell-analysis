# Mitosight

A Mac app for PIP-FUCCI time-lapse experiments from the Incucyte (it was called PIP-FUCCI until
version 0.1.7 and CycleTrack until 0.1.14). It segments nuclei, tracks them through divisions, calls G1 / S / G2-M from the
red and green reporters, measures confluence and colonies, and produces population, single-cell
and publication-ready results. Everything runs on the Mac: no account, no sign-in, no internet
needed (except to download updates and, if chosen, the optional AI add-ons and drug data), and images
never leave the computer.

## Install

1. Download the DMG for your Mac (Apple menu > About This Mac shows *Apple M…* or *Intel*):
   - Apple silicon: [Mitosight-AppleSilicon.dmg](https://github.com/Abed97/cell-analysis/releases/latest/download/Mitosight-AppleSilicon.dmg)
   - Intel: [Mitosight-Intel.dmg](https://github.com/Abed97/cell-analysis/releases/latest/download/Mitosight-Intel.dmg)
2. Open it and drag **Mitosight** onto **Applications**.
3. First time only: double-click Mitosight and click **Done** on the warning. Then open
   **System Settings › Privacy & Security**, scroll down, click **Open Anyway**, and confirm.
   The DMG includes a one-page guide, *How to open Mitosight the first time.pdf*.

Copies installed under an old name keep updating themselves and show the new name and icon in the
window, menu bar, Dock and notifications. From 0.1.16 the copy in Applications (or wherever it was
installed) also gets the new icon the first time it opens, the same way as pasting an icon in
Finder's Get Info; it keeps its old name until it is renamed in Finder (safe) or the new DMG is
installed over it. Internally the app bundle, update files and
`~/Library/Application Support/PIP-FUCCI` keep the old name so those copies keep updating.

The app isn't registered with Apple (that needs a paid developer account), which is why macOS asks
once. Needs macOS 12 or later.

### Updates

The current version and update status are always shown at the top right of the window. New
versions download in the background (the app checks when it opens and every 15 minutes). When
one is ready, a blue **Update now** button appears there: the window stays open, shows
"Updating…" for a few seconds, and comes back on the same experiment and screen, running the new
version. The button is disabled while an analysis is running.

The settings (gear icon, top right) has **Check for updates automatically** and **Install
updates automatically** (both on by default). With automatic installs on, the app switches to a
downloaded version the next time it opens, or after a minute without use when no analysis is
running. **Check now** looks for a new version immediately. The same window sets how many
processor cores the analysis uses (Auto = all but one, about 0.3 GB each with 3 GB kept free for
macOS and other apps, so an 8 GB Mac uses 7 of its 8 cores; Settings shows the number).

No password, no "Open Anyway" again: the copy in Applications is never touched. New versions
live in `~/Library/Application Support/PIP-FUCCI/versions/`; the installed app hands over to the
newest one at launch, and **Update now** starts the new version in the background and moves the
window to it. A version that fails to start twice is skipped automatically. Results are never
affected; they live next to the images.

## Using it

1. **Experiment** – open the Incucyte export folder (or try the demo data). Check the channels,
   enter frame interval and pixel size, assign wells to conditions on the plate map, then
   **Run analysis**. Frames are processed in parallel on several cores.
2. **Segment & gate** – step through each field frame by frame (buttons, frame number, or the
   arrow keys; Shift + arrow jumps five frames, Space plays). Layers: background removed,
   nucleus outlines coloured by phase, **colourless cells** (dashed grey circles, on by default),
   **cell numbers** (the track number of every cell), and the confluence area. *Nuclei here*
   counts green or red nuclei; *Colourless* counts cells whose nucleus was green or red earlier and
   has gone dark, while phase contrast still shows the cell (click the number to make the circles
   blink; click a circle to see how long ago it lost its colour and which phase it was in, and
   remove it if nothing is there). Cells that never had a coloured nucleus are only in confluence.
   Click a cell to select it and follow it through the movie, then open it
   in Single cells or in its family tree. Outlines can be thin, medium or thick (medium by
   default, with a thin dark edge so they show on any colour); exported images follow the choice.
   **Phase gates**: *Clusters* (the default for new experiments) or *Lines* (see below).
3. **Population** – phase fractions over time (G1, S, G2/M and Colourless), cell number and
   confluence (mean ± SEM across wells), and red-vs-green plots at selected timepoints.
4. **Single cells** – track heatmap, per-cell image montage and traces, phase durations, a
   **family tree** of each cell's lineage (parent to daughters, coloured by phase), and a dot plot
   of durations by condition. Tracks can be excluded or marked as reviewed. **Export…** above the
   montage saves it for a paper (PNG, TIFF at 300 dpi, or SVG with real text; 2×, 4× or 8× camera
   pixels, repeated, never smoothed): 4 to 24 time points, the rows you tick (mCherry-Geminin,
   PIP-mVenus, phase, merge), with the time above and the phase call below each column, a title
   and a scale bar, into `figures/Images/`. **Save** on the traces saves a white,
   publication version (the time range you are zoomed to) with the phase shading and a strip of
   the frame-by-frame call, Colourless included.
5. **Figures** – publication-style figures on a white background: cell-cycle composition over
   time per condition, time spent in each phase (box plots with every cell), and phase fractions
   over time. Choose order, colour and dashed lines per condition; **Save** writes them to
   `PIP-FUCCI results/figures/` as SVG plus the pictures chosen next to *Export all*: **PNG**,
   **TIFF** (LZW, what most journals ask for) or **Both**, at 300 dpi on a white background. The
   choice is remembered and also applies to the traces on Single cells. **Add analysed experiment…** brings other analysed folders into
   the Figures and Population pages; conditions with the same name are pooled, wells stay the
   replicates.
6. **Drug ideas** – drugs that could stop her cells, or stop them in G1, S or G2/M. Pick the cell
   line (2,105 lines from DepMap; type to search) and the goal, then the sources, each with a short
   explanation on the page:
   - *Measured: PRISM screen* (always on): how many cells of that line were left after 5 days at
     2.5 µM of each of 4,518 drugs, against untreated (PRISM Repurposing 19Q4, 578 cancer lines),
     with the mechanism, target, clinical phase and the phase the drug is known to stop cells in.
     Downloaded once (about 43 MB). Viability at one dose, not the cell cycle itself.
   - *Predicted: CellGemma* (add-on, 9.5 GB, needs 16 GB of memory, so the Mac mini): Google
     DeepMind's cell model (cellgemma-e4b, run with llama.cpp on the Mac's graphics chip) predicts how
     the line's genes respond to each drug, from the line's RNA-seq in DepMap; the app scores the
     standard S and G2/M gene programs (Tirosh et al. 2016) and says which way each drug pushes the
     cycle. Slow: about 5–10 minutes per drug on the Mac mini, so the top 10 take an hour or two.
     Lines PRISM did not measure (HeLa, for example) get predictions for drugs known to act in the
     chosen phase. Rough: the baseline is bulk RNA-seq, and in testing paclitaxel came out towards
     G2/M as expected but palbociclib and hydroxyurea showed little change.
   - *Predicted: Arc State* (add-on, 4.4 GB): Arc Institute's virtual cell model simulates about
     380 drugs (the Tahoe-100M screen) on single-cell RNA-seq of her own untreated cells (an
     `.h5ad` file with gene symbols). SE-600M embeds up to 64 of her cells, ST-SE-Tahoe moves them as
     each drug would, and SE-600M's gene decoder reads the S and G2/M genes back out (on Tahoe cells
     the decoded programs follow the measured ones: r = 0.85 for S, 0.95 for G2/M).
     Exploratory: in a check on 48 untreated cells each of two lines from its own training screen, the
     direction it gave for CDK4/6 inhibitors and antimitotics was not consistent. About 10–20 minutes
     per run.
   **Export CSV** saves the table, with sources, to `PIP-FUCCI results/Drug ideas/`.

**Graphs are interactive** (Population, Single cells, Figures): hover for values, drag across a
time range to zoom (pinch zooms too, a sideways swipe pans), double-click or *Reset zoom* to go
back. On the Population page all charts zoom together and clicking a condition in the legend hides
or shows it. On box and dot plots, hover a box for median, quartiles and n; click a dot to open
that cell in Single cells.

**Leaving out blurry images:** in Segment & gate, *Use in results* → *Not this image* leaves out
just the image on screen (that field at that time point; the key **X** does the same while stepping
through frames), *Not this field* leaves out the field at every time point, *Not well B2* the whole
well. On the plate map, *Exclude wells (blurry)* does whole wells. Nothing is re-analysed: left-out
images become gaps (or, if a well has other fields at that time, the count is scaled to the fields
that remain) in every chart, figure and Prism table, and are marked `excluded` in the per-cell and
per-track tables.

**Statistics on the box plots** (Figures page: *Time spent in each phase*, and *Colonies over
time* as box plots). *Compare* sets what counts as one sample. *Automatic* takes independent
experiments (biological replicates, from Compare experiments) when every condition has at least
3, else wells (technical replicates) when every condition has at least 3 (wells with at least 5
complete phases; for colonies, at least 3 colonies), else every cell, image or colony (labelled
descriptive, because cells from one well are not independent). Tests, as in Prism: experiments or
wells, one-way ANOVA with Tukey's (all pairs) or Dunnett's (each vs a control) multiple
comparisons, Welch's t test for two conditions; experiments that all contain every condition,
repeated-measures ANOVA (Greenhouse-Geisser) with Holm-adjusted paired t tests, or a paired t
test; every cell, Kruskal-Wallis with Dunn's multiple comparisons (Holm), or Mann-Whitney.
Summaries: median duration per well or experiment, mean colonies per image, median colony area;
the well or experiment medians are drawn as diamonds. Brackets show stars or p values (*Hide
ns*); on the colony box plots every time point gets its own brackets (each time point is tested
separately). Under each figure:
the test, the comparisons with differences and 95% CIs, a methods paragraph to copy, and *Save
table (CSV)*; *Export all* saves the tables with the figures. Only phases seen from start to end
are included; how many were cut off by the start or end of the movie is shown, because long
phases are cut off more often.

**Colourless cells (no reporter or in transition)** (Figures): the composition of all cells, as in
*Cell-cycle composition of all cells over time*, with the colourless cells split in two. A cell
counts as having **no reporter** when it and its whole family (mother, daughters and so on) are
colourless for at least the share of the time set in the figure's header (90% by default), and the
family is followed for at least the hours set there (12 h by default). Every other colourless
cell is **in transition**: it shows the reporter at another time or in a relative (just after
division, at the G1/S switch, or too dim to call for a while), since the reporter is inherited.
Shorter wholly colourless stretches count as transitions, because they look the same. The two
parts add up to Colourless; both are in the Prism tables and the summary, and the per-cell table
has a `no_reporter` column.

**Time in each phase with the cut-off cells (Kaplan–Meier)** (Figures, under the duration box
plots): the box plots use only phases seen from start to end, and long phases are cut off by the
end of the movie (or the cell is lost) more often, so their medians lean short, most for the
conditions with the longest phases. This figure uses every phase whose start was seen; one still
going when the movie ended counts as "at least this long" (a tick on the curve). Curves show the
share of cells still in the phase against hours since it began, with 95% bands (Greenwood, log-log),
per phase and condition; the median is where a curve crosses 50% (with its 95% CI, or "not
reached"). Conditions are compared with the log-rank test and pairwise log-rank tests (Holm; each
vs the control when one is chosen). Every cell counts here (descriptive: cells of one well are not
independent). A table, the methods text and *Save table (CSV)* (curves, numbers at risk, medians,
tests) are under the figure; *Export all* saves the table too. The estimates and tests give the
same numbers as the lifelines package. On the 3-condition test data, the slowest condition's median
G1 was 19.5 h with the cut-off cells against 11.5 h from complete phases only.

**G1 arrest** (Figures › *Cells in G1 arrest*): the percent of cells that stay in G1 for at least
the time set in the figure's header (22 h by default). A cell seen in G1 that long counts as
arrested, also when its G1 began before the movie or was still going at the end; a cell whose
whole G1 was seen and was shorter counts as not arrested; cells whose G1 was cut off (or that were
lost) sooner cannot be judged and are left out, and their number is shown. Bars: percent of all
judged cells with its Wilson 95% CI, or with wells/experiments as the unit, the mean of their
percentages ± SEM with each as a diamond. Statistics use the same *Compare* choice: experiments or
wells as above (ANOVA on the percentages), every cell: chi-square test with Holm-adjusted Fisher's
exact tests (Fisher's exact test for two conditions), differences in percentage points with
Newcombe 95% CIs.

**Analysing on another Mac (e.g. a Mac mini) through OneDrive:** both Macs sync the same OneDrive
folder and the experiments live inside it. In Settings › *Analyse on another Mac*, choose that
folder on both Macs. On the Mac mini turn on *Run analyses sent from my other Macs* (it then stays
awake while Mitosight is open, also with the screen locked; set the folder to *Always Keep on This
Device* in Finder and, in System Settings › Energy, *Prevent automatic sleeping when the display is
off*; *Open Mitosight when this Mac starts* adds it to Login Items). On the MacBook set *Run
analyses on* to the Mac mini: *Run analysis*, *Apply to all images* and debris re-measuring of
experiments in that folder are then sent to the Mac mini, the MacBook shows its progress, and the
results (written into the experiment folder) appear on both Macs. The MacBook can be closed or
quit meanwhile; opening the experiment again picks the progress up. Requests, progress and each
Mac's "I'm here" note are small files in "Mitosight jobs" inside the shared folder, each written by
one Mac only so OneDrive never has to merge two versions. Experiments outside the shared folder are
analysed on the Mac they are opened on.

The Macs meet in a folder “Mitosight jobs” at the top of the OneDrive (or other cloud folder in
~/Library/CloudStorage) that the shared folder is in, whichever folder inside it each Mac was
pointed at; experiments anywhere in that OneDrive can be sent. Each Mac checks in there every 30 s
while it listens, and says goodbye when its setting is turned off.

**When nothing happens.** A request that the other Mac has not started within 2 minutes is
stopped (and cancelled, so it never starts later behind her back). The window then says why, in
words: no other Mac has checked in; it stopped checking in (asleep, Mitosight closed, OneDrive
paused); it is not listening; it has an older Mitosight; it has a folder problem (for example macOS
not letting Mitosight use the OneDrive folder, with what to do); OneDrive has not brought the
request over; or it is busy. Buttons: *Analyse on this Mac instead*, *Try again*, *Copy diagnostics*
and *Email diagnostics to Abed*. If a started analysis goes silent for 2 minutes the window stops
waiting but leaves it running there (opening the experiment again picks up the results). On the Mac
that analyses, Settings › Analyse on another Mac says whether it is listening, when it last checked
in, or why not. The diagnostics (also in Settings, on both Macs) are a text report: the likely
cause, both Macs' names, versions, settings and last check-ins, what each can see and write in the
shared folder, the queue's files, and the end of the log; *Email* opens a message with it and saves
it on the Desktop. Before this, a failed job also froze the progress display (the window took the
failure for a dropped connection); failures now show at once.

**Images only in the cloud.** OneDrive keeps files "online-only" until they are opened, and macOS
gives up on a slow download with "Operation timed out", which used to stop an analysis halfway.
Before an analysis (and new confluence masks, and measuring), the images that are only in the cloud
are now downloaded first, four at a time with progress (*Downloading the images onto this Mac*), and
every read of an image retries for about a minute while OneDrive catches up. To avoid the wait, in
Finder right-click the experiment folder › *Always Keep on This Device*.

Each Mac is told apart by its hardware (its hardware UUID) and shown by its model and chip, from
System Information: "Mac mini (M4)", "MacBook Air (M1)". Earlier versions used the name in System
Settings, so two Macs with the same name (one set up from the other) each took the other's requests
for its own and the analysis stayed at 0%. The request lists the experiment's images; the Mac mini
waits until every one has arrived through OneDrive at full size, then downloads the ones that are
only in the cloud, with progress (*Waiting for the images…*, *Downloading the images onto Mac mini…*),
so it never analyses half-synced folders. While a request waits, the MacBook says why: OneDrive has
not brought it over yet, the Mac mini is busy with something else, or it has not been seen. A Mac
mini on an older Mitosight is flagged (open Mitosight on it and click Update). The Mac mini no
longer follows the MacBook's request itself when the experiment is open on it (that kept it busy
waiting for itself).

**Exporting annotated images for a paper or talk:** in Segment & gate, *Export image* saves the
image on screen with the layers that are on (nucleus outlines coloured by phase, cell numbers,
confluence area) plus time, scale bar, a label and an optional phase legend, drawn from the full
camera image (not a screenshot). PNG for slides, TIFF for journals (both at 1×, 2× or 4× the camera
pixels; pixels are repeated, never smoothed, and annotations are drawn at that size; 300 dpi),
or SVG for Illustrator/Inkscape/Affinity (the image embedded unchanged, every outline, number and
label a separate vector layer). *Several* time points export one image each and can also be
joined into one strip; *Follow the selected cell* crops a square around a cell and then its
daughters, for a filmstrip of one cycle. Files go to the experiment folder, Figures › Images.

**Checks** (Segment & gate, right column):
- **Blurry images.** Every image gets a sharpness score from its phase contrast (fine detail
  relative to brightness), measured during the analysis; an image under 60% (adjustable) of the
  median sharpness of the five images on either side of it in the same field is suggested. They
  are listed (click one to look at it) and marked in amber on the time bar; *Leave out* (or *Leave
  all out*) excludes them as *Not this image* does, *Fine* stops the suggestion. Experiments
  analysed before have a *Check the images* button that scores them once. On a demo with five
  images blurred on purpose, all five were found and nothing else.
- **Suggested removals, learned from yours.** After 8 removals by hand, a small model (logistic
  regression on each object's size, red and green brightness, how concentrated the brightness is,
  and over its track how long it is followed, how far and how straight it moves, how much its size
  changes, how many phases it goes through and how often it is colourless; with the squares of
  these, removed and kept objects weighted equally) suggests more objects like the ones removed. It
  is tested by leaving whole tracks out in turn: the card says how many of her removals it found
  among objects it had not seen, and what share of the other objects it flagged. Suggestions are
  pink dashed circles; *Review next* jumps to each (at the image where it looks most like debris),
  where *Remove in every image* or *Not debris* (which it learns from too) decide; *Remove the n
  here* and *Remove all* (click twice) take them out at once; the threshold is adjustable. On a
  demo with debris specks, taught 20 of 40 debris tracks, it found 14 of the 20 others and
  suggested no real cell.

**Speed.** Graphs and statistics are kept once computed, under a fingerprint of the results,
settings and flags of every experiment shown, so going back to a page costs nothing and two
requests for the same answer share one computation. When nothing else is going on, the app
computes in the background what Figures, Single cells and the checks will ask for. The duration
tables come from one vectorised pass over all phase segments, and Tukey's critical value is
worked out once per number of groups and degrees of freedom (the same numbers as scipy). Figures
draws as soon as its data are in and fills in the statistics after; on the 3-condition test data it
opens in about 0.4 s (about 4 s before).

**Removing objects by hand:** in Segment & gate, click something that was counted wrongly
(debris, a bright spot, a double count). *Remove here* (or the **Delete** key) leaves that nucleus
out of the counts in this image; *Remove in every image* leaves out its whole track. With
*Confluence area* on, clicking a blue area offers *Don't count* (this image, or every image of the
field for debris that stays in place), which takes it out of confluence and colonies. Removed
objects get an orange cross and outline; *Removed by hand in this field* lists them, each with a
button to count it again. Removals are stored by position, so they survive re-tracking and
re-running the analysis, and the export README lists them.

**Axes** on every figure can be set by hand (from, to, tick step; empty = automatic), saved with
the experiment and used by *Export all*. **Figures** can be zoomed with − / + or a pinch (scroll to move around), and the time axis of
time-course figures narrowed by dragging across a range. The red-vs-green figure takes the time
points you type (up to 8; the Population page uses the same ones). *Cell-cycle composition of all
cells* is the stacked version for every cell in the images at each time point; *Cell-cycle
composition over time* follows only the founder cells and their daughters.

**Export all graphs & figures** (Figures page or the Export card) writes every figure as SVG plus
PNG, TIFF or both (300 dpi) into one dated folder in `PIP-FUCCI results/figures/`: composition, phase durations, phase
fractions (followed cells and all cells), growth and confluence, colonies (lines and box plots) and
red-vs-green plots.

**Confluence and colonies** come from a phase-contrast mask of every cell, coloured or not. Each
image is compared with its own empty background (local texture of the log image, so brightness and
exposure changes between images don't matter); an image with no background left uses the field's
first image. In Segment & gate, *Confluence mask* has **Sensitivity**, **Join gaps up to** (µm) and
**Grow / shrink edge** (µm); the overlay follows them at once, and **Apply to all images** redraws
every mask (nuclei and tracks are kept, no re-analysis).
Objects smaller than *Smallest object counted* (step 2, default 50 µm²) are debris: drawn with an
orange outline and left out. Touching cells form one colony; the Population and Figures pages
plot colony number per image and average colony area over time, as lines (mean ± SEM across
wells) or as box plots at regular time points (colonies per image, and the area of every colony,
optionally on a log scale). Changing the debris size only
re-measures from the saved masks (seconds), it doesn't re-run the analysis.

**While it runs** the top bar and the Dock icon show the progress, the Mac doesn't nap or sleep, and
a notification plus a Dock bounce say when it's done (turn off in Settings). Frames are processed
on several cores (per-nucleus measurements use the nucleus pixels only, about a third faster per
image than before v0.1.14); if one worker process dies (for example memory runs out), its frames are retried
with fewer workers instead of stopping.

Everything is saved automatically (settings, plate map, gates, track flags, results) in
`PIP-FUCCI results` next to the images; the top bar shows when it was last saved.

**Export all tables** writes Prism tables (one column per well, grouped by condition), a
per-cell-per-frame table, a per-track table with durations and censoring, the numbers behind the
figures, and a JSON record of every setting and software version, into
`PIP-FUCCI results/exports/` next to the images.

### Western blots (Tools › Western blots)

Western blot experiments with replicates, independent of Incucyte experiments. Each **experiment** (kept in
`~/Documents/Mitosight western blots/<name>/`, with copies of its images, so the originals are never
changed) has these tabs:

- **Overview & checklist** – the lanes (number, names, the lane set to 1.0, usually the control), the
  proteins (one is the loading control: β-actin, GAPDH, tubulin, total protein…), the replicates (three
  by default) and the measurement settings; and a **checklist** of everything still missing: per
  replicate and protein the chemiluminescence image, the colorimetric (ladder) image and the box around
  the bands, and the kDa marks on the blots chosen for the final figure. Click any item to go there.
- **Replicate 1, 2, 3…** – every protein added anywhere gets a place in every replicate for its
  **chemiluminescence** image (measured; the 16-bit TIFF from the imager) and its **colorimetric** image
  (the white-light image of the same membrane, showing the prestained ladder). Draw a box around the row
  of bands; it is cut into lanes centred on the bands, and each lane can be made wider or narrower by
  dragging its edge. Switch between chemiluminescence, colorimetric and an overlay, straighten a tilted
  blot, and click the ladder bands to mark their molecular weights (values fill in from the chosen ladder:
  Bio-Rad Precision Plus, Thermo PageRuler, Spectra, LI-COR Chameleon, Novex Sharp, or typed). Each
  replicate shows its graphs: every protein divided by the loading control in the same lane, relative
  to the reference lane.
- **Final figure** – choose which replicate's blot each protein shows (and its contrast, one linear
  setting for the whole strip). The figure has the blot strips with lane names on top, protein names on
  the left and kDa marks on the right (the strip reaches the nearest ladder band if none is inside the
  box), and a bar graph per protein: mean ± SD or SEM of all replicates, a dot per replicate, and
  optionally a one-sample t-test of log2(relative intensity) against 0 per lane (* p < 0.05, ** < 0.01,
  *** < 0.001). Saved at 300 or 600 dpi as PNG or TIFF and as SVG (editable in Illustrator, PowerPoint,
  Word), sized for a journal page (the graphs wrap to stay within two columns, 183 mm; the page shows the
  printed size, with 7–9 pt text at 100%), with a suggested legend and a table of the averages; **Save as
  CSV** writes every replicate and the averages. **Uncropped blots** makes the supplementary sheet most
  journals ask for: every replicate's whole chemiluminescence image with the same contrast as the figure,
  a red box around the part in the figure, a dashed box around the bands measured, lane numbers and kDa.

Band volumes are measured as ImageJ's gel analyser does: each lane's summed intensity above a straight
baseline drawn under the band between the empty membrane above and below it (or the median of the box's
edges, or no background for images the imager already corrected). Dark bands on a light background are
detected and inverted. Saturated bands, bands cut by the box, JPEG or 8-bit images and very uneven
loading are flagged. **Try an example experiment** makes three replicates of p21, cyclin B1 and β-actin
with known amounts. On test blots with known amounts the relative values come out within 2% (16-bit
TIFF, also tilted and straightened) and 10% (8-bit JPEG). Analyses made with version 0.1.34 (one blot at
a time, saved next to the image) are still on disk but are not shown in the new page.

**Best files:** for each protein, the original 16-bit TIFF from the imager, exported without contrast or
brightness changes (Bio-Rad Image Lab: File › Export › Export for Analysis; LI-COR, iBright and others:
the 16-bit TIFF), from the longest exposure in which no band is saturated, and the colorimetric image of
the same membrane. Not JPEGs, screenshots or pictures pasted into PowerPoint; Bio-Rad `.scn` files must be
exported to TIFF first.

### Optional AI methods

Experiment › **Analysis methods** has a choice for three steps, each with a one-line explanation:
nuclei (Built-in or **Cellpose-SAM**), cells in phase contrast (Built-in confluence or
**Cellpose-SAM**, which outlines every cell, so confluence comes from real cells and cells with no
colour at all are counted), and tracking (Built-in or **Trackastra**, where a division counts only
when the PIP-FUCCI colours agree). Built-in stays the default. The AI choices use the **Image AI
add-on** (Cellpose-SAM and Trackastra, about 2.5 GB, installed from the app into its own folder with
its own Python, downloaded once). It runs on the Mac's graphics chip and times Cellpose-SAM when it
is installed, so the cards show the real speed per image on that Mac; expect a big plate to take a
night. Outlines are kept in `PIP-FUCCI results/ai/`, so a stopped run picks up where it was and
re-running with the same settings does not redo them. On a demo movie (GitHub's Apple silicon Macs):
Cellpose-SAM found 100% of nuclei with no false ones (built-in 97.6% and 98.6%) and more divisions.
Add-ons can be removed in Settings. Intel Macs don't support them.

### Expected export format

Single-channel TIFF or PNG images, one per channel per timepoint per well and field, named the
Incucyte way: `Prefix_B2_1_02d04h30m.tif` (or `.png`) or `Prefix_B2_1_2026y11m19d_14h30m.tif`.
The channel can be in a folder name (`Phase/`, `Green/`, `Red/`) or in the prefix; the app
groups the files and lets you confirm which group is which channel.

Raw 16-bit TIFFs (unscaled) are best. PNGs work too: 16-bit PNGs are read exactly, and 8-bit
display PNGs (phase in grey, each fluorescence channel tinted in its colour) are read as one
channel each, from the brightest of red, green and blue, so a green image keeps its full range.
The app says when the images are 8-bit, and warns only when one picture mixes several channels
(a merged export). If the same image is there as both TIFF and PNG, the TIFF is used.

## How the analysis works

- **Settings are inputs, not constants.** Frame interval, pixel size, nucleus diameter, max speed
  and max gap are entered per experiment; search radius, gap frames, smoothing window and the
  daughter search radius are derived from them, so 30-min and 60-min data use the same code.
- **Background**: green autofluorescence and uneven medium are removed with a top-hat filter
  (grey opening with a disk wider than any nucleus), so broad haze goes and cells stay.
- **Confluence** is the area covered by all cells in phase contrast, whatever their colour.
- **Segmentation** on the combined red + green image after background subtraction. The threshold
  comes from the background noise rather than Otsu so dim cells at G1/S and S/G2 are kept;
  touching nuclei are split by watershed seeded from each channel separately.
- **Tracking** by optimal frame-to-frame assignment (distance plus a colour-change penalty),
  gap closing, and division detection that uses PIP-FUCCI logic: the parent is red (G2/M) the
  frame before, the daughters' red drops and they look alike. Both daughters are tracked; doubtful
  parent assignments are flagged for review rather than forced. Cells with neither reporter on
  (just after division, early G1) are followed on phase contrast for up to a set time and shown
  as "Colourless", so tracks are not broken there. From where its colour ends (or back from where
  it starts), each cell is followed image by image by its look in phase contrast (the patch around
  it, matched within the distance a cell moves); two images in a row without a good match, or no
  cell in phase contrast, end the stretch, as does the edge of the image. Every filled-in position
  is then checked: it is dropped where a detected nucleus covers more than a fifth of it (a
  colourless cell cannot be where a green or red nucleus is), and where two fall on one spot only
  the one whose track was coloured most recently is kept. Filled-in positions are measured like
  nuclei (mean of the background-subtracted images in a nucleus-sized disc), and only those the
  gates read as Dim are shown and counted as colourless. On synthetic data: with no colourless phase
  at all (as in PIP-FUCCI), 0 dashed circles (87 with the first method); with colourless stretches,
  74% of circles on a truly colourless cell (55% with the first method). Results tracked with an
  earlier method show *Better colourless-cell recognition* with **Update tracking**, which keeps
  segmentation, gates, plate map and removals.
- **Phase calls**: raw calls, then smoothing per track that enforces G1 → S → G2/M, so cells
  don't flicker between phases. Raw calls come from **clusters** (machine learning, the default
  for new experiments) or the two gate **lines**. Clusters: a Gaussian mixture model (MAP-EM, in
  numpy) with four groups, G1, S, G2/M and dim, fitted to up to 40,000 nuclei of the whole experiment
  on √green vs √red. The groups start from the gate quadrants and a weak prior keeps them there when
  a group is small (few G2/M cells); the dim group is tied to "both reporters off" (green as low as
  in S cells, red as low as in G1 cells), because a free dim group grows into a catch-all between
  the others. A fit with groups in the wrong place is rejected and the lines are used (the scatter
  says so). Each nucleus gets its most likely group; the track smoothing uses the groups'
  probabilities (flattened, so it can still overrule a noisy frame). The fit is saved with the
  settings, re-fitted after each new analysis, and *Fit again* re-fits on demand. On the synthetic
  demo with known phases, clusters called 94.8% of phases right after smoothing against 91.3% for
  the lines, and no coloured cell was called colourless (1.9% with lines). Experiments analysed
  before keep their lines until switched.
- **Censoring**: phases that start before the movie, end after it, or touch the field edge are
  left out of durations. Every duration carries ± one frame interval. Statistics belong at the
  well / biological-replicate level; single-cell distributions are descriptive.
- **Reproducibility**: settings, gates, intensity scales and software versions are saved with
  every run and every export.

On synthetic test movies with known ground truth (`tests/`), nuclei are found with about 98%
recall and precision, frame-to-frame links are about 97% correct, and smoothed phase calls about
94% correct. Real data will differ: validate on 50–100 hand-annotated cells before trusting
the numbers.

## Publishing a new version

Push to `main`. GitHub Actions (`.github/workflows/build-mac.yml`) runs the tests, builds the app
for Apple silicon and Intel on GitHub's Macs, signs it ad hoc, self-tests the built app and the
update handover, and publishes a release numbered `<major>.<minor>.<build>` (for example
`0.1.14`). Open apps show the **Update now** banner within about 30 minutes. Pushes that
only change `.md` files don't make a release. The 10 newest releases are kept.

To start a new series (for example 0.2.x), change `__version__` in `pipfucci/__init__.py`.

## Running from source

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .            # add [cellpose] for the optional Cellpose segmentation
python -m pipfucci          # opens the app window (use --browser for a browser tab)
python -m pytest tests      # tests on synthetic data with ground truth
```
