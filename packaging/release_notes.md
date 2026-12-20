A polished desktop calculator for macOS: standard and scientific modes, unit and
currency conversion, and a searchable history, with exact decimal arithmetic.

## What's new in 1.2

- **The answer as you type.** While you type `2 + 3 × 4`, the answer so far,
  `= 14`, shows in grey under the display, before you press `=`. It never
  shows an error, and Settings can turn it off.
- **Smoother.** History slides open instead of the window jumping wider, and a
  new result settles gently into place. With Reduce Motion on, both are instant.
- **Convert remembers your units.** The unit lists start with the last five
  units you picked in that category.
- **The exchange rate, shown.** Currency shows the rate it used, such as
  "1 USD = 0.92319 EUR · ECB, 18 Dec 2026". When the rates are more than a few
  days old, as can happen offline, the line turns to the warning colour and
  says how old they are.
- **Fewer surprises from stray keys.** The letters for sin, cos, tan, π, e and
  Deg/Rad only work in Scientific mode, where their buttons are shown.
- **Spreadsheet-friendly export.** Conversions are exported with the number and
  its unit in separate columns, so the results can be added up.
- **History stays safe with two copies open.** Only the first copy saves the
  history, and the other says so, so they can't overwrite each other.

## Fixed in 1.1.1

A careful review of every part of the app turned up these, all now fixed:

- **History is safer.** Unpinning an old entry no longer deletes it. A history
  file that can't be read is kept aside instead of being overwritten.
- **No freezes or crashes** from extreme input, such as a root with an
  enormous degree or a pasted number with a huge exponent.
- **Right answers, shown clearly:** (−2)² = 4 shows its brackets, 2^−3 works
  from the keypad, √9 then % is 3%, and numbers like 1e−9 reuse correctly from
  the history. Decimal places round once, and a pasted 3.14 stays 3.14 with a
  decimal comma.
- **The window keeps its size** with the update notice, after compact mode,
  when closed mid-animation, and after zooming or full screen.
- **Convert:** saved currencies are kept until rates arrive, values below
  absolute zero say so, and tiny results aren't shown as 0.00.
- **History:** Cmd+Z undoes several deletes in turn, search finds × when you
  type x, and Return uses the only match. Exported spreadsheets show symbols
  properly and never run anything as a formula.
- **Smaller things:** greyed-out menu items when they can't act, "Check for
  Updates" always answers, and a failed check is retried at next launch.

## What's new in 1.1

**Three modes**, from the switch at the top or with Cmd+1, Cmd+2 and Cmd+3:

- **Scientific:** sin, cos and tan with their inverses, in degrees or radians,
  plus log, ln, powers, roots, factorial, π and e. The answers you expect are
  exact: sin(30°) is 0.5, not 0.49999999.
- **Convert:** 13 kinds of unit, including length, weight, temperature, data and
  fuel economy. Type a number, or a sum like 12 × 3, and pick the units.
- **Currency:** daily exchange rates from the European Central Bank. They are
  saved, so conversion still works offline, and their date is always shown.

**A much better history:**

- Search it, and see it grouped by day.
- Right-click an entry to reuse its result or the whole calculation, copy it,
  pin it or delete it. Pinned entries stay at the top.
- Clearing history can be undone.
- Export it as a spreadsheet or text file from the File menu.

**Everyday improvements:**

- **Undo and Redo** (Cmd+Z, Cmd+Shift+Z) for everything you type.
- **Settings** (Cmd+,): number format, decimal places, angle unit and more.
- **Always on Top**, and a **Compact** mode with just the display and keypad.
- Memory is kept when you quit.
- The app tells you when a newer version is out. It never installs anything
  itself.

**Private by design:** Calculator works offline. It uses the internet only to
fetch exchange rates and check for a new version, at most once a day each, and
both can be turned off in Settings. Nothing about you or your calculations is
ever sent.

Your history and settings from 1.0 carry over.

## Download

Download **Calculator.dmg** from the Assets list below (about 18 MB).

**Requires:** a Mac with Apple Silicon (M1 or later) and macOS 26 or newer. It
won't run on Intel Macs.

## Install

1. Open `Calculator.dmg` and drag **Calculator** onto **Applications**.
2. Double-click Calculator in Applications.

## macOS will show a security warning the first time

This is expected. This free app isn't signed with a paid Apple Developer account,
so macOS can't verify who made it. To open it:

1. Click **Done** in the warning.
2. Open **System Settings > Privacy & Security** and scroll down to **Security**.
3. Click **Open Anyway** beside the Calculator message, then confirm with your
   password or Touch ID.

You only need to do this once. If you'd rather not, the
[source code](https://github.com/yashwanted/Calculator-App) is available to read
and run yourself.

macOS has its own Calculator, so if Finder won't let you drag this one into
Applications, keep the disk image open and run this in Terminal instead:

```bash
ditto /Volumes/Calculator/Calculator.app /Applications/Calculator.app
```
