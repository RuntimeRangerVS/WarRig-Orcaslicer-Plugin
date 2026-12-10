<p align="center">
  <img src="docs/images/hero.png" alt="WarRig for OrcaSlicer" width="100%">
</p>

<p align="center">
  <a href="https://github.com/RuntimeRangerVS/WarRig-Orcaslicer-Plugin/releases/latest"><img alt="Download" src="https://img.shields.io/github/v/release/RuntimeRangerVS/WarRig-Orcaslicer-Plugin?label=download&color=ff7a12"></a>
  <img alt="Plugin" src="https://img.shields.io/badge/plugin-1.5.6-ff7a12">
  <img alt="Printer" src="https://img.shields.io/badge/printer-QIDI%20Q2-ff7a12">
  <img alt="OrcaSlicer" src="https://img.shields.io/badge/OrcaSlicer-2.5%20or%20newer-555">
  <img alt="WarRig" src="https://img.shields.io/badge/WarRig-V1.3-555">
  <img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0-555">
</p>

# WarRig for OrcaSlicer

An OrcaSlicer plugin for a QIDI Q2 running the
[WarRig Firmware Mod](https://github.com/RuntimeRangerVS/WarRig-Firmware-QidiQ2-). It puts every WarRig printer
option inside OrcaSlicer in its own **WarRig** tab, shows the print live - objects, BOX slots and the external spool -
and adds a **WarRig panel** in Prepare for the choices of a single print.

Nothing is kept twice. The plugin reads and writes the printer's own WarRig settings, so a switch changed in
OrcaSlicer changes on the printer screen and in WarRig Companion too, and the other way round.

**On a printer that isn't running WarRig, or is on the stock screen, the plugin changes nothing** and the G-code is
left exactly as OrcaSlicer makes it.

> **WarRig is unofficial.** It is not made, endorsed or supported by QIDI or by the OrcaSlicer team. Use it at your
> own risk - the developer takes no responsibility for damage to your printer or anything else (see
> [Disclaimer](#disclaimer)).

---

## Contents

- [What's new in 1.5.6](#whats-new-in-156)
- [Install](#install)
- [Connect to your printer](#connect-to-your-printer)
- [Set up OrcaSlicer](#set-up-orcaslicer)
- [The WarRig tab](#the-warrig-tab)
- [The WarRig panel in Prepare](#the-warrig-panel-in-prepare)
- [When you slice](#when-you-slice)
- [Where each option lives](#where-each-option-lives)
- [How it talks to the printer](#how-it-talks-to-the-printer)
- [Safety](#safety)
- [FAQ](#faq)
- [License](#license)
- [Disclaimer](#disclaimer)

---

## What's new in 1.5.6

- **Nozzle check** - the printer knows its nozzle (Settings > Printer). When a file is sliced for another size,
  OrcaSlicer says so when you slice. The Overview shows the printer's nozzle.
- **Pull back the external spool** - Filament & BOX heats the nozzle and pulls the filament back out of the
  gears, no cut (slowly for TPU), like the printer screen and WarRig Companion.
- **Objects map and Skip** - while printing, the plate from above with each object numbered, like the printer
  screen. Each object has its own speed and a Skip button.
- **External spool (EXT)** - shown next to the BOX slots with its filament, colour and grams left.
- **Filament change and bed cooling** - during the print start the Overview shows a slot change (for example
  S1 → S3) and the wait for the bed to cool down.
- **External spool warning** - when a file starts on a filament the BOX doesn't have, OrcaSlicer tells you when you
  slice.
- **Keep filament in head** - one switch, like on the printer: stays in the head between prints, no reload.
- **Board fan** - Stock, or 25 / 40 / 60 % when idle: full speed when printing, heating or the extruder runs, and
  faster when the printer gets warm. Changing the level needs no restart. The Air system page shows its live speed
  and the printer computer's temperature.
- **Printer health** - the Overview shows the printer's weekly health report: prints done and stopped, and anything
  to look at.
- **Setup** - shows the setup picked in the printer's setup wizard: A Standard, B Fast, C Quiet or your own.
- **Finds your printer** - follows the printer picked in OrcaSlicer, with no restart for a new address.
- **Access code** - works with the printer's access code and fills in OrcaSlicer's API Key for you.
- **Stock screen = locked**, faster updates and clearer messages.

---

## Install

Plugin 1.5.6 is made for the newest WarRig. You need a QIDI Q2 running WarRig,
OrcaSlicer 2.5 or newer, and the printer and PC on the same home network.

1. Download **WarRig_OrcaPlugin.zip** (plugin 1.5.6) from the
   [latest release](https://github.com/RuntimeRangerVS/WarRig-Orcaslicer-Plugin/releases/latest)
   (or [download/WarRig_OrcaPlugin.zip](download/WarRig_OrcaPlugin.zip)).
2. In OrcaSlicer open **Plugins** > **Install local plugin** and pick the zip - or close OrcaSlicer and unzip it so
   the `WarRig` folder (with `warrig.py`) is in `%APPDATA%\OrcaSlicer\orca_plugins\`.
3. Start OrcaSlicer and say **Yes** when it asks whether WarRig may reach your printer and GitHub (for updates), run
   in the background and save your profiles.
4. Open the **WarRig** tab. If it isn't there, switch the plugin on in the Plugins window.

After that the plugin keeps itself up to date: once a day it looks for a newer release and asks before installing.
Your settings are kept.

## Connect to your printer

The plugin uses the printer address from OrcaSlicer:

1. Click the **Wi-Fi icon** next to the printer in Prepare.
2. Pick **Octo/Klipper**, type the printer's address (for example `192.168.0.66`) and press **OK**.

The plugin follows the printer picked in OrcaSlicer and reads the addresses saved in your printer profiles. You can
also type the address in **Plugin settings**; that stops the following until you press **Use Orca's**. The first time
it meets a new address OrcaSlicer asks whether WarRig may reach it - say yes.

OrcaSlicer's "access code" window is for other printer brands. On a Q2 with WarRig, use **Octo/Klipper** as above.

**Access code** - when the printer has its access code switched on (Settings > Network on the printer), type the code
in Plugin settings > **Access code** (for example `WR-4TC7`). The plugin keeps the printer's key and puts it in
OrcaSlicer's API Key box too, so the Print button keeps working. New code on the printer = enter the new one.

## Set up OrcaSlicer

WarRig tab > **Plugin settings** > **Set up**:

- **Printer profile** - WarRig's start G-code (`PRINT_START` with the plate temperatures) and the WR build plate.
- **Process profile** - the **WarRig print start** step and object labels (Skip, speed per object and the print-area
  bed mesh need them).

When they are your own profiles, Set up saves the change straight away. A built-in profile can't be changed: save it as
your own profile in OrcaSlicer first. The checks under Set up turn green when everything is in place.

<p align="center"><img src="docs/images/plugin_settings.png" alt="Plugin settings" width="100%"></p>

## The WarRig tab

The pages follow Print options on the printer screen, with the same names and the same defaults: every change to how a
print runs is off until you switch it on.

### Overview

The print with Pause and Stop (Stop asks twice), the **objects map** with speed per object and **Skip**, nozzle / bed /
chamber, the **BOX** with grams left on each spool and the **EXT** spool, what is switched on, the last print and the
versions, and the printer's weekly **health report**. During the print start it also shows a **filament change** (S1 → S3, changing, flushing), the **bed
cooling** wait and heat soak.

<p align="center"><img src="docs/images/overview.png" alt="Overview" width="100%"></p>

### Before print

Setup (A, B, C or your own) and start mode as picked on the printer, build plate, bed mesh (Stock / Area only / Whole
bed), reuse bed mesh (No / If same / Always), Z tilt (Every print / Before nozzle clean / Skip), faster probing moves,
**keep filament in head**, faster print start, preheat early, heat soak, and the Z offset and first-layer bed boost for
each plate.

<p align="center"><img src="docs/images/print_start.png" alt="Before print" width="100%"></p>

### During print

Quiet mode (Off / 70% speed / Silent), runout sensor, power-loss resume, firmware retraction, TPU speed, skew
correction, timelapse, chamber pre-heat and the saved input shaper result.

<p align="center"><img src="docs/images/printing_after.png" alt="During print" width="100%"></p>

<table>
<tr>
<td width="50%"><b>After print</b> - keep filament in head and light off after the print.<br><img src="docs/images/after_print.png" alt="After print"></td>
<td width="50%"><b>Air system</b> - Auto, Cooling, Heating and Off like Control > Air system on the screen, with every fan's live speed (board fan included), the polar cooler and the chamber.<br><img src="docs/images/air_system.png" alt="Air system"></td>
</tr>
<tr>
<td><b>Filament & BOX</b> - the slots and the EXT spool with filament names and grams left, pull back for the EXT spool, drying, which slot matches each Orca filament, spool weight and Spoolman.<br><img src="docs/images/filament_box.png" alt="Filament and BOX"></td>
<td><b>Presets & night mode</b> - the four preheat presets and night mode, held to the printer's own limits.<br><img src="docs/images/presets_night.png" alt="Presets and night mode"></td>
</tr>
<tr>
<td><b>System</b> - small system log, Wi-Fi awake, Klipper priority, <b>board fan</b>, motor tuning, cloud link, printer sounds and backups. Changed only while idle; anything that restarts Klipper asks first.<br><img src="docs/images/system.png" alt="System"></td>
<td><b>Plugin settings</b> - printer address, access code, API key, Set up and its checks, notices and updates.<br><img src="docs/images/plugin_settings.png" alt="Plugin settings"></td>
</tr>
</table>

## The WarRig panel in Prepare

<img align="right" src="docs/images/panel.png" alt="WarRig panel" width="300">

Press **Open the WarRig panel in Prepare** on the Overview, then go to the **Prepare** tab - OrcaSlicer only shows
plugin panels in Prepare and Preview. It sits beside the 3D view and follows the printer live.

**This print will use** - every setting for the next print and where it comes from: **FILE** (set here or in Orca),
**PRINTER** (the printer's saved setting), **SCREEN** (picked on the printer screen) or **ORCA**.

**This print only** - back to "Printer" after Orca sends the print:

- **Bed mesh** - printer setting, probe, or use the saved mesh.
- **Z tilt** - printer setting, level, or skip.
- **Reload filament** - printer setting, reload, or keep what is in the head.
- **After the print** - printer setting, leave in the head, or back to the tube.
- **Colour → BOX slot** - same number (filament 1 from S1, 2 from S2...), a slot you pick, or the external spool for a
  filament past the BOX's slots.

**Last print** - when the print starts, the panel shows what the printer used, and why when it differs.

<br clear="right">

## When you slice

The **WarRig print start** step writes this print's choices into the file just before `PRINT_START`, so they go with
the file - the Print button, a USB stick or a later upload. An exported file keeps them.

OrcaSlicer then shows a notice:

- what the print will use;
- a warning when the file starts on a filament the BOX doesn't have (it prints from the external spool with the BOX
  off, so load it first or pick a BOX slot);
- a file sliced for another nozzle size than the one on the printer;
- firmware retraction on the printer but not in the Orca profile.

When the print starts, the printer reports what it actually used and the plugin compares it: green when it matches,
amber with the reason when it doesn't.

## Where each option lives

| Label | Means |
|---|---|
| **SET ON PRINTER** | Saved on the printer. Changing it here, on the screen or in Companion changes it everywhere. |
| **SET IN ORCA** | Part of Orca's profiles or this file. It goes into the G-code when you slice. |
| **THIS PRINT ONLY** | Picked in the WarRig panel and written into the G-code. Used once. |

## How it talks to the printer

<p align="center"><img src="docs/images/ecosystem.png" alt="How the plugin talks to the printer" width="100%"></p>

The printer is the hub. The plugin uses **WarRig Link** - records in the printer's own Moonraker database, no extra
service - and Klipper's saved variables, the same as the WarRig screen and WarRig Companion:

- `warrig.info` - the printer runs WarRig, which build, which features and which limits. No record = everything locked.
- `warrig.clients` - the WarRig screen checks in every minute. When it stops (stock screen), everything is locked.
- `warrig.settings` - the shared settings; every write is checked against the printer's limits.
- `warrig.box` - the live BOX slots and the external spool.
- `warrig.next_print` - colour → BOX slot; the screen answers in `warrig.next_print_ack`.
- This print's choices travel in the G-code as saved variables (`warrig_once_*`), the same ones the screen's Start
  print page sets. `PRINT_START` reads them, uses them and resets them, then reports what it used.

Only addresses on your home network (or Tailscale) are accepted. The printer is read in the background, so OrcaSlicer
never waits for the network, and faster while it prints than when it is idle.

## Safety

- Nothing is written to a printer that isn't running WarRig, is on the stock screen, or runs a newer WarRig Link than
  the plugin knows.
- System switches only change while the printer is idle. Anything that restarts Klipper (switching the board fan between
  Stock and a level, motor tuning, faster probing moves) asks first, and "Small system log" asks before older log entries are deleted.
- Skip an object asks first and can't be undone for that print. Stop asks twice.
- "Turn everything off (like stock)" is refused while printing.
- Temperatures are held to the printer's own limits.
- The slicing step never stops an export: if something goes wrong, the file is left as sliced and a notice says why.

## FAQ

**OrcaSlicer asks for an access code to connect.** That window is for other printer brands. Use the Wi-Fi icon >
**Octo/Klipper** with the printer's address instead.

**The tab says "Access code needed".** The printer's access code is on. Type it in Plugin settings > Access code
(Settings > Network on the printer shows it).

**The tab says "Restart OrcaSlicer once".** OrcaSlicer asked whether WarRig may reach a new printer address and the
answer was no. Restart OrcaSlicer and say yes.

**The tab says "The printer is on the stock screen".** WarRig is switched off on the printer, so everything is locked.
Switch WarRig back on at the printer; the tab unlocks within a minute or so.

**Open the WarRig panel does nothing.** It opened in the Prepare tab - OrcaSlicer hides plugin panels on other tabs.

**Can I skip the bed cooling wait from OrcaSlicer?** No - press **Skip wait** on the printer screen. The Overview shows
the wait so you know why the print hasn't started yet.

**The last print shows amber.** The printer did something other than what you picked, and the notice says why - for
example, keep filament in head only works when the head still holds the same slot, and a missing saved mesh is probed
once.

**Colour → BOX slot.** With no slot picked, filament 1 prints from S1, filament 2 from S2 and so on. A filament past the
BOX's slots prints from the external spool. A slot you pick in the panel goes into the file for that print only.

**Can it change Orca's filament list to match the BOX?** No. Filament & BOX shows which slot matches which filament;
you pick the filaments in Prepare and the slot for each colour in the WarRig panel.

## License

WarRig for OrcaSlicer is free software under the **GNU Affero General Public License v3.0** - the same licence as
OrcaSlicer. You may use, study, change and share it; if you share a changed version, it must stay under the same
licence with its source. See [LICENSE](LICENSE).

## Disclaimer

WarRig for OrcaSlicer is an unofficial plugin. It is not made, endorsed or supported by QIDI or by the OrcaSlicer
team. QIDI and OrcaSlicer are the names of their owners.

**Use it at your own risk.** The plugin is provided "as is", without warranty of any kind. The developer takes no
responsibility for any damage to your printer, its parts, the build plate, filament, prints, your computer or anything
else, or for failed prints, lost data or any other loss, however it happens. It changes how your printer starts and
runs prints - check your settings before printing and don't leave a print unattended. Using it may affect your
warranty with QIDI.
