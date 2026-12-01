> [!NOTE]
> **STILL IN TESTING** - the first release follows once it has been tested on a real printer.

<p align="center">
  <img src="docs/images/hero.png" alt="WarRig for OrcaSlicer" width="100%">
</p>

<p align="center">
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

---

## Contents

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

## What it does

- **WarRig tab** - Overview, Print start, Printing & after, Filament & BOX, Presets & night mode, System,
  Air system and Plugin settings. The same options as the printer screen, with the same defaults: every change to
  how a print runs is off until you switch it on.
- **WarRig panel** - docked beside the 3D view in Prepare. The prime line next to the print goes into the file;
  bed mesh, Z tilt, reload, after-the-print and colour-to-BOX-slot are sent with the print, used once, then reset.
- **WarRig print start** - a slicing step that writes `WARRIG_PRIME ... NEAR=1/0` into the file and sends the
  one-print options when you press Print.
- **Set up** - one button puts WarRig's start G-code and the WR build plate into your Orca printer profile, and the
  WarRig step and object labels into the process profile.
- **Notices** - after slicing and when the printer answers: options applied or refused (and why), printer offline,
  firmware retraction on the printer but not in Orca.

## The WarRig tab

**Overview** - the print, nozzle / bed / chamber temperatures, the BOX, what is switched on, versions, Pause and Stop
(Stop asks twice).

<p align="center"><img src="docs/images/overview.png" alt="Overview" width="100%"></p>

**Print start** - build plate, bed mesh (KAMP / Adaptive / Whole bed), skip and smart bed mesh, skip Z tilt, skew
correction, keep loaded, preheat early, speed-ups, skip nozzle wipe, chamber pre-heat and the Z offset for each plate.

<p align="center"><img src="docs/images/print_start.png" alt="Print start" width="100%"></p>

**Printing & after** - quiet mode, runout sensor, power-loss resume, firmware retraction, filament after the print,
chamber light off, timelapse and the saved input shaper result.

<p align="center"><img src="docs/images/printing_after.png" alt="Printing and after" width="100%"></p>

**Air system** - Auto, Cooling, Heating and Off, the same as Control > Air system on the
screen, with every fan's live speed, the polar cooler and the chamber.

<p align="center"><img src="docs/images/air_system.png" alt="Air system" width="100%"></p>

<table>
<tr>
<td width="50%"><b>Filament & BOX</b> - live slots, the head sensor, drying, and which BOX slot matches each Orca filament.<br><img src="docs/images/filament_box.png" alt="Filament and BOX"></td>
<td width="50%"><b>Presets & night mode</b> - the four preheat presets and night mode, held to the printer's own limits.<br><img src="docs/images/presets_night.png" alt="Presets and night mode"></td>
</tr>
<tr>
<td><b>System</b> - the system tweaks (only while idle) and config backups.<br><img src="docs/images/system.png" alt="System"></td>
<td><b>Plugin settings</b> - printer address or WarRig Link, API key, Set up and its checks.<br><img src="docs/images/plugin_settings.png" alt="Plugin settings"></td>
</tr>
</table>

## The WarRig panel in Prepare

<img align="right" src="docs/images/panel.png" alt="WarRig panel" width="300">

Open it from the Overview page. It sits beside the 3D view and follows the printer live.

**In the file**
- Prime next to the print - one short line next to the model instead of the stock two front lines.
- Build plate - shows the plate picked in Orca, and warns when the printer screen is set to a plate that wins.

**Sent with the print** (used once, then back to "Printer")
- Bed mesh - printer setting, probe, or use the saved mesh.
- Z tilt - printer setting, level, or skip.
- Reload filament - printer setting, reload, or keep what is in the head.
- After the print - printer setting, leave in the head, or back to the tube.
- Colour to BOX slot - which slot each Orca filament prints from.

They are sent when you press Orca's **Print** button with the printer as the target. Exporting to a file only adds
the prime line. The printer answers each request with **applied** or **refused** and the reason.

<br clear="right">

## Where each option lives

Every option carries a label, so you always know which one wins:

| Label | Means |
|---|---|
| **SET ON PRINTER** | Saved on the printer. Changing it here, on the screen or in Companion changes it everywhere. |
| **SET IN ORCA** | Part of Orca's profiles or this file. It goes into the G-code when you slice. |
| **THIS PRINT ONLY** | Picked in the WarRig panel and sent with the print. Used once. |

## How it talks to the printer

<p align="center"><img src="docs/images/ecosystem.png" alt="How the plugin talks to the printer" width="100%"></p>

The printer is the hub. The plugin uses **WarRig Link** - records in the printer's own Moonraker database, no extra
service - and Klipper's saved variables, exactly as the WarRig screen and WarRig Companion do:

- `warrig.info` tells the plugin the printer runs WarRig, which build and which limits. No record = stock printer =
  everything locked.
- `warrig.settings` holds the shared settings; every write is checked against the printer's limits.
- `warrig.next_print` carries the options for one print; the screen answers in `warrig.next_print_ack`.
- `warrig.box` gives the live BOX state.

Only addresses on your home network (or Tailscale) are accepted.

## What you need

- A QIDI Q2 running the WarRig Firmware Mod (an up-to-date WarRig for the air system, timelapse and the tunnel switch).
- OrcaSlicer 2.5 or newer (it has the Python plugin system).
- The printer and the PC on the same home network.

## Install

1. Download `WarRig_OrcaPlugin.zip` from the [latest release](https://github.com/RuntimeRangerVS/WarRig-Orcaslicer-Plugin/releases/latest)
   (or the `WarRig` folder from this repository).
2. Close OrcaSlicer.
3. Unzip it so the `WarRig` folder (with `warrig.py`) is in `%APPDATA%\OrcaSlicer\orca_plugins\`. Updating: replace
   `warrig.py` - your settings in `warrig_state.json` are kept.
4. Start OrcaSlicer. It asks once whether WarRig may reach your printer's address - say yes.
5. Open the **WarRig** tab. If it isn't there, switch the plugin on in the Plugins window.

The plugin takes the printer address from your Orca printer profile the first time. After changing the address in
Plugin settings, restart OrcaSlicer once so it may reach the new one.

## Set up OrcaSlicer

WarRig tab > **Plugin settings** > **Set up**:

- Printer profile: WarRig's start G-code (`PRINT_START` with the plate temperatures, then `WARRIG_PRIME`) and the
  WR build plate.
- Process profile: the **WarRig print start** step and object labels (the prime line next to the print needs them).

Orca shows both profiles as changed - save them. The checks under Set up turn green when everything is in place.

## Safety

- Nothing is written to a printer that isn't running WarRig, or that runs a newer WarRig Link than the plugin knows.
- System tweaks only change while the printer is idle; "Small system log" asks first (older log entries are deleted).
- "Turn everything off (like stock)" is refused while printing. Stop asks twice.
- Temperatures are held to the printer's own limits.
- The slicing step never stops an export: if something goes wrong, the file is left as sliced and a notice says why.

## FAQ

**The tab says "Restart OrcaSlicer once".** The printer address changed. OrcaSlicer only lets a plugin reach the
address it was given at start-up.

**The options were refused.** The printer applies them while nothing is printing. If a print was already running,
or the upload was slow and the print started first, it refuses and nothing is changed.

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
team. QIDI and OrcaSlicer are the names of their owners. Use it at your own risk.
