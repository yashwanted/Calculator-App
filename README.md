# Calculator

[![Tests](https://github.com/yashwanted/Calculator-App/actions/workflows/tests.yml/badge.svg)](https://github.com/yashwanted/Calculator-App/actions/workflows/tests.yml)

A polished desktop calculator for macOS, built with Python and PySide6 (Qt):
standard and scientific modes, unit and currency conversion, and a searchable
history.

<p>
  <img src="docs/screenshot-light.png" alt="Standard mode in the light theme, with the history panel open" width="49%">
  <img src="docs/screenshot-dark.png" alt="Scientific mode in the dark theme, with the history panel open" width="49%">
</p>
<p>
  <img src="docs/screenshot-convert.png" alt="Convert mode in the light theme, converting miles to kilometres" width="32%">
  <img src="docs/screenshot-convert-dark.png" alt="Convert mode in the dark theme, converting Celsius to Fahrenheit" width="32%">
  <img src="docs/screenshot-settings.png" alt="The Settings window" width="34%">
</p>

Arithmetic uses exact decimals, so `0.1 + 0.2` is `0.3` and `sin(30°)` is exactly
`0.5`. Input is handled by a purpose-built parser and never passed to `eval` or
`exec`.

- **Three modes**, switched from the toolbar or with `Cmd+1`, `Cmd+2`, `Cmd+3`:
  - **Standard:** precedence, parentheses, percent, square root, square,
    reciprocal, memory and repeat-equals.
  - **Scientific:** sin, cos, tan and their inverses in degrees or radians, log,
    ln, powers, roots, factorial, π and e.
  - **Convert:** 13 kinds of unit, from length and temperature to data and fuel
    economy, plus currency.
- **Two-line display:** the full expression above a large value. Long numbers
  shrink to fit, and only very large or very small ones switch to scientific
  notation.
- **The answer as you type:** while a calculation is being typed, what `=`
  would give shows in grey under the display. Settings can turn it off.
- **History:** a side panel that persists between launches, grouped by day.
  Search it, pin what matters, reuse a result or a whole calculation, and
  export it as a spreadsheet or text file.
- **Undo and redo** for everything you type, and for clearing history.
- **Settings:** number format (`1,234.5`, `1.234,5`, `1 234,5` or `1234.5`),
  decimal places, angle unit, Always on Top and more, under **Calculator >
  Settings** (`Cmd+,`).
- **Themes:** light and dark, following the macOS setting or chosen manually.
- **Keyboard first:** every button has a key, and the matching on-screen button
  lights up when you press it.
- **Friendly errors:** messages like "Can't divide by zero" and "Not defined"
  clear on the next keypress.
- **Accessible:** VoiceOver reads every control by name, speaks results as they
  appear, and can read your history. Reduce Motion and Increase Contrast in
  System Settings are respected.
- **Private:** nothing about you or your calculations ever leaves your Mac. See
  [Internet use](#internet-use).

## Download

**[Download Calculator for Mac](https://github.com/yashwanted/Calculator-App/releases/latest/download/Calculator.dmg)**
(about 18 MB)

Requires a Mac with Apple Silicon (M1 or later) and macOS 26 or newer. It won't
run on Intel Macs.

1. Open `Calculator.dmg` and drag **Calculator** onto **Applications**.
2. Double-click Calculator in Applications. macOS will show a security warning
   the first time, because this free app isn't signed with a paid Apple Developer
   account. Follow the steps below to open it.
3. Click **Done** in the warning.
4. Open **System Settings > Privacy & Security** and scroll down to **Security**.
5. Click **Open Anyway** beside the Calculator message, then confirm with your
   password or Touch ID.

You only need to do this once. macOS has its own Calculator, so if Finder won't
let you drag this one into Applications, keep the disk image open and run this in
Terminal instead:

```bash
ditto /Volumes/Calculator/Calculator.app /Applications/Calculator.app
```

Spotlight will then list two apps called Calculator; this one has the coral icon.

## Set up and run

To run from source, you need macOS and Python 3.10 or newer.

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python3 main.py
```

## Build the app

To build a double-clickable `Calculator.app` and a `Calculator.dmg` to share:

```bash
./build_app.sh
```

This sets up what it needs, draws the icon, builds with PyInstaller, signs the
app ad-hoc, runs a self-test inside the finished app, and creates the disk image.
The results are `dist/Calculator.app`, about 63 MB, and `dist/Calculator.dmg`,
about 18 MB. The app only runs on Macs with the same processor type as the one
that built it, and the macOS version it needs depends on the Python used to build
it. With Homebrew's Python that's macOS 26, set by `LSMinimumSystemVersion` in
`Calculator.spec`.

### Publish a download

The disk image goes on a GitHub Release rather than in the repository. Create a
release named after the version, such as `v1.1.0`, paste
`packaging/release_notes.md` as its description, and attach `dist/Calculator.dmg`.
Keep that file name, because the download link above always fetches
`Calculator.dmg` from the latest release.

### Install it in Applications

macOS has its own Calculator in `/System/Applications`, and Finder shows that one
in the Applications folder too. Your copy can sit beside it, but use Terminal to
install it, because Finder may object to the matching name:

```bash
ditto dist/Calculator.app /Applications/Calculator.app
```

Spotlight will then list two apps called Calculator; yours has the coral icon.

To install a newer build, remove the old copy first:

```bash
rm -rf /Applications/Calculator.app && ditto dist/Calculator.app /Applications/Calculator.app
```

### If macOS says it can't be opened

An app you built on this Mac normally opens straight away. Copying it from
another Mac or downloading it can trigger a warning, because it's signed ad-hoc
rather than with an Apple Developer ID.

**"Apple could not verify…" or "unidentified developer":**

1. Click **Done** in the warning.
2. Open **System Settings > Privacy & Security** and scroll down to **Security**.
3. Click **Open Anyway** beside the Calculator message, then confirm with your
   password or Touch ID.

**"Calculator is damaged and can't be opened":** remove the download marker, then
open the app again:

```bash
xattr -dr com.apple.quarantine /Applications/Calculator.app
```

**Neither of those helped:** sign the installed copy again:

```bash
codesign --force --deep --sign - /Applications/Calculator.app
```

## Keyboard shortcuts

| Action                             | Key                             |
| ---------------------------------- | ------------------------------- |
| Digits, decimal point              | `0–9`, `.`                      |
| Add, subtract                      | `+`, `-`                        |
| Multiply, divide                   | `*` or `X`, `/`                 |
| Equals                             | `Enter` or `=`                  |
| Parentheses                        | `(`, `)`                        |
| Percent                            | `%`                             |
| Delete last character              | `Backspace`                     |
| Clear entry                        | `Esc` or `C`                    |
| All clear                          | `A`                             |
| Change sign                        | `N`                             |
| Square root                        | `R`                             |
| Square                             | `Q`                             |
| Reciprocal (1/x)                   | `I`                             |
| Memory add, subtract               | `M`, `Shift+M`                  |
| Memory recall, clear               | `K`, `L`                        |
| Power, factorial                   | `^`, `!`                        |
| Scientific: sin, cos, tan          | `S`, `O`, `G`                   |
| Scientific: inverse sin, cos, tan  | `Shift+S`, `Shift+O`, `Shift+G` |
| Scientific: pi, Euler's number     | `P`, `E`                        |
| Scientific: degrees or radians     | `D`                             |
| Standard, Scientific, Convert mode | `Cmd+1`, `Cmd+2`, `Cmd+3`       |
| Convert: category                  | `Cmd+Shift+K`                   |
| Convert: from unit, to unit        | `Cmd+[`, `Cmd+]`                |
| Convert: swap units                | `Cmd+Shift+S`                   |
| Convert: copy converted value      | `Cmd+Option+C`                  |
| Convert: use in calculator         | `Cmd+Enter`                     |
| Compact mode                       | `Cmd+Shift+C`                   |
| Always on top                      | `Cmd+Shift+T`                   |
| Settings                           | `Cmd+,`                         |
| Copy result                        | `Cmd+C`                         |
| Paste number or expression         | `Cmd+V`                         |
| Show or hide history               | `H` or `Cmd+Y`                  |
| Find in history                    | `Cmd+F`                         |
| Undo, redo                         | `Cmd+Z`, `Cmd+Shift+Z`          |
| Export history                     | `Cmd+Shift+E`                   |
| Change appearance                  | `T`                             |
| Minimize window                    | `Cmd+M`                         |
| Close window                       | `Cmd+W`                         |

The letters marked Scientific only work in Scientific mode, where their
buttons are shown. The same list is in the app under **Help > Keyboard Shortcuts**. The Help menu
also links to this page and has **Check for Updates…**, and **Calculator > About
Calculator** shows which version you have.

In the history panel, `Cmd+F` puts the keyboard in the search box. From there,
`Down` moves into the list, `Enter` uses the selected result, `Delete` removes
it, and `Esc` returns to the keypad. Right-click an entry for more.

## How it behaves

- **Percent** depends on context: `50 %` is `0.5`, `200 + 10 %` is `220`, and
  `200 × 10 %` is `20`.
- **Repeat equals** repeats the last operation: `2 + 3 = =` gives `8`. In
  `2 + 3 × 4 = =`, the repeated operation is `× 4`, which gives `56`.
- **After a result**, an operator continues from it and a digit starts fresh.
- **C** clears the current number. Pressed again, or with nothing to clear, it
  clears everything. **AC** always clears everything. Neither touches memory or
  history, and both can be undone.
- **Missing closing parentheses** are added for you when you press equals.
- **Copy** gives a plain number with no digit grouping, ready to paste
  elsewhere. **Paste** accepts numbers and expressions such as
  `1,200 × (2 + 3)` or `sin(30) + 2^3`. Both follow the number format you chose.
- **Memory** is kept between launches.
- **Limits:** a calculation can hold about 100 numbers and 30 levels of
  parentheses. Keys beyond that are ignored with a "Maximum length reached" note.

### Scientific mode

- **Powers** bind tighter than × and ÷ and group from the right: `−2^2` is `−4`
  and `2^3^2` is `2^9`.
- **Functions** apply to the number on the display, as `√` does: type `30`, then
  press **sin**. Press **2nd** for sin⁻¹, cos⁻¹, tan⁻¹, 10ˣ, eˣ, ʸ√x, ∛x and e.
- **Deg / Rad** sets the angle unit for sin, cos, tan and their inverses, and is
  remembered. `D` switches it.
- **Exact where it should be:** `sin(30°)` is `0.5`, `cos(90°)` is `0`,
  `tan(45°)` is `1`, `log(1000)` is `3` and `√2 × √2` is `2`.
- **No real answer** shows "Not defined": `log(0)`, `ln(−1)`, `tan(90°)`,
  `sin⁻¹(2)`, `3.5!` and `(−8)^0.5`. Use **∛x** for cube roots of negative
  numbers. Factorials stop at 3248!, the largest that fits.

### Convert mode

- The value being converted is whatever the display holds, so the keypad, the
  keyboard and expressions such as `12 × 3` all work.
- Pick a category, then the two units. The unit lists have a search box, start
  with the last five units you picked in that category, and each category
  remembers the pair you last used.
- Every unit is defined exactly: an inch is 0.0254 m, a pound 0.45359237 kg.
  Results are shown to 10 significant digits, or to the **Decimal places**
  setting if you choose one. Money uses its own decimal places, such as 2 for
  dollars. Values that can't exist, such as below absolute zero, say so.
- **Data** has both kinds of unit: kB, MB and GB count in 1000s, and KiB, MiB
  and GiB in 1024s.
- `=` adds the conversion to the history. **Use in Calculator** takes the result
  back to Standard or Scientific mode.

### Currency

Exchange rates are the [European Central Bank's reference
rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html),
fetched through the free [Frankfurter](https://frankfurter.dev) service. The bank
publishes them once each working day, so they suit everyday sums but aren't live
market prices.

Under the result is the rate in use, such as `1 USD = 0.92319 EUR · ECB, 18 Dec
2026`, with a **Refresh** button; hover over it for the full source. Rates are
saved, so conversion keeps working offline. Rates more than five days old are
shown in the warning colour with their age. If no rates have ever been
downloaded, the app says so rather than showing a number.

### History

- **Search** matches calculations and results, ignoring digit grouping and
  spaces: `1250*2` and `1250x2` both find `1,250 × 2 = 2,500`. When only one
  entry matches, `Return` uses it.
- **Pinned** entries stay at the top and are never removed by the 500-entry
  limit while pinned.
- **Use Calculation** puts a whole calculation back in the display to edit.
- **Clear History** and deletes can be undone, from the bar that appears or
  with `Cmd+Z`, which takes back several deletes in turn.
  It asks first if three or more entries are pinned.
- Drag the panel's left edge to make it wider.
- **Export** writes a spreadsheet (`.csv`) or text file. In the spreadsheet,
  results are plain numbers, and a conversion's unit has a column of its own.

### Compact mode and Always on Top

**View > Compact** shrinks the window to just the display and keypad, and
**Window > Always on Top** keeps it above your other windows. Both are remembered.

## Run the tests

```bash
python3 -m pytest
```

The tests cover the calculation engine, the scientific maths, units, history
storage, and the window itself, using real clicks and key presses. Qt draws off
screen, so no window appears, and nothing uses the network: downloads are
replaced by stand-ins. GitHub also runs them, with a check for mistakes like
unused imports, after every push.

## Where data is stored

The built app and `python3 main.py` share the same files, and nothing is ever
stored inside the app bundle.

- **History:** `~/Library/Application Support/Calculator/history.json`. It keeps
  the latest 500 calculations, plus any you pin. Files from version 1.0 are
  read as they are, then saved in the new format, with the original kept beside
  it as `history-v1-backup.json`. While Calculator runs it holds a lock on
  `history.lock` beside it. A second copy started at the same time (with
  `open -n`, or from source) can read the history but doesn't save to it, so the
  two never overwrite each other. Its History panel says so.
- **Exchange rates:** `~/Library/Application Support/Calculator/rates.json`.
- **Settings, memory and window layout:**
  `~/Library/Preferences/com.calculator-local.Calculator.plist`.

## Internet use

Calculator works fully offline. It uses the internet for two things only, both
of which you can turn off in **Calculator > Settings**:

- **Currency rates:** at most once a day, it downloads the day's exchange rates
  from `api.frankfurter.dev`.
- **Update check:** at most once a day, it asks `api.github.com` for the latest
  version number. If there is a newer one, a small notice offers to open the
  download page. Nothing is downloaded or installed automatically.

Both are plain requests for a public file. They send nothing about you, your
Mac or your calculations, apart from what any web request reveals: your IP
address and the app's name and version. They use HTTPS, give up after a few
seconds, and fail silently when you're offline.

## License

Released under the [MIT License](LICENSE).

## Project structure

```
main.py                       Entry point
calculator/engine.py          Parsing, evaluation, memory and key logic (no UI code)
calculator/mathfuncs.py       Scientific functions in exact decimal arithmetic
calculator/units.py           Units and conversion between them
calculator/rates.py           Currency rates: download, checks and cache
calculator/updates.py         Reading the latest release from GitHub
calculator/net.py             The one function that uses the internet
calculator/numfmt.py          Number formats: digit grouping and decimal separator
calculator/history.py         History storage, search and export
calculator/ui.py              Main window: display, converting, history, settings, start-up
calculator/window_layout.py   The window's layout, compact mode, zoom, themes, saving state
calculator/motion.py          Switching modes and sliding panels in and out
calculator/menus.py           The menu bar, About and Keyboard Shortcuts windows
calculator/actions.py         Key presses, undo and redo, copy and paste
calculator/online.py          Currency rates and the update check, off the main thread
calculator/window_constants.py  Sizes, timings and mode names shared by the window
calculator/widgets.py         Custom-drawn buttons, mode switch and display
calculator/history_panel.py   The history side panel
calculator/convert_panel.py   The Convert view and its unit picker
calculator/settings_window.py The Settings window
calculator/update_banner.py   The "new version available" notice
calculator/theme.py           Light and dark colours, and fonts
calculator/keys.py            Keypad layouts and keyboard shortcuts
calculator/icon.py            The app icon, drawn in code
calculator/selftest.py        Checks run inside the built app by build_app.sh
tests/                        One file per area: engine, scientific maths, modes,
                              history, settings, conversion, network, accessibility
.github/workflows/            Runs the tests on GitHub after every push
build_app.sh                  Builds, signs and tests the app, then creates the disk image
Calculator.spec               PyInstaller recipe: bundle details and what to exclude
packaging/release_notes.md    Description for the GitHub Release page
packaging/make_icns.py        Creates packaging/Calculator.icns from the app's icon
packaging/make_screenshots.py Takes the screenshots in docs/, using sample data
packaging/make_dmg_background.py  Draws the disk image window's background
packaging/dmg_settings.py     Disk image window layout, used by dmgbuild
docs/                         Screenshots for this README
requirements.txt              Everything needed to run, test and build the app
```

When run with `python3 main.py` rather than as the built app, the Dock may label
it "Python" even though the window and menu bar say "Calculator".
Good Luck
