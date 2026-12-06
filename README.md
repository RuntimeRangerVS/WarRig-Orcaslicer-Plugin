<p align="center">
  <img src="docs/images/hero.png" alt="WarRig for OrcaSlicer" width="100%">
</p>

<p align="center">
  <a href="https://github.com/RuntimeRangerVS/WarRig-Orcaslicer-Plugin/releases/latest"><img alt="Download" src="https://img.shields.io/github/v/release/RuntimeRangerVS/WarRig-Orcaslicer-Plugin?label=download&color=ff7a12"></a>
  <img alt="Printer" src="https://img.shields.io/badge/printer-QIDI%20Q2-ff7a12">
  <img alt="OrcaSlicer" src="https://img.shields.io/badge/OrcaSlicer-2.5%20or%20newer-555">
  <img alt="WarRig Link" src="https://img.shields.io/badge/WarRig%20Link-api%202-555">
  <img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0-555">
</p>

# WarRig for OrcaSlicer

An OrcaSlicer plugin for a QIDI Q2 running the
[WarRig Firmware Mod](https://github.com/RuntimeRangerVS/WarRig-Firmware-QidiQ2-). It puts every WarRig printer
option inside OrcaSlicer, in its own **WarRig** tab, and adds a **WarRig panel** in Prepare for the options of a
single print.

Nothing is copied or kept twice: the plugin reads and writes the printer's own WarRig settings, so a switch changed in
OrcaSlicer is changed on the printer screen and in WarRig Companion too, and the other way round.

**On a printer that isn't running WarRig the plugin changes nothing**, and the G-code is left exactly as OrcaSlicer
makes it.

**WarRig is unofficial. It is not made, endorsed or supported by QIDI or by the OrcaSlicer team.**
Use it at your own risk - the developer takes no responsibility for damage to your printer or anything else (see
[Disclaimer](#disclaimer)).

---

## Contents

- [What's new in 1.5.1](#whats-new-in-151)
- [What it does](#what-it-does)
- [The WarRig tab](#the-warrig-tab)
- [The WarRig panel in Prepare](#the-warrig-panel-in-prepare)
- [Where each option lives](#where-each-option-lives)
- [How it talks to the printer](#how-it-talks-to-the-printer)
- [What you need](#what-you-need)
- [Install](#install)
- [Set up OrcaSlicer](#set-up-orcaslicer)
- [Safety](#safety)
- [FAQ](#faq)
- [License](#license)
- [Disclaimer](#disclaimer)

---

## What's new in 1.5.1

- **External spool (EXT)** - shown next to the BOX slots with its filament, colour and grams left: Loaded, On the
  side holder or Not set. It also counts as a match for your Orca filaments.
- **Objects map** - while printing, the Overview shows the plate from above with each object numbered, like the
  printer screen. Green is printing now, grey is skipped.
- **Skip an object** - a Skip button for each object. It asks first and can't be undone for that print.
- **Filament change** - during the print start, a card shows the change (for example S1 → S3) and whether it is
  changing or flushing.
- **External spool warning** - when the file starts on a filament the BOX doesn't have, OrcaSlicer says so when you
  slice: the printer prints it from the external spool with the BOX off, so load it first or pick a BOX slot.
- **Setup** - Before print shows the setup picked on the printer: A Standard, B Fast, C Quiet or your own settings.
- **Finds your printer** - follows the printer you pick in OrcaSlicer and the addresses saved in your printer
  profiles. A new address is allowed there and then when OrcaSlicer asks - no restart.
- **Access code** - Plugin settings > Access code works with the printer's access code (Settings > Network). It also
  fills in OrcaSlicer's API Key, so Print still works.
- **Stock screen = locked**, faster updates, and clearer messages.

---

## What it does

- **WarRig tab** - Overview, Before print, During print, After print, Filament & BOX, Presets & night mode,
  System, Air system and Plugin settings, grouped like Print options on the printer screen. The same options as the printer screen, with the same defaults: every change to
  how a print runs is off until you switch it on.
- **WarRig panel** - docked beside the 3D view in Prepare. Shows what this print will use and where each setting
  comes from. Bed mesh, Z tilt, reload, after-the-print and colour-to-BOX-slot for one print are written into
  the G-code.
- **WarRig print start** - a slicing step that writes this print's choices into the file, just before `PRINT_START`,
  so they go with the file - Print button, USB stick or a later upload.
- **Read-back** - when the print starts, the printer reports what it actually used. OrcaSlicer shows it as a notice
  (green when it matches, amber with the reason when it doesn't) and on the Overview page.
- **Set up** - one button puts WarRig's start G-code and the WR build plate into your Orca printer profile, and the
  WarRig step and object labels into the process profile, and saves them in your own profiles.
- **Light and dark mode** - follows OrcaSlicer's theme.
- **No waiting** - the printer is read in the background, so OrcaSlicer never pauses for the network.
- **Updates** - checks for a newer plugin once a day and installs it when you press Update now.
- **Notices** - after slicing and when a print starts: what the printer used, printer offline, firmware retraction on
  the printer but not in Orca.

## The WarRig tab

**Overview** - the print, nozzle / bed / chamber temperatures, the BOX with the grams left on each spool, what is
switched on, the last print (what you set next to what the printer used), versions, Pause and Stop (Stop asks twice).

<p align="center"><img src="docs/images/overview.png" alt="Overview" width="100%"></p>

**Before print** - the printer's start mode (Stock, Quick, Fastest or Custom), build plate, bed mesh (Stock / Area
only / Whole bed), reuse bed mesh (No / If same / Always), Z tilt (Every print / Before nozzle clean / Skip), faster
probing moves, keep filament loaded, faster print start, preheat early, heat soak (Off or 5 to 30 minutes, for prints
that heat the chamber), and the Z offset and first-layer bed boost for each plate. Stock, Quick and Fastest are picked on the printer screen; changing a
start option here makes it Custom. The names are the same as on the printer screen and in WarRig Companion.

<p align="center"><img src="docs/images/print_start.png" alt="Before print" width="100%"></p>

**During print** - quiet mode (Off / 70% speed / Silent), runout sensor, power-loss resume, firmware retraction,
TPU speed (TPU, TPE and PEBA at 50%, 70% or the slicer's speed), skew correction, timelapse, chamber pre-heat and the
saved input shaper result.

<p align="center"><img src="docs/images/printing_after.png" alt="During print" width="100%"></p>

**After print** - leave filament in head and light off after print.

**Air system** - Auto, Cooling, Heating and Off, the same as Control > Air system on the
screen, with every fan's live speed, the polar cooler and the chamber.

<p align="center"><img src="docs/images/air_system.png" alt="Air system" width="100%"></p>

<table>
<tr>
<td width="50%"><b>Filament & BOX</b> - live slots with the filament name (e.g. QIDI PLA Basic) and the grams left, the head sensor, drying, which BOX slot matches each Orca filament, and the spool weight and Spoolman switches.<br><img src="docs/images/filament_box.png" alt="Filament and BOX"></td>
<td width="50%"><b>Presets & night mode</b> - the four preheat presets and night mode, held to the printer's own limits.<br><img src="docs/images/presets_night.png" alt="Presets and night mode"></td>
</tr>
<tr>
<td><b>System</b> - the system tweaks (only while idle), printer sounds (stock beeps, print done, filament runout, error) and config backups.<br><img src="docs/images/system.png" alt="System"></td>
<td><b>Plugin settings</b> - printer address or WarRig Link, API key, Set up and its checks.<br><img src="docs/images/plugin_settings.png" alt="Plugin settings"></td>
</tr>
</table>

## The WarRig panel in Prepare

<img align="right" src="docs/images/panel.png" alt="WarRig panel" width="300">

Open it from the Overview page, then go to the **Prepare** tab: OrcaSlicer only shows plugin panels in Prepare and
Preview. It sits beside the 3D view and follows the printer live.

**This print will use** - every setting for the next print and where it comes from: **FILE** (set here or in Orca),
**PRINTER** (the printer's saved setting), **SCREEN** (picked on the printer screen) or **ORCA**.

**This print only** (back to "Printer" after Orca sends the print)
- Bed mesh - printer setting, probe, or use the saved mesh.
- Z tilt - printer setting, level, or skip.
- Reload filament - printer setting, reload, or keep what is in the head.
- After the print - printer setting, leave in the head, or back to the tube.
- Colour to BOX slot - same number (filament 1 from S1, 2 from S2...) or a slot you pick.

All of these are written into the G-code when you slice, so they work with Orca's **Print** button, a USB stick or a
file uploaded later. An exported file keeps them.

**Last print** - when the print starts, the panel shows what the printer used. If something differs from what you
picked, it says why - for example, Keep only works when the head still holds the same slot.

<br clear="right">

## Where each option lives

Every option carries a label, so you always know which one wins:

| Label | Means |
|---|---|
| **SET ON PRINTER** | Saved on the printer. Changing it here, on the screen or in Companion changes it everywhere. |
| **SET IN ORCA** | Part of Orca's profiles or this file. It goes into the G-code when you slice. |
| **THIS PRINT ONLY** | Picked in the WarRig panel and written into the G-code. Used once. |

## How it talks to the printer

<p align="center"><img src="docs/images/ecosystem.png" alt="How the plugin talks to the printer" width="100%"></p>

The printer is the hub. The plugin uses **WarRig Link** - records in the printer's own Moonraker database, no extra
service - and Klipper's saved variables, exactly as the WarRig screen and WarRig Companion do:

- `warrig.info` tells the plugin the printer runs WarRig, which build and which limits. No record = stock printer =
  everything locked.
- `warrig.clients` - the WarRig screen checks in every minute. When it stops (stock screen on), everything is locked.
- `warrig.settings` holds the shared settings; every write is checked against the printer's limits.
- This print's choices travel in the G-code as Klipper saved variables (`warrig_once_*`), the same ones the screen's
  Start print page sets. `PRINT_START` reads them and resets them.
- `PRINT_START` reports what it used in the console; the plugin reads that back after the print starts.
- `warrig.next_print` carries colour to BOX slot; the screen answers in `warrig.next_print_ack`.
- `warrig.box` gives the live BOX state.

Only addresses on your home network (or Tailscale) are accepted.

## What you need

- A QIDI Q2 running the WarRig Firmware Mod (WarRig V1.0 for every option).
- OrcaSlicer 2.5 or newer (it has the Python plugin system).
- The printer and the PC on the same home network.

## Install

1. Download **WarRig_OrcaPlugin.zip** from the
   [latest release](https://github.com/RuntimeRangerVS/WarRig-Orcaslicer-Plugin/releases/latest).
2. Close OrcaSlicer.
3. Unzip it so the `WarRig` folder (with `warrig.py`) is in `%APPDATA%\OrcaSlicer\orca_plugins\`.
4. Start OrcaSlicer. It asks once whether WarRig may reach your printer and GitHub (for updates), run in the
   background and save your profiles - say yes.
5. Open the **WarRig** tab. If it isn't there, switch the plugin on in the Plugins window.

After that the plugin updates itself: press **Update now** when OrcaSlicer says a new version is out. Your settings in
`warrig_state.json` are kept.

The plugin takes the printer address from your Orca printer profile (Wi-Fi icon next to the printer, **Octo/Klipper**,
host `192.168.x.x`) and follows it when you pick another printer. You can also type it in Plugin settings - that stops
the following until you press **Use Orca's**. When the address is new, OrcaSlicer asks whether WarRig may reach it:
say yes. If you said no, restart OrcaSlicer once to be asked again.

## Set up OrcaSlicer

WarRig tab > **Plugin settings** > **Set up**:

- Printer profile: WarRig's start G-code (`PRINT_START` with the plate temperatures) and the WR build plate.
- Process profile: the **WarRig print start** step and object labels (skip object and the print-area bed mesh need
  them).

When they are your own profiles, Set up saves the change into them straight away. A built-in profile can't be
changed: save it as your own profile in OrcaSlicer first. The checks under Set up turn green when everything is in
place, and show "Not saved" when a change is only in the open copy of a profile.

OrcaSlicer asks once to let the plugin run in the background and change your profiles folder - say yes.

## Safety

- Nothing is written to a printer that isn't running WarRig, is on the stock screen, or runs a newer WarRig Link than
  the plugin knows.
- System tweaks only change while the printer is idle; "Small system log" asks first (older log entries are deleted).
- "Turn everything off (like stock)" is refused while printing. Stop asks twice.
- Temperatures are held to the printer's own limits.
- The slicing step never stops an export: if something goes wrong, the file is left as sliced and a notice says why.

## FAQ

**The tab says "Restart OrcaSlicer once".** OrcaSlicer was asked whether WarRig may reach a new printer address and
the answer was no. Restart OrcaSlicer and say yes.

**The tab says "The printer is on the stock screen".** WarRig is switched off on the printer, so everything is
locked. Switch WarRig back on at the printer; the tab unlocks within a minute or so.

**The tab says "Access code needed".** The printer has its access code on. Type it (Settings > Network on the
printer) in Plugin settings > Access code.

**Open the WarRig panel does nothing.** It opened in the Prepare tab - OrcaSlicer hides plugin panels on other tabs.

**The last print shows amber.** The printer did something other than what you picked, and the notice says why - for
example, Keep filament loaded only works when the head still holds filament from the same slot, and a missing saved mesh is
probed once.

**Colour to BOX slot.** With no slot picked, filament 1 prints from S1, filament 2 from S2 and so on. A slot you pick
in the panel goes into the file for that print only.

**Firmware retraction notice.** The printer has firmware retraction on but the Orca printer profile doesn't use
G10/G11, so retraction comes from Orca for that file.

**Can it change Orca's filament list to match the BOX?** No. The Filament & BOX page shows which slot matches which
filament; you pick the filaments in Prepare and choose the slot for each colour in the WarRig panel.

## License

WarRig for OrcaSlicer is free software under the **GNU Affero General Public License v3.0** - the same licence as
OrcaSlicer. You may use, study, change and share it; if you share a changed version, it must stay under the same
licence with its source. See [LICENSE](LICENSE).

## Disclaimer

WarRig for OrcaSlicer is an unofficial plugin. It is not made, endorsed or supported by QIDI or by the OrcaSlicer
team. QIDI and OrcaSlicer are the names of their owners.

**Use it at your own risk.** The plugin is provided "as is", without warranty of any kind. The developer takes no
responsibility for any damage to your printer, its parts, the build plate, filament, prints, your computer or anything
else, or for failed prints, lost data or any other loss, however it happens. It changes how your printer starts and runs
prints - check your settings before printing and don't leave a print unattended. Using it may affect your warranty
with QIDI.
