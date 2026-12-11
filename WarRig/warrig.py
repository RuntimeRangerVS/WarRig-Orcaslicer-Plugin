# /// script
# requires-python = ">=3.12"
#
# [tool.orcaslicer.plugin]
# name = "WarRig"
# description = "WarRig Firmware Mod for the QIDI Q2: the printer's WarRig options in a WarRig tab, a WarRig panel in Prepare, with this print's choices written into the G-code when you slice, and a read-back of what the printer used."
# author = "RuntimeRangerVS"
# version = "1.5.9"
# ///
"""WarRig for OrcaSlicer.

Talks to a QIDI Q2 running the WarRig Firmware Mod through WarRig Link (Moonraker database
namespace "warrig", api 2) and Klipper's saved variables. Nothing is changed on a printer that
is not running WarRig, and the G-code is then left exactly as OrcaSlicer makes it.
"""
# ---------------------------------------------------------------------------------------------
# WarRig core: talks to the printer's Moonraker through WarRig Link (api 2) and Klipper saved
# variables. No OrcaSlicer imports here, so it can be tested on its own.
# ---------------------------------------------------------------------------------------------
import json
import os
import re
import time
import uuid
import http.client
import threading
import urllib.error
import urllib.parse
import urllib.request

PLUGIN_VERSION = "1.5.9"
LINK_APIS = (1, 2)               # WarRig Link contract versions this plugin knows
CLIENT_NAME = "slicer"

# Klipper saved variables the plugin may change, with their stock default and allowed values.
# Every one is a WarRig print option (WARRIG_LINK.txt section 8, print macros revision 33).
VARS = {
    "warrig_skip_mesh":   {"default": 0, "values": (0, 1)},
    "warrig_smart_mesh":  {"default": 0, "values": (0, 1), "macros": 25},
    "warrig_fastprobe":   {"default": 0, "values": (0, 1, 2)},          # 0 KAMP, 1 Adaptive, 2 whole bed
    "warrig_skip_ztilt":  {"default": 0, "values": (0, 1)},
    "warrig_keep_load":   {"default": 0, "values": (0, 1)},
    "warrig_preheat":     {"default": 0, "values": (0, 1), "macros": 25},
    "warrig_fast":        {"default": 0, "values": (0, 1)},
    "warrig_skip_wipe":   {"default": 0, "values": (0, 1), "macros": 28},
    "warrig_ztilt_mode":  {"default": 0, "values": (0, 1), "macros": 36},     # 1 = Z tilt before the nozzle clean
    "warrig_start_mode":  {"default": 0, "values": (0, 1, 2, 3), "macros": 36},  # screen's Start mode (0 Stock .. 3 Custom)
    "warrig_soft_cap":    {"default": 50, "values": (0, 50, 70), "macros": 38},  # % print speed for TPU & co (macros 40: 50 when never set)
    "warrig_fl_smooth":   {"default": 0, "values": (0, 5, 10), "macros": 39},    # first-layer bed boost per plate, C
    "warrig_fl_cool":     {"default": 0, "values": (0, 5, 10), "macros": 39},
    "warrig_fl_textured": {"default": 0, "values": (0, 5, 10), "macros": 39},
    "warrig_chamber_pre": {"default": 0, "values": (0, 45, 50, 55, 60)},
    "warrig_soak":        {"default": 0, "values": (0, 5, 10, 15, 20, 30), "macros": 44},   # heat soak minutes (V1.0)
    "warrig_after":       {"default": 2, "values": (1, 2), "macros": 23},
    "warrig_runout":      {"default": 1, "values": (0, 1)},
    "warrig_quiet":       {"default": 0, "values": (0, 1, 2)},                   # Off / 70% speed / Silent (2: macros 42)
    "warrig_spool_track": {"default": 1, "values": (0, 1)},                      # count the grams left on each spool
    "warrig_spoolman":    {"default": 1, "values": (0, 1)},                      # use Spoolman when Moonraker has it
    "warrig_fwretract":   {"default": 0, "values": (0, 1), "macros": 33},
    "warrig_skew_on":     {"default": 0, "values": (0, 1), "macros": 33},
    "warrig_plate_pick":  {"default": "auto", "values": ("auto", "smooth", "cool", "textured")},
    "warrig_pz_smooth":   {"default": 0.0, "range": (-0.5, 0.5)},
    "warrig_pz_cool":     {"default": 0.0, "range": (-0.5, 0.5)},
    "warrig_pz_textured": {"default": 0.0, "range": (-0.5, 0.5)},
}
READ_ONLY_VARS = ("warrig_skew_xy",)
# V1.0: options the screen shows as one choice, made of two saved variables (same mapping as the screen)
COMBINED = {
    # Reuse bed mesh: No / If same / Always
    "warrig_reuse_mesh": (("warrig_smart_mesh", "warrig_skip_mesh"), {0: (0, 0), 1: (1, 0), 2: (0, 1)}, {1: 25}),
    # Z tilt: Every print / Before nozzle clean / Skip
    "warrig_ztilt": (("warrig_ztilt_mode", "warrig_skip_ztilt"), {0: (0, 0), 1: (1, 0), 2: (0, 1)}, {1: 36}),
    # Faster print start: the speed-ups and skipping the nozzle wipe together (print macros 28+)
    "warrig_faststart": (("warrig_fast", "warrig_skip_wipe"), {0: (0, 0), 1: (1, 1)}, {}),
    # Keep filament in head (screen build 117): stays in the head after a print and isn't reloaded at the next
    "warrig_keephead": (("warrig_keep_load", "warrig_after"), {0: (0, 2), 1: (1, 1)}, {1: 23}),
}
SPOOL_SLOTS = 17                # BOX S1..S16 and the external spool: warrig_spool_gN / warrig_spool_fullN
# the switches a screen Start mode (Stock / Quick / Fastest) sets - changing one makes it Custom
START_VARS = ("warrig_skip_mesh", "warrig_smart_mesh", "warrig_fastprobe", "warrig_skip_ztilt", "warrig_ztilt_mode",
              "warrig_keep_load", "warrig_fast", "warrig_skip_wipe")

# warrig.settings conf keys the plugin may change (all integers).
CONF = {
    "plr": (0, 1), "lights_off": (0, 1), "timelapse": (0, 1), "dry_roll": (0, 1),
    "nm_on": (0, 1), "nm_lights": (0, 1), "nm_beep": (0, 1),
    "bk_auto": (0, 1), "bk_usb": (0, 1),
    "tw_log": (0, 1), "tw_wifi": (0, 1), "tw_klip": (0, 1), "tw_tmc": (0, 1), "tw_tun": (0, 1), "tw_moves": (0, 1),
    "nm_from": (0, 1439), "nm_to": (0, 1439), "nm_fan": (0, 100), "nm_aux": (0, 100), "nm_bri": (5, 100),
    "brightness": (5, 100),
    "beep": (0, 1),             # Stock beeps (homing, print end, cancel) - on by default
    "snd_done": (0, 1), "snd_runout": (0, 1), "snd_error": (0, 1),   # V1.0 printer sounds, off by default
    "air_mode": (0, 3),         # BUILD 58: 0 Auto, 1 Cooling, 2 Heating, 3 Off
    "tw_fan": (0, 60),          # (build 116) board fan when idle: 0 stock, 25 / 40 / 60 % (full when heating or printing)
}
for _n in range(4):
    CONF["pre%d_n" % _n] = (0, 350)
    CONF["pre%d_b" % _n] = (0, 120)
    CONF["pre%d_c" % _n] = (0, 65)
# conf keys that change the printer's system: the screen applies them only while idle
SYSTEM_CONF = ("tw_log", "tw_wifi", "tw_klip", "tw_tmc", "tw_tun", "tw_moves", "tw_fan")
# keys that only exist on newer screens (shown as "needs BUILD 58" when missing from conf)
NEWER_CONF = {"timelapse": 58, "tw_tun": 58, "tw_moves": 62}

STATUS_OBJECTS = (
    "print_stats=state,filename,print_duration,info,message",
    "virtual_sdcard=progress,is_active",
    "extruder=temperature,target",
    "heater_bed=temperature,target",
    "heater_generic%20chamber=temperature,target",
    "save_variables=variables",
    "gcode_macro%20_WARRIG=version,soak_left,soak_total",
    "toolhead=axis_minimum,axis_maximum",
    "warrig_hook=bed_wait",
    "fan_generic%20cooling_fan=speed,rpm",
    "fan_generic%20auxiliary_cooling_fan=speed,rpm",
    "fan_generic%20chamber_circulation_fan=speed",
    "controller_fan%20chamber_fan=speed,rpm",
    "heater_fan%20hotend_fan=speed,rpm",
    "controller_fan%20board_fan=speed",          # the stock board fan
    "fan_generic%20board_fan=speed",             # (build 119) WarRig's quiet board fan, run with heat safety
    "temperature_sensor%20warrig_board=temperature",
    "output_pin%20polar_cooler=value",
    "exclude_object=objects,excluded_objects,current_object",
    "gcode_macro%20_WR_OBJSPEED=pct",
)
OBJ_SPEED_MACROS = 53          # speed per object (screen: Speed > Per object)
EXT_RETRACT_MACROS = 60        # WARRIG_EXT_RETRACT: pull the external spool's filament back out of the gears
EXT_MACROS = 55                # a filament past the BOX's slots prints from the external spool (box off for that print)
OBJ_SPEEDS = (100, 75, 50, 30)
# What the screen sends for each air system mode (wr_screens2.c air_apply, BUILD 58). Auto sends nothing.
AIR_GCODE = {
    1: "SET_PIN PIN=polar_cooler VALUE=1\nM106 P3 S0\nM141 S0",
    2: "SET_PIN PIN=polar_cooler VALUE=0\nM106 P3 S255",
    3: "SET_PIN PIN=polar_cooler VALUE=0\nM106 P3 S0\nM141 S0",
}

# The code the QIDI Box keeps per slot (filament_slotN, e.g. "QFA90") is the filament_id of QIDI's Q-Series
# filament profiles (QIDI Studio, system/Q Series/filament). Unknown codes are shown as they are.
FILAMENT_IDS = {
    "GFB99": ("QIDI ASA-CF", "ASA-CF"),
    "QFA00": ("QIDI PLA Basic", "PLA"),
    "QFA01": ("QIDI PLA Matte Basic", "PLA"),
    "QFA02": ("QIDI PLA Rapido", "PLA"),
    "QFA03": ("QIDI PLA Rapido Matte", "PLA"),
    "QFA04": ("QIDI PLA Rapido Metal", "PLA"),
    "QFA05": ("QIDI PLA Silk", "PLA"),
    "QFA16": ("QIDI WOOD Rapido", "PLA"),
    "QFA50": ("QIDI PLA-CF", "PLA-CF"),
    "QFA90": ("Generic PLA", "PLA"),
    "QFA91": ("Generic PLA+", "PLA"),
    "QFA92": ("Generic PLA Silk", "PLA"),
    "QFB01": ("QIDI ASA", "ASA"),
    "QFB02": ("QIDI ASA-Aero", "ASA-AERO"),
    "QFB50": ("QIDI ABS-GF", "ABS-GF"),
    "QFB51": ("QIDI ASA-CF20 Core", "ASA-CF"),
    "QFB53": ("QIDI ABS Odorless", "ABS"),
    "QFB54": ("QIDI ABS Rapido", "ABS"),
    "QFB55": ("QIDI ABS Rapido Metal", "ABS"),
    "QFB91": ("Generic ABS", "ABS"),
    "QFC02": ("QIDI PC/ABS-FR", "PC-ABS-FR"),
    "QFC90": ("Generic PC", "PC"),
    "QFG00": ("QIDI PETG Basic", "PETG"),
    "QFG02": ("QIDI PETG Rapido", "PETG"),
    "QFG03": ("QIDI PETG Tough", "PETG"),
    "QFG04": ("QIDI PETG Translucent", "PETG"),
    "QFG50": ("QIDI PETG-CF", "PETG-CF"),
    "QFG51": ("QIDI PETG-GF", "PETG-GF"),
    "QFG90": ("Generic PETG", "PETG"),
    "QFL10": ("HATCHBOX PLA", "PLA"),
    "QFL11": ("HATCHBOX PETG", "PETG"),
    "QFL12": ("HATCHBOX ABS", "ABS"),
    "QFL20": ("PolyLite PLA", "PLA"),
    "QFL22": ("PolyLite ABS", "ABS"),
    "QFL24": ("Polymaker PLA-HT", "PLA"),
    "QFL30": ("Bambu PLA", "PLA"),
    "QFL31": ("Bambu PETG", "PETG"),
    "QFL32": ("Bambu ABS", "ABS"),
    "QFL60": ("Overture PLA", "PLA"),
    "QFL62": ("Overture ABS", "ABS"),
    "QFN04": ("QIDI PAHT-CF", "PAHT-CF"),
    "QFN05": ("QIDI PA6-CF", "PA6-CF"),
    "QFN12": ("QIDI PA12-CF", "PA12-CF"),
    "QFN14": ("QIDI PAHT-GF", "PAHT-GF"),
    "QFN20": ("QIDI UltraPA", "UltraPA"),
    "QFN21": ("QIDI UltraPA-CF25", "UltraPA-CF25"),
    "QFP01": ("QIDI PPS-CF", "PPS-CF"),
    "QFP02": ("QIDI PPS-GF", "PPS-GF"),
    "QFS01": ("QIDI Support For PET/PA", "PA-S"),
    "QFS03": ("QIDI Support For PAHT", "PAHT-S"),
    "QFT01": ("QIDI PET-CF", "PET-CF"),
    "QFT02": ("QIDI PET-GF", "PET-GF"),
    "QFU00": ("QIDI TPU-Aero", "TPU-AERO"),
    "QFU01": ("QIDI TPU 95A-HF", "TPU"),
    "QFU02": ("QIDI TPU-GF", "TPU-GF"),
    "QFU03": ("QIDI PEBA 95A", "PEBA"),
    "QFU91": ("Generic TPU 95A", "TPU"),
}


def filament_name(code):
    """'QFA00' -> ('QIDI PLA Basic', 'PLA'); anything else -> (code, code)."""
    c = str(code or "").strip()
    if not c:
        return ("", "")
    n = FILAMENT_IDS.get(c.upper())
    return n if n else (c, c)


def name_slots(box):
    """Adds name/type to each BOX slot (material stays the code the printer sent)."""
    for s in (box or {}).get("slots") or []:
        if isinstance(s, dict):
            s["code"] = s.get("material") or ""
            s["name"], s["type"] = filament_name(s["code"])
    return box


ONE_PRINT_KEYS = {
    "mesh":   (0, 1),   # 1 probe, 0 use the saved mesh
    "ztilt":  (0, 1),   # 1 level the gantry, 0 skip
    "reload": (0, 1),   # 1 reload, 0 keep what is in the head
    "after":  (1, 2),   # 1 leave in the head, 2 back to the tube
    "polar":  (0, 1),   # 1 polar cooler on, 0 off (POLAR= on the PRINT_START line, print macros 63)
}
POLAR_MACROS = 63


class LinkError(Exception):
    pass


class AuthError(LinkError):
    """The printer has an access code on and the plugin doesn't have the right key."""


class HttpError(LinkError):
    """A request the printer could not do, with a sentence the person can read."""


ACCESS_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # as on the printer screen: no I, O, 0 or 1


def klipper_stop(msg):
    """(WarRig V1.3.13) Klipper stopped: the same plain words as the printer screen - which part stopped, why, and
    what to check. None for the person's own emergency stop. kind 1 = restart helps, 2 = switch off and on."""
    lo = str(msg or "").split("\n")[0].lower()
    box, thr = "mcu 'mcu_box" in lo, "mcu 'thr'" in lo
    if "webhooks request" in lo or "m112" in lo or "emergency stop" in lo:
        return None
    if "unable to connect" in lo or "unable to open serial port" in lo:
        return {"kind": 2, "title": "Board not found", "why": "The printer could not reach one of its boards.",
                "todo": "Switch the printer off at the power switch, wait 10 seconds and switch it on again."}
    if any(k in lo for k in ("missed scheduling", "exceed max_duration", "timer too close", "lost communication",
                             "rescheduled timer")):
        part = "filament box" if box else "toolhead board" if thr else "printer board"
        return {"kind": 1,
                "title": "Filament box stopped" if box else "Toolhead board stopped" if thr else "Printer board stopped",
                "why": ("The %s lost its timing with the printer, so the printer stopped everything to be safe." % part)
                if (box or thr) else "A printer board lost its timing with the printer, so the printer stopped everything to be safe.",
                "todo": "Check the box cable is pushed in firmly, then restart." if box else
                        "Check the toolhead cable, then restart." if thr else "Restart the printer."}
    if "adc out of range" in lo:
        return {"kind": 1, "title": "Temperature sensor problem",
                "why": "A temperature reading went out of range, so the printer stopped to be safe.",
                "todo": "Check the sensor plugs, then restart."}
    if "not heating at expected rate" in lo:
        return {"kind": 1, "title": "Heater problem", "why": "A heater did not warm up as expected, so the printer stopped to be safe.",
                "todo": "Check the heater and sensor plugs, then restart."}
    return {"kind": 1, "title": "Printer stopped", "why": "The printer stopped to be safe.", "todo": "Restart the printer."}


def normalize_access_code(text):
    """'wr 4tc7' / '4TC7' / 'WR-4TC7' -> 'WR-4TC7'; '' when it can't be a WarRig access code."""
    t = "".join(ch for ch in (text or "").upper() if ch.isalnum())
    if t.startswith("WR"):
        t = t[2:]
    if not 4 <= len(t) <= 12 or any(ch not in ACCESS_CHARS for ch in t):
        return ""
    return "WR-" + t


def normalize_host(text):
    """'192.168.0.66' / 'http://192.168.0.66:7125/' -> ('http://192.168.0.66:7125', 'http://192.168.0.66')."""
    t = (text or "").strip()
    if not t:
        return "", ""
    if "://" not in t:
        t = "http://" + t
    p = urllib.parse.urlsplit(t)
    if p.scheme not in ("http", "https") or not p.hostname:
        return "", ""
    port = p.port or (7125 if p.scheme == "http" else 443)
    base = "%s://%s:%d" % (p.scheme, p.hostname, port)
    return base, "%s://%s" % (p.scheme, p.hostname)


def is_home_network(host_url):
    """Only addresses on the home network or Tailscale; never a public internet address."""
    h = urllib.parse.urlsplit(host_url).hostname or ""
    if h.endswith(".local") or h.endswith(".ts.net") or h == "localhost":
        return True
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)\.(\d+)$", h)
    if not m:
        return "." not in h          # a plain machine name
    a, b = int(m.group(1)), int(m.group(2))
    return (a == 10 or a == 127 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168)
            or (a == 169 and b == 254) or (a == 100 and 64 <= b <= 127))


def parse_link(text):
    """Reads a warrig://link?v=1&host=... (or the older warrig://connect?host=...) and returns the host."""
    t = (text or "").strip()
    if not t.lower().startswith("warrig://"):
        return t
    p = urllib.parse.urlsplit(t)
    q = urllib.parse.parse_qs(p.query)
    if p.netloc == "link":
        v = int((q.get("v") or ["1"])[0] or 1)
        if v > 1:
            raise LinkError("This WarRig Link is from a newer WarRig. Update the plugin.")
    host = (q.get("host") or [""])[0]
    if not host:
        raise LinkError("That WarRig Link has no printer address in it.")
    return host


class Moonraker:
    """Moonraker over plain HTTP, one short request at a time (what OrcaSlicer's network rules allow)."""

    def __init__(self, base_url, api_key="", timeout=1.5):
        self.base = base_url.rstrip("/")
        self.api_key = api_key or ""
        self.timeout = timeout

    def _req(self, method, path, body=None, timeout=None):
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        code = 200
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            code = e.code
            raw = b""
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            raise LinkError("Can't reach the printer.")
        if code == 404:
            return None
        if code in (401, 403):
            raise AuthError("The printer asks for its access code. Enter it in Plugin settings."
                            if not self.api_key else
                            "The printer's access code was changed. Enter the new one in Plugin settings.")
        if code == 429:
            raise HttpError("Too many tries. Wait a minute, then try again.")
        if code is None or code >= 400:
            raise HttpError("The printer answered with error %s." % code)
        try:
            return json.loads(raw.decode("utf-8")).get("result")
        except (ValueError, AttributeError):
            raise LinkError("The printer sent something the plugin can't read.")

    def get(self, path, timeout=None):
        return self._req("GET", path, timeout=timeout)

    def post(self, path, body=None, timeout=None):
        return self._req("POST", path, body if body is not None else {}, timeout=timeout)

    # Moonraker database, namespace "warrig"
    def db_get(self, key):
        r = self.get("/server/database/item?namespace=warrig&key=" + urllib.parse.quote(key))
        return r.get("value") if isinstance(r, dict) else None

    def pair(self, code):
        """Swaps the printer's short access code (shown on its screen) for its Moonraker key, once."""
        keep, self.api_key = self.api_key, ""      # ask without the old key
        try:
            r = self.post("/server/warrig/access/pair", {"code": code, "client": CLIENT_NAME}, timeout=5)
        except AuthError:
            raise LinkError("That access code is wrong. Check Settings > Network > Access code on the printer.")
        except HttpError as e:
            if "Too many" in str(e):
                raise
            raise LinkError("The printer didn't take the code (%s)." % e)
        finally:
            self.api_key = keep
        if r is None:
            raise LinkError("This printer has no access code yet. Update WarRig on the printer, or leave the code empty.")
        key = (r or {}).get("api_key") if isinstance(r, dict) else None
        if not key or not isinstance(key, str):
            raise LinkError("The printer didn't send a key back.")
        return key.strip()

    def db_all(self):
        """Every WarRig record in one read (Moonraker returns the whole namespace)."""
        try:
            r = self.get("/server/database/item?namespace=warrig")
        except HttpError:
            return None                        # older Moonraker: read the records one by one instead
        v = r.get("value") if isinstance(r, dict) else None
        return v if isinstance(v, dict) else None

    def db_set(self, key, value):
        return self.post("/server/database/item", {"namespace": "warrig", "key": key, "value": value})

    def gcode(self, script, timeout=8.0):
        return self.post("/printer/gcode/script?script=" + urllib.parse.quote(script), timeout=timeout)

    def query(self):
        r = self.get("/printer/objects/query?" + "&".join(STATUS_OBJECTS))
        return (r or {}).get("status", {}) if isinstance(r, dict) else {}


def _num(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


class WarRig:
    """One printer. Every call that touches the printer can raise LinkError."""

    def __init__(self, mr):
        self.mr = mr
        self.info = None
        self.settings = None
        self.vars = {}
        self.macros = 0
        self.last_heartbeat = 0.0
        self.shaper = None
        self.shaper_t = 0.0
        self.stock = False          # the printer runs the stock screen (WarRig switched off): everything locked
        self._scr_t = None          # the WarRig screen's last heartbeat time, as the printer wrote it
        self._scr_seen = 0.0        # when that heartbeat last moved (this PC's clock)

    SCREEN_QUIET = 150              # the WarRig screen checks in every 60 s; silent this long = not running

    def _screen_check(self, clients):
        """The WarRig screen writes clients.screen every 60 s. When it stops, the printer is on the stock
        screen (or its screen is off), so the plugin locks everything, as for a printer without WarRig."""
        t = ((clients or {}).get("screen") or {}).get("t") if isinstance(clients, dict) else None
        now = time.monotonic()
        if t is None:
            self.stock = False                      # older WarRig without a heartbeat: can't tell
            return
        if t != self._scr_t:
            first = self._scr_t is None
            self._scr_t, self._scr_seen = t, now
            # first look: trust the clocks loosely (10 min); after that, only whether it keeps moving
            self.stock = first and (time.time() - float(t)) > 600
            return
        if now - self._scr_seen > self.SCREEN_QUIET:
            self.stock = True

    # ---- reading -----------------------------------------------------------------------------
    def refresh(self, full=True):
        """Reads everything the pages show. Returns a dict that goes straight to the page."""
        status = self.mr.query()
        db = self.mr.db_all() if full else None
        self.info = db.get("info") if db is not None else self.mr.db_get("info")
        if full and self.info and self.info.get("name") == "WarRig":
            self._screen_check(db.get("clients") if db is not None else self.mr.db_get("clients"))
        self.vars = (status.get("save_variables") or {}).get("variables") or {}
        self.macros = _num((status.get("gcode_macro _WARRIG") or {}).get("version"), 0)
        if self.info and not self.macros:
            self.macros = _num(self.info.get("macros_rev"), 0)
        out = {"ok": True, "t": int(time.time()), "status": self._status(status)}
        out["fans"] = self._fans(status)
        out["warrig"] = self.is_warrig()
        out["stock_screen"] = bool(self.stock)
        out["info"] = self.info or {}
        out["api_ok"] = self.api_ok()
        out["macros"] = self.macros
        out["vars"] = {k: self.vars.get(k, VARS[k]["default"]) for k in VARS}
        out["vars"]["warrig_skew_measured"] = bool(self.vars.get("warrig_skew_xy"))
        # what is in the head and how many BOX slots there are (for the external spool, EXT)
        out["vars"]["last_load_slot"] = str(self.vars.get("last_load_slot") or "")
        out["vars"]["box_count"] = int(_num(self.vars.get("box_count"), 0))
        out["vars"]["enable_polar_cooler"] = int(_num(self.vars.get("enable_polar_cooler"), 0))
        for i in range(SPOOL_SLOTS):         # grams left per slot (shown read-only, like the app)
            g = self.vars.get("warrig_spool_g%d" % i)
            if g is not None and _num(g, -1) >= 0:
                out["vars"]["warrig_spool_g%d" % i] = round(float(g), 1)
                out["vars"]["warrig_spool_full%d" % i] = _num(self.vars.get("warrig_spool_full%d" % i), 1000) or 1000
        if full and out["warrig"]:
            g = (lambda k: db.get(k)) if db is not None else self.mr.db_get
            self.settings = g("settings") or {"rev": 0, "conf": {}}
            out["conf"] = dict(self.settings.get("conf") or {})
            out["box"] = name_slots(g("box") or {})
            out["ack"] = g("next_print_ack") or {}
            ev = g("events") or {}
            evl = (ev.get("list") or []) if isinstance(ev, dict) else []
            out["events"] = evl[-6:]
            # (build 120) the weekly health report the printer sends to the app
            out["health"] = next((e for e in reversed(evl) if isinstance(e, dict) and e.get("type") == "health"), None)
            out["shaper"] = self.read_shaper()
            clients = g("clients") or {}
            out["clients"] = {k: v for k, v in clients.items() if isinstance(v, dict)}
            self.heartbeat()
        return out

    @staticmethod
    def _fans(s):
        def f(name, rpm=True):
            o = s.get(name)
            if not isinstance(o, dict):
                return None
            r = {"pct": round(float(o.get("speed") or o.get("value") or 0) * 100)}
            if rpm and o.get("rpm") is not None:
                r["rpm"] = int(float(o.get("rpm") or 0))
            return r
        return {"part": f("fan_generic cooling_fan"), "side": f("fan_generic auxiliary_cooling_fan"),
                "circulation": f("fan_generic chamber_circulation_fan", False), "exhaust": f("controller_fan chamber_fan"),
                "hotend": f("heater_fan hotend_fan"), "polar": f("output_pin polar_cooler", False),
                "board": WarRig._board(s, f)}

    @staticmethod
    def _board(s, f):
        b = f("fan_generic board_fan", False) or f("controller_fan board_fan", False)
        t = (s.get("temperature_sensor warrig_board") or {}).get("temperature")
        if b is not None and t is not None:
            b["temp"] = round(float(t))
        return b

    def read_shaper(self, max_age=600):
        """Input shaper result Klipper keeps in printer.cfg (BUILD 58 shows it on the screen too)."""
        if self.shaper is not None and time.time() - self.shaper_t < max_age:
            return self.shaper
        r = self.mr.get("/printer/objects/query?configfile=settings", timeout=3) or {}
        st = ((r.get("status") or {}).get("configfile") or {}).get("settings") or {} if isinstance(r, dict) else {}
        sh = st.get("input_shaper") or {}
        out = {"x": [sh.get("shaper_type_x") or "", sh.get("shaper_freq_x") or 0],
               "y": [sh.get("shaper_type_y") or "", sh.get("shaper_freq_y") or 0],
               "max_accel": (st.get("printer") or {}).get("max_accel")}
        self.shaper, self.shaper_t = out, time.time()
        return out

    @staticmethod
    def _status(s):
        ps = s.get("print_stats") or {}
        sd = s.get("virtual_sdcard") or {}
        info = ps.get("info") or {}

        def heat(name):
            h = s.get(name)
            if not isinstance(h, dict):
                return None
            return [round(float(h.get("temperature") or 0)), round(float(h.get("target") or 0))]
        return {
            "state": ps.get("state") or "standby",
            "file": ps.get("filename") or "",
            "progress": round(float(sd.get("progress") or 0) * 100, 1),
            "duration": int(float(ps.get("print_duration") or 0)),
            "layer": info.get("current_layer"),
            "layers": info.get("total_layer"),
            "message": ps.get("message") or "",
            "nozzle": heat("extruder"),
            "bed": heat("heater_bed"),
            "chamber": heat("heater_generic chamber"),
            # objects in this print (needs "Label objects") and the speed set for each (print macros 53+)
            "objects": WarRig._objects(s),
            # heat soak in progress (print macros 44+): seconds left / total
            "soak_left": int(_num((s.get("gcode_macro _WARRIG") or {}).get("soak_left"), 0)),
            # (build 107) the print start waits for the bed to cool down; the printer screen can skip the wait
            "bed_wait": int(_num((s.get("warrig_hook") or {}).get("bed_wait"), 0)),
            "soak_total": int(_num((s.get("gcode_macro _WARRIG") or {}).get("soak_total"), 0)),
            # the plate from above (x0, y0, x1, y1), for the object map - Q2: 270 x 270
            "plate": WarRig._plate(s),
        }

    @staticmethod
    def _plate(s):
        th = s.get("toolhead") or {}
        try:
            a, b = th.get("axis_minimum") or [], th.get("axis_maximum") or []
            v = [float(a[0]), float(a[1]), float(b[0]), float(b[1])]
            if v[2] - v[0] >= 50 and v[3] - v[1] >= 50:
                return [round(x, 1) for x in v]
        except (TypeError, ValueError, IndexError):
            pass
        return [0, 0, 270, 270]

    def is_warrig(self):
        return bool(self.info) and self.info.get("name") == "WarRig" and not self.stock

    def api_ok(self):
        return self.is_warrig() and _num(self.info.get("api"), 0) in LINK_APIS

    def printing(self, status=None):
        st = (status or {}).get("state")
        if st is None:
            st = ((self.mr.query().get("print_stats") or {}).get("state")) or ""
        return st in ("printing", "paused")

    def heartbeat(self, force=False):
        now = time.time()
        if force or now - self.last_heartbeat > 55:
            self.mr.db_set("clients." + CLIENT_NAME, {"t": int(now), "ver": PLUGIN_VERSION, "api": 2})
            self.last_heartbeat = now

    # ---- writing -----------------------------------------------------------------------------
    def _live_vars(self):
        status = self.mr.query()
        self.vars = (status.get("save_variables") or {}).get("variables") or {}
        return status

    def _need_link(self):
        if self.info is None:
            self.info = self.mr.db_get("info")
        if self.stock:
            raise LinkError("The printer is on the stock screen, so WarRig options are locked. Nothing was changed.")
        if not self.is_warrig():
            raise LinkError("This printer isn't running WarRig, so nothing was changed.")
        if not self.api_ok():
            raise LinkError("This printer runs a newer WarRig than the plugin knows. Update the plugin.")

    def set_var(self, name, value):
        """Changes one WarRig print option the same way the printer screen does."""
        self._need_link()
        if name in COMBINED:
            return self._set_combined(name, value)
        spec = VARS.get(name)
        if spec is None:
            raise LinkError("Unknown option.")
        self._live_vars()
        need = spec.get("macros", 0)
        if name == "warrig_quiet" and _num(value) == 2:
            need = 42
        if need and self.macros and self.macros < need:
            raise LinkError("Needs newer WarRig print macros. On the printer: Settings > Updates > Re-install print macros.")
        if "range" in spec:
            try:
                v = round(float(value), 3)
            except (TypeError, ValueError):
                raise LinkError("Not a number.")
            lo, hi = spec["range"]
            if not lo <= v <= hi:
                raise LinkError("Keep it between %.2f and %.2f mm." % (lo, hi))
            lines = ["SAVE_VARIABLE VARIABLE=%s VALUE=%.3f" % (name, v)]
        elif isinstance(spec["default"], str):
            v = str(value).lower()
            if v not in spec["values"]:
                raise LinkError("Not a choice this option has.")
            lines = ["SAVE_VARIABLE VARIABLE=%s VALUE='\"%s\"'" % (name, v)]
        else:
            v = _num(value, -999)
            if v not in spec["values"]:
                raise LinkError("Not a choice this option has.")
            if name == "warrig_skew_on" and v == 1 and not self.vars.get("warrig_skew_xy"):
                raise LinkError("Measure the skew on the printer first: Toolbox > Tuning > Skew correction.")
            if name == "warrig_quiet":
                lines = ["WARRIG_QUIET ON=%d" % v]
            else:
                lines = ["SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (name, v)]
            # smart bed mesh and skip bed mesh can't both be on (same rule as the screen)
            if name == "warrig_skip_mesh" and v == 1 and _num(self.vars.get("warrig_smart_mesh")) == 1:
                lines.append("SAVE_VARIABLE VARIABLE=warrig_smart_mesh VALUE=0")
            if name == "warrig_smart_mesh" and v == 1 and _num(self.vars.get("warrig_skip_mesh")) == 1:
                lines.append("SAVE_VARIABLE VARIABLE=warrig_skip_mesh VALUE=0")
            # a start switch changed here = the Custom start mode on the screen (print macros 36+)
            if name in START_VARS and (not self.macros or self.macros >= 36) and _num(self.vars.get("warrig_start_mode")) != 3:
                lines.append("SAVE_VARIABLE VARIABLE=warrig_start_mode VALUE=3")
        self.mr.gcode("\n".join(lines))
        # the person made their own choice: the screen's one-time "back to stock" must not undo it
        try:
            self.set_conf({"mods_stock": 1}, check=False)
        except LinkError:
            pass
        return True

    def _set_combined(self, name, value):
        """One V1.0 choice that the screen keeps as two saved variables."""
        (a, b), table, needs = COMBINED[name]
        v = _num(value, -1)
        if v not in table:
            raise LinkError("Not a choice this option has.")
        self._live_vars()
        need = needs.get(v, 0)
        if name == "warrig_faststart" and v == 1:
            need = 28
        if need and self.macros and self.macros < need:
            raise LinkError("Needs newer WarRig print macros. On the printer: Settings > Updates > Re-install print macros.")
        va, vb = table[v]
        lines = ["SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (a, va), "SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (b, vb)]
        if (not self.macros or self.macros >= 36) and _num(self.vars.get("warrig_start_mode")) != 3:
            lines.append("SAVE_VARIABLE VARIABLE=warrig_start_mode VALUE=3")
        self.mr.gcode("\n".join(lines))
        try:
            self.set_conf({"mods_stock": 1}, check=False)
        except LinkError:
            pass
        return True

    def all_stock(self):
        """Every print option back to the stock printer's behaviour."""
        self._need_link()
        st = self._live_vars()
        if ((st.get("print_stats") or {}).get("state")) in ("printing", "paused"):
            raise LinkError("Wait until the print has finished.")
        a = ["SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (k, 0 if k == "warrig_soft_cap" else VARS[k]["default"])
             for k in ("warrig_skip_mesh", "warrig_smart_mesh", "warrig_fastprobe", "warrig_skip_ztilt",
                       "warrig_keep_load", "warrig_preheat", "warrig_fast", "warrig_chamber_pre",
                       "warrig_after", "warrig_runout", "warrig_skip_wipe", "warrig_ztilt_mode", "warrig_start_mode", "warrig_soak",
                       "warrig_soft_cap", "warrig_fl_smooth", "warrig_fl_cool", "warrig_fl_textured")]
        self.mr.gcode("\n".join(a[:7]))
        self.mr.gcode("\n".join(a[7:]))
        if _num(self.vars.get("warrig_quiet")) >= 1:
            self.mr.gcode("WARRIG_QUIET ON=0")
        return True

    def set_conf(self, changes, check=True):
        """Writes WarRig settings: read the record, change the keys, write it back with rev + 1."""
        self._need_link()
        clean = {}
        for k, v in changes.items():
            if check:
                if k not in CONF:
                    raise LinkError("Unknown setting.")
                lo, hi = CONF[k]
                v = _num(v, -1)
                if not lo <= v <= hi:
                    raise LinkError("That value is outside what the printer allows.")
            clean[k] = _num(v)
        lim = (self.info or {}).get("limits") or {}
        for k, v in clean.items():
            if re.match(r"pre\d_n$", k) and lim.get("nozzle") and v > lim["nozzle"]:
                raise LinkError("The nozzle limit on this printer is %d °C." % lim["nozzle"])
            if re.match(r"pre\d_b$", k) and lim.get("bed") and v > lim["bed"]:
                raise LinkError("The bed limit on this printer is %d °C." % lim["bed"])
            if re.match(r"pre\d_c$", k) and v and lim.get("chamber_min") and not lim["chamber_min"] <= v <= lim.get("chamber", 65):
                raise LinkError("Chamber is off (0) or %d–%d °C on this printer." % (lim["chamber_min"], lim.get("chamber", 65)))
        if check and any(k in SYSTEM_CONF for k in clean) and self.printing():
            raise LinkError("System switches only change while the printer is idle.")
        cur = self.mr.db_get("settings") or {"rev": 0, "conf": {}}
        conf = dict(cur.get("conf") or {})
        conf.update(clean)
        value = {"rev": _num(cur.get("rev"), 0) + 1, "by": CLIENT_NAME, "conf": conf}
        self.mr.db_set("settings", value)
        self.settings = value
        if "timelapse" in clean:
            # Timelapse is Moonraker's own setting: switch it there too, the same call the screen and the app make
            # (the screen also does it when it takes the settings over, BUILD 63).
            try:
                self.mr.post("/machine/timelapse/settings?enabled=" + ("true" if clean["timelapse"] else "false"))
            except LinkError:
                pass
        return value["rev"]

    def build(self):
        return _num((self.info or {}).get("build"), 0)

    def set_air(self, mode):
        """Air system mode, the same as Control > Air system on the screen (BUILD 58)."""
        self._need_link()
        if self.build() and self.build() < 58:
            raise LinkError("The air system needs a newer WarRig on the printer.")
        m = _num(mode, -1)
        if m not in (0, 1, 2, 3):
            raise LinkError("Not an air system mode.")
        self.set_conf({"air_mode": m})
        if m in AIR_GCODE:
            self.mr.gcode(AIR_GCODE[m])
        return True

    def set_polar(self, on):
        self._need_link()
        self.mr.gcode("SET_PIN PIN=polar_cooler VALUE=%d" % (1 if _num(on) else 0))
        return True

    def send_next_print(self, opts, slot_map=None, expires_in=900):
        """Options for the next print only (warrig.next_print). Returns the request id."""
        self._need_link()
        if "next_print" not in (self.info.get("features") or []):
            raise LinkError("This WarRig is too old for options sent with a print.")
        rec = {"id": uuid.uuid4().hex[:10], "by": CLIENT_NAME, "expires": int(time.time()) + int(expires_in)}
        for k, v in (opts or {}).items():
            if k not in ONE_PRINT_KEYS or k == "polar" or v is None:
                continue
            v = _num(v, -1)
            if v not in ONE_PRINT_KEYS[k]:
                raise LinkError("Not a choice for %s." % k)
            if k == "after" and self.macros and self.macros < 23:
                raise LinkError("'After the print' needs newer WarRig print macros.")
            rec[k] = v
        if slot_map:
            m = {}
            for tool, slot in slot_map.items():
                s = _num(slot, -1)
                if not 0 <= s <= 15:
                    raise LinkError("Only BOX slots can be picked here; the external spool is picked on the printer.")
                m[str(_num(tool))] = s
            if m:
                rec["map"] = m
        if len(rec) == 3:
            return None                       # nothing to send
        self.mr.db_set("next_print", rec)
        return rec["id"]

    def start_lines(self, count=200):
        """The newest PRINT_START read-back from the console: (time, wrd dict, plate or '') or None."""
        r = self.mr.get("/server/gcode_store?count=%d" % int(count))
        store = (r.get("gcode_store") or []) if isinstance(r, dict) else []
        best = None
        plate = ""
        for e in store:
            msg = str(e.get("message") or "")
            w = parse_wrd(msg)
            if w is not None:
                best = (float(e.get("time") or 0), w)
                plate = ""
            elif best is not None:
                m = PLATE_RE.search(msg)
                if m:
                    plate = m.group(1)
        return (best[0], best[1], plate) if best else None

    def ack_for(self, request_id):
        a = self.mr.db_get("next_print_ack") or {}
        return a if a.get("id") == request_id else None

    @staticmethod
    def _objects(s):
        ex = s.get("exclude_object") or {}
        pct = (s.get("gcode_macro _WR_OBJSPEED") or {}).get("pct") or {}
        if not isinstance(pct, dict):
            pct = {}
        pct = {str(k).upper(): v for k, v in pct.items()}
        skipped = set(str(x) for x in (ex.get("excluded_objects") or []))
        cur = str(ex.get("current_object") or "")
        out = []
        for o in (ex.get("objects") or [])[:64]:
            n = str((o or {}).get("name") or "")
            if n:
                box = None
                try:
                    pts = [(float(p[0]), float(p[1])) for p in ((o or {}).get("polygon") or [])]
                    if pts:
                        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                        box = [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]
                except (TypeError, ValueError, IndexError):
                    box = None
                out.append({"name": n, "skipped": n in skipped, "now": n == cur,
                            "pct": int(_num(pct.get(n.upper()), 100)), "box": box})
        return out

    def object_speed(self, name, pct):
        """One object prints at pct% of the print speed (print macros 53+); 100 puts it back."""
        self._need_link()
        if self.macros and self.macros < OBJ_SPEED_MACROS:
            raise LinkError("Needs newer WarRig print macros. On the printer: Settings > Updates > Re-install print macros.")
        p = int(_num(pct, -1))
        if p not in OBJ_SPEEDS:
            raise LinkError("Not a speed this option has.")
        n = str(name or "")
        if not n or not re.match(r"^[A-Za-z0-9_.\-]+$", n):
            raise LinkError("Not an object in this print.")
        self.mr.gcode("WARRIG_OBJ_SPEED NAME=%s S=%d" % (n, p))
        return True

    def ext_retract(self, temp, soft):
        """Pulls the external spool's filament back out of the extruder gears, no cut (print macros 60, like the
        screen and WarRig Companion). Only while idle."""
        self._need_link()
        if int(self.macros or 0) < EXT_RETRACT_MACROS:
            raise LinkError("Needs a newer WarRig on the printer.")
        st = self.mr.query()
        if ((st.get("print_stats") or {}).get("state")) in ("printing", "paused"):
            raise LinkError("Not while printing.")
        t = max(190, min(300, int(_num(temp, 220))))
        try:
            self.mr.gcode("WARRIG_EXT_RETRACT S=%d L=100 T=%d" % (t, 1 if soft else 0), timeout=3)
        except LinkError as e:
            if "Can't reach" not in str(e):      # it heats first, so the answer comes minutes later: started
                raise
        return t

    def klippy(self):
        """Klipper's own state from Moonraker: ("ready" | "shutdown" | "error" | "startup", message)."""
        r = self.mr.get("/printer/info", timeout=2)
        if not isinstance(r, dict):
            return "", ""
        return str(r.get("state") or ""), str(r.get("state_message") or "")

    def firmware_restart(self):
        """Restart after Klipper stopped (the screen's Restart button). Only when it isn't running a print."""
        if self.info is not None and self.info.get("name") != "WarRig":
            raise LinkError("This printer isn't running WarRig, so nothing was changed.")
        st, _m = self.klippy()
        if st == "ready":
            raise LinkError("The printer is running, so it wasn't restarted.")
        self.mr.post("/printer/firmware_restart", None, timeout=4)
        return True

    def skip_object(self, name):
        """Stops printing one object for the rest of this print (screen: Skip an object). Can't be undone."""
        self._need_link()
        n = str(name or "")
        if not n or not re.match(r"^[A-Za-z0-9_.\-]+$", n):
            raise LinkError("Not an object in this print.")
        st = self.mr.query()
        if ((st.get("print_stats") or {}).get("state")) not in ("printing", "paused"):
            raise LinkError("Only while printing.")
        names = [str((o or {}).get("name") or "") for o in ((st.get("exclude_object") or {}).get("objects") or [])]
        if n not in names:
            raise LinkError("Not an object in this print.")
        self.mr.gcode("EXCLUDE_OBJECT NAME=%s" % n)
        return True

    def swap_state(self, count=60):
        """A filament change during the print start (print macros 54+), from the console, like Home on the screen:
        {"from": slot or -1, "to": slot, "step": "later" | "change" | "flush"} or None. 16 = external spool."""
        r = self.mr.get("/server/gcode_store?count=%d" % int(count))
        store = (r.get("gcode_store") or []) if isinstance(r, dict) else []
        w, step = None, None
        for e in store:
            msg = str(e.get("message") or "")
            got = parse_wrd(msg)
            if got is not None:
                w, step = got, "later"
            elif w is not None:
                if "WRS swap" in msg:
                    step = "change"
                elif "WRS flush" in msg:
                    step = "flush"
                elif "WRS done" in msg or "WRT start done" in msg:
                    step = None
        if w is None or step is None or w.get("reload") == "skip" or w.get("box") != "1":
            return None

        def slot(v):
            v = str(v or "")
            return int(v[4:]) if v.startswith("slot") and v[4:].isdigit() else -1
        to, frm = slot(w.get("slot")), slot(w.get("last"))
        if to < 0 or (frm == to and w.get("head") == "1" and step == "later"):
            return None
        return {"from": frm if w.get("head") == "1" else -1, "to": to, "step": step}

    def pause(self):
        self.mr.post("/printer/print/pause")

    def resume(self):
        self.mr.post("/printer/print/resume")

    def cancel(self):
        self.mr.post("/printer/print/cancel")


# ---------------------------------------------------------------------------------------------
# G-code: the prime line choice goes into the file
# ---------------------------------------------------------------------------------------------
PRIME_RE = re.compile(r"^(WARRIG_PRIME\b[^\r\n;]*)", re.M)


def apply_prime(gcode_text, near):
    """Sets NEAR=1/0 on the WARRIG_PRIME line. Returns (new_text, found)."""
    m = PRIME_RE.search(gcode_text)
    if not m:
        return gcode_text, False
    line = re.sub(r"\s+NEAR=\S+", "", m.group(1).rstrip())
    line += " NEAR=%d" % (1 if near else 0)
    return gcode_text[:m.start(1)] + line + gcode_text[m.end(1):], True


# ---------------------------------------------------------------------------------------------
# G-code: this print's choices go into the file, just before PRINT_START
# ---------------------------------------------------------------------------------------------
# PRINT_START reads warrig_once_* when it starts and sets them back to -1 (print macros rev 14, after: rev 23),
# the same variables the screen's Start print page writes. Klipper runs the file in order, so lines just before
# PRINT_START are what it reads. once_mesh / once_ztilt / once_keep mean "skip", so they are the opposite of
# probe / level / reload.
ONCE_BEGIN = "; WarRig: this print's choices (WarRig plugin for OrcaSlicer)"
ONCE_END = "; WarRig: end of this print's choices"
ONCE_BLOCK_RE = re.compile(r"^; WarRig: this print's choices[^\n]*\n(?:.*\n)*?; WarRig: end of this print's choices[^\n]*\n", re.M)
START_RE = re.compile(r"^PRINT_START\b", re.M)
START_LINE_RE = re.compile(r"^(PRINT_START\b[^\r\n;]*)", re.M)
ONCE_MACROS = 14
ONCE_AFTER_MACROS = 23
MAP_MACROS = 50           # print macros 50: Orca filament N = slot N unless picked; a pick sets warrig_once_map


def once_lines(one, macros):
    """The SAVE_VARIABLE lines for the choices that are set (None = the printer's own setting)."""
    one = one or {}
    out = []
    for key, var, flip in (("mesh", "warrig_once_mesh", True), ("ztilt", "warrig_once_ztilt", True),
                           ("reload", "warrig_once_keep", True), ("after", "warrig_once_after", False)):
        v = one.get(key)
        if v is None:
            continue
        v = _num(v, -1)
        if v not in ONE_PRINT_KEYS[key]:
            continue
        if key == "after" and macros < ONCE_AFTER_MACROS:
            continue
        out.append("SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (var, (1 - v) if flip else v))
    return out


SOFT_RE = re.compile(r"^; filament_type = ([^\r\n]*)", re.M)
SOFT_WORDS = ("TPU", "TPE", "PEBA", "64D", "95A")


def file_is_soft(text):
    """The file's first filament is soft (TPU, TPE, PEBA ...) - from OrcaSlicer's settings block at the end."""
    m = SOFT_RE.search(text)
    if not m:
        return False
    first = m.group(1).split(";")[0].strip().upper()
    return any(w in first for w in SOFT_WORDS)


def map_lines(smap):
    """Colour to BOX slot for this print: Orca filament N (0-based) -> slot M (0-based)."""
    out = []
    for t, sl in sorted((_num(k, -1), _num(v, -1)) for k, v in (smap or {}).items()):
        if 0 <= t < 16 and 0 <= sl < 16:
            out.append("SAVE_VARIABLE VARIABLE=value_t%d VALUE='\"slot%d\"'" % (t, sl))
    if out:
        out.append("SAVE_VARIABLE VARIABLE=warrig_once_map VALUE=1")
    return out


def apply_polar(gcode_text, one, macros):
    """Polar cooler for this print: POLAR=1/0 on the PRINT_START line (none = the printer's setting).
    Returns (text, written line or None)."""
    m = START_LINE_RE.search(gcode_text)
    if not m:
        return gcode_text, None
    body = m.group(1).rstrip()
    trail = m.group(1)[len(body):]          # keeps the space before a comment
    line = re.sub(r"\s+POLAR=\S+", "", body)
    v = _num((one or {}).get("polar"), -1)
    tag = None
    if macros >= POLAR_MACROS and v in ONE_PRINT_KEYS["polar"]:
        line += " POLAR=%d" % v
        tag = "POLAR=%d" % v
    return gcode_text[:m.start(1)] + line + trail + gcode_text[m.end(1):], tag


def apply_once(gcode_text, one, macros, soft=False, smap=None):
    """Puts this print's choices before PRINT_START (replacing an older block). Returns (text, found, written)."""
    text = ONCE_BLOCK_RE.sub("", gcode_text)
    m = START_RE.search(text)
    if not m:
        return text, False, []
    text, polar = apply_polar(text, one, macros)
    m = START_RE.search(text)
    lines = once_lines(one, macros) if macros >= ONCE_MACROS else []
    if soft and macros >= 40:          # print macros 40: soft filament slows down (Print options > Soft filament speed)
        lines = lines + ["SAVE_VARIABLE VARIABLE=warrig_once_soft VALUE=1"]
    if macros >= MAP_MACROS:
        lines = lines + map_lines(smap)
    if not lines:
        return text, True, [polar] if polar else []
    nl = "\r\n" if "\r\n" in text[:4000] else "\n"
    block = nl.join([ONCE_BEGIN] + lines + [ONCE_END]) + nl
    return text[:m.start()] + block + text[m.start():], True, lines + ([polar] if polar else [])


def patch_file(path, near, one=None, macros=0, smap=None):
    """Prime line and this print's choices. Returns (prime_found, start_found, once_lines)."""
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
        head = f.read(400000)          # the start G-code is near the top
        rest = f.read()
    new, found = apply_prime(head, near)
    soft = file_is_soft(rest[-400000:] if rest else head)
    new, start, lines = apply_once(new, one, macros, soft, smap)
    if new != head:
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(new)
            f.write(rest)
    return found, start, lines


# ---------------------------------------------------------------------------------------------
# Read-back: what PRINT_START actually used (its "WRD ..." console line, print macros rev 21+)
# ---------------------------------------------------------------------------------------------
WRD_RE = re.compile(r"WRD (mesh=\S+.*)")
PLATE_RE = re.compile(r"WarRig: build plate (\w+) \(chosen on the screen")


def parse_wrd(msg):
    m = WRD_RE.search(msg or "")
    if not m:
        return None
    d = {}
    for part in m.group(1).split():
        if "=" in part:
            k, v = part.split("=", 1)
            d[k] = v
    return d


def used_from_wrd(w):
    """WRD fields -> the same keys as the panel: mesh 1/0, ztilt 1/0, reload 1/0, after 1/2."""
    return {
        "mesh": 1 if w.get("mesh") in ("probe", "once") else 0,
        "mesh_how": w.get("mesh", ""),
        "ztilt": 0 if w.get("ztilt") == "skip" else 1,
        "reload": 0 if w.get("reload") == "skip" else 1,
        "after": 1 if w.get("after") == "head" else 2,
    }


def compare(chosen, used, w):
    """Lines saying where the printer did something other than what was picked. Empty = all matched."""
    out = []
    chosen = chosen or {}
    if chosen.get("mesh") == 1 and used["mesh"] == 0:
        out.append("Mesh: reused the smart mesh (you chose Probe)" if used["mesh_how"] == "reuse"
                   else "Mesh: used the saved mesh (you chose Probe)")
    if chosen.get("mesh") == 0 and used["mesh"] == 1:
        out.append("Mesh: probed once - there was no saved mesh yet" if used["mesh_how"] == "once"
                   else "Mesh: probed (you chose Use saved)")
    if chosen.get("ztilt") is not None and chosen["ztilt"] != used["ztilt"]:
        out.append("Z tilt: %s (you chose %s)" % ("levelled" if used["ztilt"] else "skipped",
                                                   "Level" if chosen["ztilt"] else "Skip"))
    if chosen.get("reload") == 0 and used["reload"] == 1:
        out.append("Filament: reloaded - Keep only works when the head still holds the same slot")
    if chosen.get("reload") == 1 and used["reload"] == 0:
        out.append("Filament: kept (you chose Reload)")
    if chosen.get("after") is not None and chosen["after"] != used["after"]:
        out.append("After the print: %s (you chose %s)" % ("leave in head" if used["after"] == 1 else "back to tube",
                                                         "Leave in head" if chosen["after"] == 1 else "Back to tube"))
    return out


def summary(used):
    return " · ".join([
        {"probe": "mesh probed", "once": "mesh probed once", "saved": "saved mesh", "reuse": "smart mesh reused"}.get(used["mesh_how"], "mesh " + used["mesh_how"]),
        "Z tilt " + ("on" if used["ztilt"] else "skipped"),
        "filament " + ("reloaded" if used["reload"] else "kept"),
        "leave in head" if used["after"] == 1 else "back to tube",
    ])


# The start G-code the WarRig printer preset uses, with OrcaSlicer's placeholder names.
ORCA_START_GCODE = (
    'PRINT_START BED=[bed_temperature_initial_layer_single] HOTEND=[nozzle_temperature_initial_layer] '
    'CHAMBER=[chamber_temperature] EXTRUDER=[initial_no_support_extruder] PLATE="[curr_bed_type]" '
    'BED_C={cool_plate_temp_initial_layer[initial_no_support_extruder]} '
    'BED_C2={cool_plate_temp[initial_no_support_extruder]} '
    'BED_S={hot_plate_temp_initial_layer[initial_no_support_extruder]} '
    'BED_S2={hot_plate_temp[initial_no_support_extruder]} '
    'BED_T={textured_plate_temp_initial_layer[initial_no_support_extruder]} '
    'BED_T2={textured_plate_temp[initial_no_support_extruder]}\n'
    'SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]\n'
    'M83\n'
    'T[initial_tool]\n'
    'M140 S[bed_temperature_initial_layer_single]\n'
    'M104 S[nozzle_temperature_initial_layer]\n'
    'M141 S[chamber_temperature]\n'
    'G4 P3000\n'
    'WARRIG_PRIME LAYER=[initial_layer_print_height] NEAR=1'
)


def start_gcode_is_warrig(text):
    t = text or ""
    return "PRINT_START" in t and "WARRIG_PRIME" in t and "BED_T=" in t


def escape_cstyle(s):
    """OrcaSlicer's serialized form of a text setting."""
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace('"', '\\"')


# ---------------------------------------------------------------------------------------------
# Plugin state file (the plugin's own folder; no 'conf' or 'config' in the name: Orca blocks those)
# ---------------------------------------------------------------------------------------------
DEFAULT_STATE = {
    "host": "",                 # http://ip:7125
    "api_key": "",
    "prime_near": 1,            # in the file
    "one": {"mesh": None, "ztilt": None, "reload": None, "after": None, "polar": None},   # None = printer setting
    "slot_map": {},             # tool -> slot, this print only
    "texture": 1,
    "notices": 1,
    "updates": 1,
    "cache": {},                # last info + the few saved variables the slicing step needs
    "last_request": {},         # {"id","t","opts"}
    "expect": {},               # {"t","one","file"}: a print sent from Orca, waiting for the printer's read-back
    "last_print": {},           # what the printer used for the newest print start it reported
    "seen_wrd": 0,              # printer time of the newest read-back line already handled
    "pending_notice": "",
    "last_step_notice": "",
    "asked_orca": 0,
    "host_auto": 1,             # follow the printer selected in OrcaSlicer (0 once an address is typed in)
    "known_hosts": [],          # printer addresses used before (asked for at load, so no restart is needed)
}


class StateFile:
    def __init__(self, path):
        self.path = path
        self.data = json.loads(json.dumps(DEFAULT_STATE))
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            for k, v in d.items():
                if k in DEFAULT_STATE:
                    self.data[k] = v
        except (OSError, ValueError):
            pass
        return self.data

    def save(self):
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False

TAB_HTML = r"""<style>
:root{--bg:#111317;--side:#15181D;--card:#1B1F25;--bd:#2B3038;--tx:#ECEEF1;--dim:#9AA1AB;--t2:#C9CED6;--acc:#FF7A1A;--accbg:#2A1C11;--ok:#6BD58A;--warn:#F0A318;--bad:#FF8F80;--okbg:#12261A;--okbd:#2E6B3F;--warnbg:#2A2210;--warnbd:#6B4A10;--badbg:#2A1414;--badbd:#6B2A20;--tt:#FFB27A;--ttbd:#7A4518;--to:#8EC3FF;--tobd:#2F5680;--tp:#B5BBC4;--tpbd:#4A505A;--off:#3A3F48;--dotbd:#5A616B;--line:#23272E;--pop:#22262D;--hover:#1F232A;--rbg:#4A1712;--inp:#0E1013;--hi:#FFFFFF;--soft:#15181D;--shadow:rgba(0,0,0,.5);--scrim:rgba(0,0,0,.55)}
html[data-orca-theme=light]{--bg:#F3F4F6;--side:#FFFFFF;--card:#FFFFFF;--bd:#DCDFE4;--tx:#1B1E23;--dim:#5F6670;--t2:#3B414A;--acc:#EA6A0C;--accbg:#FFEFE2;--ok:#1D8A44;--warn:#9A6200;--bad:#C2372C;--okbg:#E4F5EA;--okbd:#9FD4B2;--warnbg:#FFF4DC;--warnbd:#E5C27C;--badbg:#FDE8E5;--badbd:#EDB4AB;--tt:#B4530A;--ttbd:#F0BC90;--to:#1F6CC0;--tobd:#A3C6EE;--tp:#535A64;--tpbd:#C4C9D0;--off:#C7CCD3;--dotbd:#9BA1A9;--line:#E2E5E9;--pop:#FFFFFF;--hover:#ECEEF2;--rbg:#FDE3DF;--inp:#FFFFFF;--hi:#111418;--soft:#F1F2F5;--shadow:rgba(20,25,35,.18);--scrim:rgba(20,25,35,.35)}
html,body{background:var(--bg)!important;color:var(--tx)!important;font:14px/1.45 "Segoe UI",Inter,system-ui,sans-serif!important}
button{background:none;border:0;padding:0;border-radius:0}
th,td{color:inherit}th{color:var(--dim)!important}td,th{border-bottom:1px solid var(--bd)!important}
::-webkit-scrollbar-thumb{background:var(--off)!important}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--tx);font:14px/1.45 "Segoe UI",Inter,system-ui,sans-serif}
button{font:inherit;color:inherit}
.app{display:flex;height:100%}
nav{width:230px;flex:none;background:var(--side);border-right:1px solid var(--line);padding:16px 10px;display:flex;flex-direction:column;gap:3px;overflow:auto}
.brand{display:flex;align-items:center;gap:10px;padding:0 6px 14px}
.h{font-family:"Bahnschrift","Barlow Condensed","Segoe UI",sans-serif;font-weight:700;letter-spacing:.4px;text-transform:uppercase}
.nav{display:flex;align-items:center;gap:8px;padding:9px 12px;border-radius:10px;color:var(--t2);cursor:pointer;border:0;background:none;text-align:left;width:100%}
.nav:hover{background:var(--hover)}.nav.on{background:var(--accbg);color:var(--hi);font-weight:600;box-shadow:inset 3px 0 0 var(--acc)}
.nav .b{margin-left:auto;font-size:10px;font-weight:700;color:var(--dim);border:1px solid var(--off);border-radius:6px;padding:0 6px}
main{flex:1;overflow:auto;padding:22px 26px;min-width:0}
.cols{display:flex;gap:18px;align-items:flex-start;flex-wrap:wrap}.colm{flex:999 1 520px;min-width:0;display:flex;flex-direction:column;gap:12px}.cola{flex:1 1 300px;max-width:360px;display:flex;flex-direction:column;gap:12px}
.title{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.title h1{margin:0;font-size:30px}
.sub{font-size:12px;color:var(--dim)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:4px 16px}
.box{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:14px 16px}
.lab{font-size:11px;font-weight:600;letter-spacing:1.1px;text-transform:uppercase;color:var(--dim);margin-top:6px}
.row{display:flex;align-items:center;gap:12px;padding:9px 0;border-bottom:1px solid var(--bd)}.row:last-child{border-bottom:0}
.row .t{flex:1;min-width:0}.row .d{font-size:12px;color:var(--dim);margin-top:1px}
.sw{width:40px;height:23px;border-radius:12px;border:0;padding:2px;display:flex;cursor:pointer;flex:none;background:var(--off)}
.sw i{width:19px;height:19px;border-radius:10px;background:#FFFFFF;display:block}.sw.on{background:var(--acc);justify-content:flex-end}
.sw:disabled,.seg button:disabled{opacity:.4;cursor:default}
.seg{display:flex;gap:5px;flex-wrap:wrap}.seg button{border:1px solid var(--bd);background:var(--soft);color:var(--t2);border-radius:8px;padding:6px 11px;font-size:12px;font-weight:600;cursor:pointer}
.seg button.on{background:var(--accbg);border-color:var(--acc);color:var(--hi)}
.btn{background:var(--bd);color:var(--tx);border:0;border-radius:10px;padding:9px 15px;font-weight:600;cursor:pointer}.btn.p{background:var(--acc);color:#111}.btn.r{background:var(--rbg);color:var(--bad)}
.tag{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.5px;border-radius:6px;padding:0 6px;margin-left:7px;vertical-align:1px}
.tp{color:var(--tp);border:1px solid var(--tpbd)}.to{color:var(--to);border:1px solid var(--tobd)}.tt{color:var(--tt);border:1px solid var(--ttbd)}
.nt{color:var(--warn);border:1px solid var(--warnbd)}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:700;border-radius:20px;padding:4px 11px}
.pill.ok{background:var(--okbg);border:1px solid var(--okbd);color:var(--ok)}.pill.warn{background:var(--warnbg);border:1px solid var(--warnbd);color:var(--warn)}.pill.bad{background:var(--badbg);border:1px solid var(--badbd);color:var(--bad)}
.grid{display:grid;gap:12px}.g3{grid-template-columns:repeat(3,minmax(0,1fr))}.g4{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}
.big{font-family:"Bahnschrift","Segoe UI",sans-serif;font-weight:700;font-size:32px;line-height:1.1}.big small{font-size:16px;color:var(--dim)}
.bar{height:9px;background:var(--bd);border-radius:5px;overflow:hidden}.bar i{display:block;height:100%;background:var(--acc)}
.slot{background:var(--soft);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;display:flex;gap:10px;align-items:center}
.slot.on{background:var(--accbg);border-color:var(--acc)}.dot{width:24px;height:24px;border-radius:12px;border:2px solid var(--dotbd);flex:none}
.kv{display:flex;justify-content:space-between;gap:10px;font-size:13px;padding:6px 0;border-bottom:1px solid var(--bd)}.kv:last-child{border:0}
input.n,input.tx{background:var(--inp);border:1px solid var(--bd);border-radius:8px;color:var(--tx);padding:6px 9px;font:inherit;font-size:13px}
input.n{width:72px;text-align:center}input.n[type=time]{width:110px}input.tx{width:250px}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{text-align:left;padding:8px 6px;border-bottom:1px solid var(--bd)}th{font-size:11px;color:var(--dim);letter-spacing:1px;text-transform:uppercase}
.soon{border:1px dashed var(--off);border-radius:12px;padding:12px;flex:1;min-width:200px}
.center{display:flex;align-items:center;justify-content:center;min-height:100%}
.chk{display:flex;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid var(--bd)}
#toast{position:fixed;right:18px;bottom:18px;max-width:420px;background:var(--pop);border:1px solid var(--off);border-radius:10px;padding:12px 14px;display:none;box-shadow:0 10px 30px var(--shadow)}
#ask{position:fixed;inset:0;background:var(--scrim);display:none;align-items:center;justify-content:center}
#ask .in{background:var(--card);border:1px solid var(--off);border-radius:14px;padding:20px;width:420px;display:flex;flex-direction:column;gap:12px}
.hide{display:none!important}
</style>
<div class="app">
<nav id="nav">
 <div class="brand"><svg width="38" height="38" viewBox="0 0 64 64" aria-label="WarRig logo"><path d="M32 3l25 14.5v29L32 61 7 46.5v-29z" fill="none" stroke="#FF7A1A" stroke-width="3.5" stroke-linejoin="round"/><path d="M32 11l18 10.5v21L32 53 14 42.5v-21z" fill="#FF7A1A" opacity=".14"/><text x="32" y="40" text-anchor="middle" font-family="Segoe UI,sans-serif" font-weight="800" font-style="italic" font-size="20" fill="#FF7A1A">WR</text></svg>
 <div><div class="h" style="font-size:21px;line-height:1">WarRig</div><div class="sub" id="ver">Plugin</div></div></div>
 <button class="nav on" data-page="overview">Overview</button>
 <button class="nav" data-page="start">Before print</button>
 <button class="nav" data-page="during">During print</button>
 <button class="nav" data-page="after">After print</button>
 <button class="nav" data-page="box">Filament &amp; BOX</button>
 <button class="nav" data-page="presets">Presets &amp; night mode</button>
 <button class="nav" data-page="system">System</button>
 <button class="nav" data-page="air">Air system</button>
 <button class="nav" data-page="settings">Plugin settings</button>
 <div style="flex:1"></div>
 <div class="box" style="padding:10px 12px;font-size:12px" id="syncbox"><b id="sync">Connecting…</b><div class="sub" id="syncsub"></div></div>
</nav>
<main id="main"></main>
</div>
<div id="toast"></div>
<div id="ask"><div class="in"><div class="h" style="font-size:20px" id="askt"></div><div id="askb" style="color:var(--t2);font-size:13px"></div><div style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" id="askno">Cancel</button><button class="btn p" id="askyes">OK</button></div></div></div>
<script>
(function(){
var S={plugin:{},printer:null}, page="overview", timer=null, offline=0, askCb=null, pendingSent=false;
var TP='<span class="tag tp">SET ON PRINTER</span>', TO='<span class="tag to">SET IN ORCA</span>', TT='<span class="tag tt">THIS PRINT ONLY</span>';
function esc(v){var s=document.createElement('span');s.textContent=(v===undefined||v===null)?'':String(v);return s.innerHTML;}
function send(o){orca.postMessage(o);}
function toast(t,bad){var e=document.getElementById('toast');e.innerHTML=(bad?'<b style="color:var(--bad)">':'<b>')+esc(t)+'</b>';e.style.display='block';clearTimeout(e._t);e._t=setTimeout(function(){e.style.display='none';},bad?7000:3500);}
function ask(title,body,cb,yes){document.getElementById('askt').textContent=title;document.getElementById('askb').textContent=body;document.getElementById('askyes').textContent=yes||'OK';askCb=cb;document.getElementById('ask').style.display='flex';}
document.getElementById('askno').onclick=function(){document.getElementById('ask').style.display='none';askCb=null;};
document.getElementById('askyes').onclick=function(){document.getElementById('ask').style.display='none';var c=askCb;askCb=null;if(c)c();};
function P(){return S.printer||{};}
function V(k){var v=(P().vars||{})[k];return v;}
function C(k,d){var c=P().conf||{};return (k in c)?c[k]:d;}
function hasC(k){return k in (P().conf||{});}
function build(){return Number((P().info||{}).build||0);}
function busy(){var st=(P().status||{}).state;return st==='printing'||st==='paused';}
function sw(on,attrs,dis){return '<button class="sw'+(on?' on':'')+'" '+attrs+(dis?' disabled':'')+' aria-pressed="'+(on?'true':'false')+'"><i></i></button>';}
function swVar(k,dis){return sw(Number(V(k))===1,'data-var="'+k+'" data-val="'+(Number(V(k))===1?0:1)+'"',dis);}
function swConf(k,d,dis){var on=Number(C(k,d))===1;return sw(on,'data-conf="'+k+'" data-val="'+(on?0:1)+'"',dis);}
var NEWER={timelapse:58,tw_tun:58,air_mode:58,tw_moves:62};
function segVar(k,opts){var cur=String(V(k));return '<div class="seg">'+opts.map(function(o){return '<button class="'+(String(o[0])===cur?'on':'')+'" data-var="'+k+'" data-val="'+o[0]+'">'+esc(o[1])+'</button>';}).join('')+'</div>';}
function segPick(k,cur,opts,dis){return '<div class="seg">'+opts.map(function(o){var off=dis&&dis.indexOf(o[0])>=0;return '<button class="'+(o[0]===cur?'on':'')+'" data-var="'+k+'" data-val="'+o[0]+'"'+(off?' disabled':'')+'>'+esc(o[1])+'</button>';}).join('')+'</div>';}
function mac(){return Number(P().macros||0);}
function row(t,d,ctrl,tag){return '<div class="row"><div class="t"><div>'+t+(tag===undefined?TP:tag)+'</div>'+(d?'<div class="d">'+d+'</div>':'')+'</div>'+ctrl+'</div>';}
function legend(){return '<div class="box" style="font-size:12px;color:var(--dim);line-height:1.7"><div class="lab" style="margin:0 0 6px">Where each option lives</div><div>'+TP.replace('margin-left:7px','')+'<br>Saved on the printer. Changing it here, on the screen or in Companion changes it everywhere.</div><div style="margin-top:6px">'+TO+'<br>Part of Orca\'s profiles or this file. It goes into the G-code when you slice.</div><div style="margin-top:6px">'+TT+'<br>Picked in the WarRig panel in Prepare and written into the G-code. Used once.</div></div>';}
function head(t,s){return '<div class="title"><h1 class="h">'+t+'</h1><span class="sub">'+(s||'')+'</span></div>';}
function temp(l,a){if(!a)return '<div class="box"><div class="lab" style="margin:0">'+l+'</div><div class="big">–</div></div>';return '<div class="box"><div class="lab" style="margin:0">'+l+'</div><div class="big">'+a[0]+'°<small> / '+(a[1]||'off')+(a[1]?'°':'')+'</small></div></div>';}
function mins(v){v=Number(v||0);var h=Math.floor(v/60),m=v%60;return (h<10?'0':'')+h+':'+(m<10?'0':'')+m;}
function dur(s){s=Number(s||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+' h '+m+' min':m+' min';}
var VARNAMES={warrig_fastprobe:['Bed mesh',{0:'Stock',1:'Area only',2:'Whole bed'}],warrig_skip_mesh:['Reuse bed mesh: Always'],warrig_smart_mesh:['Reuse bed mesh: If same'],warrig_skip_ztilt:['Z tilt: Skip'],warrig_keep_load:['Keep filament loaded'],warrig_preheat:['Preheat early'],warrig_fast:['Faster print start'],warrig_ztilt_mode:['Z tilt: Before nozzle clean'],warrig_soft_cap:['TPU speed',{0:'Off',50:'50%',70:'70%'}],warrig_soak:['Heat soak',{5:'5 min',10:'10 min',15:'15 min',20:'20 min',30:'30 min'}],warrig_fl_smooth:['First layer bed, smooth',{5:'+5 °C',10:'+10 °C'}],warrig_fl_cool:['First layer bed, cool',{5:'+5 °C',10:'+10 °C'}],warrig_fl_textured:['First layer bed, textured',{5:'+5 °C',10:'+10 °C'}],warrig_chamber_pre:['Chamber pre-heat'],warrig_after:['Leave filament in head',{1:'On',2:'Off'}],warrig_runout:['Runout sensor',{0:'Off',1:'On'}],warrig_quiet:['Quiet mode',{1:'70% speed',2:'Silent'}],warrig_fwretract:['Firmware retraction'],warrig_skew_on:['Skew correction'],warrig_plate_pick:['Build plate',{auto:'Auto',smooth:'Smooth',cool:'Cool',textured:'Textured'}]};
var DEF={warrig_soak:0,warrig_fastprobe:0,warrig_skip_mesh:0,warrig_smart_mesh:0,warrig_skip_ztilt:0,warrig_keep_load:0,warrig_preheat:0,warrig_fast:0,warrig_skip_wipe:0,warrig_ztilt_mode:0,warrig_soft_cap:50,warrig_fl_smooth:0,warrig_fl_cool:0,warrig_fl_textured:0,warrig_chamber_pre:0,warrig_after:2,warrig_runout:1,warrig_quiet:0,warrig_fwretract:0,warrig_skew_on:0,warrig_plate_pick:'auto'};

// ---------------------------------------------------------------- pages
function pOverview(){
 var p=P(),st=p.status||{},i=p.info||{},h='';
 h+=head('Overview','')+'';
 var prt=busy();
 h+='<div class="cols"><div class="colm">';
 h+='<div class="box" style="display:flex;gap:16px;align-items:center"><div style="flex:1;display:flex;flex-direction:column;gap:8px"><div class="lab" style="margin:0">'+esc(st.state==='paused'?'Paused':prt?'Printing':st.state==='complete'?'Finished':'Idle')+'</div><div style="font-size:20px;font-weight:700">'+esc(st.file||'No print running')+'</div>'+(prt?'<div class="bar"><i style="width:'+(st.progress||0)+'%"></i></div><div class="sub" style="font-size:13px"><b style="color:var(--hi)">'+(st.progress||0)+'%</b> done'+(st.layers?' · layer <b style="color:var(--hi)">'+(st.layer||0)+'</b> / '+st.layers:'')+' · '+dur(st.duration)+' printing</div>':'')+'</div>'+(prt?'<div style="display:flex;flex-direction:column;gap:8px">'+(st.state==='paused'?'<button class="btn p" data-act="resume">Resume</button>':'<button class="btn" data-act="pause">Pause</button>')+'<button class="btn r" data-act="cancel">Stop</button></div>':'')+'</div>';
 var obs=(st.objects||[]),prn=st.state==='printing'||st.state==='paused';
 if(prn&&obs.length){var sp=mac()>=53,pl=st.plate||[0,0,270,270],bw=Math.max(50,pl[2]-pl[0]),bh=Math.max(50,pl[3]-pl[1]),S0=180,sc=(S0-8)/Math.max(bw,bh),any=obs.some(function(o){return o.box;});
  h+='<div class="box"><div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><div class="lab" style="margin:0;flex:1">Objects</div><span class="sub">'+(sp?'Speed: only that object changes. ':'')+'Skip can\'t be undone for this print.</span></div><div style="display:flex;gap:12px;align-items:flex-start">';
  if(any){h+='<div style="flex:none"><svg width="'+S0+'" height="'+S0+'" style="display:block;background:var(--bg2,#121417);border:1px solid var(--line);border-radius:8px">';
   for(var g=1;g<8;g++){h+='<line x1="'+(S0*g/8)+'" y1="1" x2="'+(S0*g/8)+'" y2="'+(S0-1)+'" stroke="var(--line)" stroke-opacity=".5"/><line y1="'+(S0*g/8)+'" x1="1" y2="'+(S0*g/8)+'" x2="'+(S0-1)+'" stroke="var(--line)" stroke-opacity=".5"/>';}
   obs.forEach(function(o,i){if(!o.box)return;var w=Math.max(16,(o.box[2]-o.box[0])*sc),hh=Math.max(16,(o.box[3]-o.box[1])*sc),x=4+(o.box[0]-pl[0])*sc,y=4+(pl[3]-o.box[3])*sc;x=Math.min(Math.max(2,x),S0-2-w);y=Math.min(Math.max(2,y),S0-2-hh);
    var c=o.skipped?'#4A4F57':o.now?'#3FB950':'#8A909A';h+='<g><rect x="'+x.toFixed(1)+'" y="'+y.toFixed(1)+'" width="'+w.toFixed(1)+'" height="'+hh.toFixed(1)+'" rx="4" fill="'+c+'" fill-opacity="'+(o.skipped?'.2':'.28')+'" stroke="'+c+'"/><text x="'+(x+w/2).toFixed(1)+'" y="'+(y+hh/2+4).toFixed(1)+'" text-anchor="middle" font-size="12" font-weight="700" fill="'+(o.skipped?'#6A707A':'currentColor')+'">'+(i+1)+'</text></g>';});
   h+='</svg><div class="sub" style="margin-top:4px;font-size:11px"><span style="color:#3FB950">■</span> printing now · <span style="color:#6A707A">■</span> skipped</div></div>';}
  h+='<div style="flex:1;min-width:0">';
  obs.forEach(function(o,i){h+='<div class="kv" style="align-items:center;gap:8px"><span title="'+(o.now?'printing now':'')+'" style="flex:none;width:20px;height:20px;border-radius:10px;background:'+(o.now?'#3FB950':'var(--line)')+';color:'+(o.now?'#0B0D10':'inherit')+';display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:700">'+(i+1)+'</span><span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap'+(o.skipped?';color:var(--t2)':'')+'">'+esc(o.name)+'</span>'
   +(o.skipped?'<span class="sub">skipped</span>':(sp?'<div class="seg">'+[100,75,50,30].map(function(v){return '<button class="'+(o.pct===v?'on':'')+'" data-objspeed="'+esc(o.name)+'" data-val="'+v+'">'+v+'%</button>';}).join('')+'</div>':'')+'<button class="btn" data-skipobj="'+esc(o.name)+'" data-num="'+(i+1)+'">Skip</button>')+'</div>';});
  h+='</div></div></div>';}
 if(S.printer.swap){var sw=S.printer.swap,sl=function(n){return n===16?'external spool':n>=0?'S'+(n+1):'';},stp={later:'Comes later in the print start',change:'Changing the filament (heating, unloading, loading)',flush:'Flushing the new filament'}[sw.step]||'';
  h+='<div class="box"><div class="lab" style="margin:0 0 6px">Filament change</div><div style="font-weight:700">'+(sw.from>=0?esc(sl(sw.from))+' → ':'Loading ')+esc(sl(sw.to))+'</div><div class="sub" style="margin-top:4px">'+esc(stp)+'</div></div>';}
 if(st.bed_wait===1&&st.bed){h+='<div class="box"><div class="lab" style="margin:0 0 6px">Bed cooling</div><div style="font-weight:700">Bed cooling to '+Math.round(st.bed[1]||0)+'° · now '+Math.round(st.bed[0]||0)+'°</div><div class="sub" style="margin-top:4px">The print starts when the bed is down to temperature. To start now, press Skip wait on the printer screen - it keeps cooling while it prints.</div></div>';}
 if(st.soak_left>0){var sm=Math.floor(st.soak_left/60),ss=st.soak_left%60,pc=st.soak_total>0?Math.round(100*(1-st.soak_left/(st.soak_total))):0;h+='<div class="box"><div class="lab" style="margin:0 0 6px">Heat soak</div><div style="font-weight:700">'+sm+':'+(ss<10?'0':'')+ss+' left · then it prints</div><div class="bar" style="margin-top:8px"><i style="width:'+pc+'%"></i></div></div>';}
 h+='<div class="grid g3">'+temp('Nozzle',st.nozzle)+temp('Bed',st.bed)+temp('Chamber',st.chamber)+'</div>';
 h+=boxChips();
 h+=lastNotice();
 h+='</div><div class="cola">';
 var on=[];for(var k in VARNAMES){var v=V(k);if(v===undefined)continue;if(String(v)!==String(DEF[k])){var n=VARNAMES[k];on.push([n[0],n[1]?(n[1][v]||v):(k==='warrig_chamber_pre'?v+'°':'On')]);}}
 h+='<div class="box"><div class="h" style="font-size:18px;margin-bottom:6px">Changed on the printer</div>'+(on.length?on.map(function(x){return '<div class="kv"><span style="color:var(--t2)">'+esc(x[0])+'</span><b>'+esc(x[1])+'</b></div>';}).join(''):'<div class="sub">Nothing. The printer prints like stock.</div>')+'<button class="btn p" style="width:100%;margin-top:10px" data-go="start">Edit printer options</button></div>';
 var hev=p.health;
 if(hev){var hd=new Date((hev.t||0)*1000);h+='<div class="box"><div class="lab" style="margin:0 0 6px">Printer health · last 7 days</div><div style="white-space:pre-line;font-size:13px;line-height:1.5">'+esc(hev.msg||'')+'</div><div class="sub" style="margin-top:6px">Weekly report from the printer, '+hd.toLocaleDateString()+'. More on the printer: Care &gt; Health.</div></div>';}
 var cl=p.clients||{},app=cl.app&&(Date.now()/1000-cl.app.t)<150;
 h+='<div class="box"><div class="lab" style="margin:0 0 4px">Versions</div><div class="kv"><span>WarRig</span><b>'+esc(i.version||'?')+'</b></div><div class="kv"><span>Print macros</span><b>V1 (rev '+esc(p.macros||'?')+')</b></div><div class="kv"><span>Printer firmware</span><b>'+esc(i.fw||'?')+'</b></div>'+(function(){var nd=Number((p.conf||{}).nozzle_d||0);return [2,4,6,8].indexOf(nd)>=0?'<div class="kv"><span>Nozzle</span><b>'+(nd/10).toFixed(1)+' mm · '+(Number((p.conf||{}).nozzle_t||0)?'tungsten carbide':'hardened steel')+'</b></div>':'';})()+'<div class="kv"><span>Companion</span><b>'+(app?'online':'not open')+'</b></div></div>';
 h+='<div class="box"><div class="lab" style="margin:0 0 6px">This print</div><div class="sub" style="margin-bottom:8px">Bed mesh, Z tilt, reload, after the print and colour-to-slot for the next print are picked in the WarRig panel in Prepare. They are written into the G-code when you slice.</div><button class="btn" style="width:100%" data-act="open_panel">Open the WarRig panel in Prepare</button></div>';
 h+='</div></div>';return h;}
function grams(i){var g=V('warrig_spool_g'+i);if(g===undefined||g===null||Number(V('warrig_spool_track'))===0)return '';g=Number(g);var lo=g<150;return '<div class="sub" style="'+(lo?'color:var(--warn);font-weight:600':'')+'">'+Math.round(g)+' g left</div>';}
function extSlot(){var b=P().box||{},e=(b.slots||[]).filter(function(s){return s.slot===16;})[0]||null,v=P().vars||{};
 var inHead=String(v.last_load_slot||'')==='slot16'&&b.head!==0;
 return {s:e,head:inHead,txt:inHead?'Loaded':e&&e.material?'On the side holder':'Not set'};}
function extChip(){var x=extSlot(),s=x.s||{};return '<div class="slot'+(x.head?' on':'')+'"><span class="dot" style="background:'+esc(s.color||'#333')+'"></span><div style="min-width:0"><div style="font-weight:700;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="'+esc(s.code||'')+'">EXT · '+esc(s.name||s.material||'—')+'</div><div class="sub" style="'+(x.head?'color:var(--tt)':'')+'">'+x.txt+'</div>'+(x.s?grams(16):'')+'</div></div>';}
function boxChips(){var b=P().box||{};var sl=(b.slots||[]).filter(function(s){return s.slot<16;});
 var h='<div class="box"><div style="display:flex;align-items:center;gap:10px"><div class="lab" style="margin:0">BOX</div><div style="flex:1"></div><span class="sub">'+(b.head===1?'Head sensor: filament':b.head===0?'Head sensor: empty':'')+(b.dry_left?' · drying '+esc(b.dry_mat)+', '+b.dry_left+' min left':'')+'</span></div>';
 if(!sl.length)return h+'<div class="sub" style="padding:8px 0">No BOX connected.</div><div class="grid g4" style="margin-top:6px">'+extChip()+'</div></div>';
 h+='<div class="grid g4" style="margin-top:10px">'+sl.map(function(s){var on=s.slot===b.loaded;return '<div class="slot'+(on?' on':'')+'"><span class="dot" style="background:'+esc(s.color||'#333')+'"></span><div style="min-width:0"><div style="font-weight:700;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="'+esc(s.code||'')+'">S'+(s.slot+1)+' · '+esc(s.name||s.material||'—')+'</div><div class="sub" style="'+(on?'color:var(--tt)':'')+'">'+(s.state===2?'Loaded':s.state===1?'In the box':'Empty')+'</div>'+grams(s.slot)+'</div></div>';}).join('')+extChip()+'</div></div>';return h;}
function lastNotice(){var lp=S.plugin.last_print||{},h='';
 if(S.plugin.expect)h+='<div class="box"><div class="lab" style="margin:0 0 6px">Last print</div><span class="pill warn">Sent · waiting for the print to start</span></div>';
 else if(lp.t){var u=lp.used||{},c=lp.chosen,nm=String(lp.file||'print').replace(/\.gcode(\.3mf)?$/i,'');
  var MH={probe:'Probed',once:'Probed once (no saved mesh)',saved:'Saved mesh',reuse:'Smart mesh reused'};
  function ch(k,m,def){if(!c)return '<span class="sub">Printer</span>';var x=c[k];return x===null||x===undefined?'<span class="sub">Printer</span>':m[x];}
  var rows=[['Bed mesh',ch('mesh',{1:'Probe',0:'Use saved'}),MH[u.mesh_how]||u.mesh_how],['Z tilt',ch('ztilt',{1:'Level',0:'Skip'}),u.ztilt?'Levelled':'Skipped'],
   ['Filament',ch('reload',{1:'Reload',0:'Keep'}),u.reload?'Reloaded':'Kept'],['After',ch('after',{1:'Leave in head',2:'Back to tube'}),u.after===1?'Leave in head':'Back to tube']];
  if(lp.plate)rows.push(['Plate','<span class="sub">Screen</span>',lp.plate]);
  h+='<div class="box"><div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><div class="lab" style="margin:0;flex:1">Last print</div>'+(!lp.from_orca?'<span class="pill ok">Started on the printer</span>':lp.diffs&&lp.diffs.length?'<span class="pill warn">Not quite as set</span>':'<span class="pill ok">Applied</span>')+'</div>';
  h+='<div style="font-weight:700;margin-bottom:4px">'+esc(nm)+'</div>';
  h+='<div class="kv sub"><span style="flex:1">&nbsp;</span><span style="width:140px">You set</span><span style="width:190px">Printer used</span></div>';
  rows.forEach(function(r){h+='<div class="kv"><span style="flex:1;color:var(--t2)">'+r[0]+'</span><span style="width:140px">'+r[1]+'</span><b style="width:190px">'+esc(r[2])+'</b></div>';});
  (lp.diffs||[]).forEach(function(x){h+='<div class="sub" style="color:var(--warn);margin-top:4px">'+esc(x)+'</div>';});
  h+='<div class="sub" style="margin-top:6px">Started '+new Date(lp.t*1000).toLocaleString([], {weekday:'short',hour:'2-digit',minute:'2-digit'})+(lp.rev?' · macros rev '+esc(lp.rev):'')+'</div></div>';}
 var a=P().ack||{},lr=S.plugin.last_request||{};
 if(lr.id&&lr.map&&Object.keys(lr.map).length){var mine=a.id===lr.id;
  h+='<div class="box"><div class="lab" style="margin:0 0 6px">Colour-to-slot</div>'+(mine?(a.result==='applied'?'<span class="pill ok">Applied</span>':'<span class="pill bad">Refused: '+esc(a.reason||'')+'</span>'):'<span class="pill warn">Waiting for the printer</span>')+'</div>';}
 return h;}
var MODES=['Stock','Quick','Fastest','Custom'];
function pStart(){var d=busy(),h=head('Before print','Printer defaults for every print. Off = like stock.');
 var sm=Number(V('warrig_start_mode')||0);
 h+='<div class="cols"><div class="colm"><div class="lab">Start mode</div><div class="card">';
 var lo=Number(((S.printer.conf||{}).lights_off)||0),qu=Number(V('warrig_quiet')||0),pre=Number(V('warrig_preheat')||0),su=(sm===0&&!qu&&!pre&&!lo)?'A - Standard':(sm===1&&pre&&!qu&&!lo)?'B - Fast':(sm===0&&qu===1&&lo&&!pre)?'C - Quiet':'Your own settings';
 h+=row('Setup','Picked in the setup wizard on the printer. A: every print starts the full way. B: shorter print start for everyday PLA and PETG. C: slower and quieter, for prints at night.','<b>'+esc(su)+'</b>','');
 h+=row('Start mode on the printer','Stock, Quick and Fastest are picked on the printer screen (Settings &gt; Print options), because Quick and Fastest can restart Klipper. Changing a switch below makes it Custom.','<b>'+esc(MODES[sm]||'Stock')+'</b>','');
 h+='</div><div class="lab">Bed &amp; levelling</div><div class="card">';
 h+=row('Build plate','Auto uses the plate picked in Orca. Any other choice wins over the file.',segVar('warrig_plate_pick',[['auto','Auto'],['smooth','Smooth'],['textured','Textured'],['cool','Cool']]));
 h+=row('Bed mesh','Stock: the width of the print, the full depth. Area only: only where the print is, quicker moves. Whole bed: every point on the bed.',segVar('warrig_fastprobe',[[0,'Stock (print width)'],[1,'Area only'],[2,'Whole bed']]));
 var ru=Number(V('warrig_skip_mesh'))===1?2:Number(V('warrig_smart_mesh'))===1?1:0,zt=Number(V('warrig_skip_ztilt'))===1?2:Number(V('warrig_ztilt_mode'))===1?1:0;
 h+=row('Reuse bed mesh','No: probes the bed every print (stock). If same: same plate, bed and print area - reuses it. Always: never probes, uses the saved mesh.',segPick('warrig_reuse_mesh',ru,[[0,'No'],[1,'If same'],[2,'Always']]));
 h+=row('Z tilt','Every print levels the gantry (stock). Before nozzle clean: every print, one homing less. Skip: never, only when you run it.',segPick('warrig_ztilt',zt,[[0,'Every print'],[1,'Before nozzle clean'],[2,'Skip']],mac()&&mac()<36?[1]:null));
 h+=row('Faster probing moves',build()&&build()<62?'Needs a newer WarRig on the printer':'Probe points 250 mm/s, Z tilt 300 mm/s (stock 100 / 150). Restarts Klipper (about 30 s), asks first.',swConf('tw_moves',0,d||(build()&&build()<62)));
 h+='</div><div class="lab">Filament &amp; heating</div><div class="card">';
 if(build()>=117){var kh=Number(V('warrig_keep_load'))===1;h+=row('Keep filament in head','On: stays in the head between prints, no reload. Off: back to the tube after a print, reloads at the next (stock).',sw(kh,'data-var="warrig_keephead" data-val="'+(kh?0:1)+'"'));}
 else h+=row('Keep filament loaded','Skips the reload and flush when the right slot is already in the head',swVar('warrig_keep_load'));
 var fs=Number(V('warrig_fast'))===1;
 h+=row('Faster print start','Quicker heating and homing, and no nozzle wipe when nothing was loaded. Off = factory timings.',sw(fs,'data-var="warrig_faststart" data-val="'+(fs?0:1)+'"'));
 h+=row('Preheat early','Heats the bed while the Start print page is open on the screen',swVar('warrig_preheat'));
 h+=row('Heat soak',mac()&&mac()<44?'Needs the newest WarRig print macros':'Waits with a hot chamber before probing - only prints that heat the chamber (ABS, ASA, PC, PA). Off = prints as soon as it is hot (stock).',segVar('warrig_soak',[[0,'Off'],[5,'5 min'],[10,'10'],[15,'15'],[20,'20'],[30,'30']]));
 h+='</div></div><div class="cola">'+legend();
 h+='<div class="box"><div class="h" style="font-size:17px">Plate Z offsets'+TP+'</div><div class="sub" style="margin:2px 0 6px">Added to the saved Z offset for that plate, in mm.</div>';
 ['smooth','textured','cool'].forEach(function(k){var v=Number(V('warrig_pz_'+k)||0);h+='<div class="kv" style="align-items:center"><span style="text-transform:capitalize">'+k+'</span><input class="n" type="number" step="0.005" min="-0.5" max="0.5" value="'+v.toFixed(3)+'" data-pz="'+k+'"></div><div class="kv" style="align-items:center"><span class="sub">First layer bed</span>'+segVar('warrig_fl_'+k,[[0,'+0'],[5,'+5 °C'],[10,'+10 °C']])+'</div>';});
 h+='</div><button class="btn" data-act="stock"'+(d?' disabled':'')+'>Turn everything off (like stock)</button>';
 h+='</div></div>';return h;}
function pDuring(){var h=head('During print','Printer defaults. Off = like stock.');
 h+='<div class="cols"><div class="colm"><div class="lab">While printing</div><div class="card">';
 h+=row('Quiet mode','70% speed: slower, with softer corners. Silent: 70% and quiet X/Y motors (print macros revision 42 - test it first).',segPick('warrig_quiet',Number(V('warrig_quiet')||0),[[0,'Off'],[1,'70% speed'],[2,'Silent']],mac()&&mac()<42?[2]:null));
 h+=row('Runout sensor','The toolhead sensor pauses the print when filament runs out',swVar('warrig_runout'));
 h+=row('Power-loss resume','Saves the position every 10 s; after a power cut the screen offers to resume',swConf('plr',1));
 h+=row('Firmware retraction','Retraction tuned on the printer. Orca\'s printer profile must use firmware retraction (G10/G11).',swVar('warrig_fwretract'));
 h+=row('TPU speed','TPU, TPE and PEBA slow down by themselves. Off = the slicer\'s speed.',segVar('warrig_soft_cap',[[50,'50%'],[70,'70%'],[0,'Off']]));
 h+=row('Skew correction',V('warrig_skew_measured')?'Loads the measured skew at every print start':'Measure it first on the printer: Toolbox > Tuning > Skew correction',swVar('warrig_skew_on',!V('warrig_skew_measured')&&Number(V('warrig_skew_on'))!==1));
 h+=row('Timelapse',hasC('timelapse')||build()>=58?'The printer\'s own timelapse, for every print':'Needs a newer WarRig on the printer',swConf('timelapse',0,build()&&build()<58));
 h+=row('Chamber pre-heat','For beds of 90 °C and more when the file asks for no chamber heat',segVar('warrig_chamber_pre',[[0,'Off'],[45,'45°'],[50,'50°'],[55,'55°'],[60,'60°']]));
 h+='</div><div class="lab">Input shaper'+TP+'</div>'+shaperBox();
 h+='</div><div class="cola">'+legend()+'</div></div>';return h;}
function pAfter(){var h=head('After print','Printer defaults. Off = like stock.');
 h+='<div class="cols"><div class="colm"><div class="lab">When the print finishes</div><div class="card">';
 var lh=Number(V('warrig_after'))===1;
 if(build()>=117){var kh2=Number(V('warrig_keep_load'))===1;h+=row('Keep filament in head','On: stays in the head between prints, no reload. Off: back to the tube (stock). Same switch as in Before print.',sw(kh2,'data-var="warrig_keephead" data-val="'+(kh2?0:1)+'"'));}
 else h+=row('Leave filament in head','Off = back to the tube (stock)',sw(lh,'data-var="warrig_after" data-val="'+(lh?2:1)+'"'));
 h+=row('Light off after print','Turns the chamber light off',swConf('lights_off',0));
 h+='</div>';
 h+='</div><div class="cola">'+legend()+'</div></div>';return h;}
function shaperBox(){var sh=P().shaper||{},x=sh.x||['',0],y=sh.y||['',0],have=Number(x[1])>0||Number(y[1])>0;
 function ax(l,a){return '<div class="box" style="flex:1;min-width:140px"><div class="lab" style="margin:0">'+l+'</div><div class="big" style="font-size:24px">'+(Number(a[1])>0?esc(String(a[0]).toUpperCase())+' · '+Number(a[1]).toFixed(1)+' Hz':'–')+'</div></div>';}
 return '<div style="display:flex;gap:12px;flex-wrap:wrap">'+ax('X axis',x)+ax('Y axis',y)+'<div class="box" style="flex:1;min-width:140px"><div class="lab" style="margin:0">Max acceleration</div><div class="big" style="font-size:24px">'+(sh.max_accel?esc(sh.max_accel)+' <small>mm/s²</small>':'–')+'</div></div></div><div class="sub">'+(have?'Saved on the printer. Measure again on the screen: Toolbox &gt; Tuning &gt; Input shaper.':'Nothing measured yet. Measure it on the screen: Toolbox &gt; Tuning &gt; Input shaper.')+'</div>';}
function pAir(){var f=P().fans||{},st=P().status||{},m=Number(C('air_mode',0)),old=build()&&build()<58,h=head('Air system','Like the stock air system. Shared with the printer screen.');
 var notes=['Auto: the print and the printer decide, like stock.','Cooling: polar cooler on, circulation off. For PLA and PETG.','Heating: circulation on, polar cooler off. Keeps the chamber warm for ABS and ASA.','Off: polar cooler, circulation and chamber heater off.'];
 function fan(n,o,rpm){if(!o)return '';return '<div class="slot" style="flex-direction:column;align-items:flex-start;gap:2px"><b style="font-size:13px">'+n+'</b><div class="big" style="font-size:26px">'+o.pct+'%</div><div class="sub">'+(o.rpm!==undefined?o.rpm+' rpm':rpm||'')+'</div></div>';}
 h+='<div class="cols"><div class="colm">';
 if(old)h+='<div class="pill warn">The air system needs a newer WarRig on the printer.</div>';
 h+='<div class="box"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><div style="flex:1;min-width:200px"><div>Mode'+TP+'</div><div class="sub">'+notes[m]+'</div></div><div class="seg">'+['Auto','Cooling','Heating','Off'].map(function(n,i){return '<button class="'+(i===m?'on':'')+'" data-air="'+i+'"'+(old?' disabled':'')+'>'+n+'</button>';}).join('')+'</div></div></div>';
 h+='<div class="lab">Fans</div><div class="grid g4">'+fan('Part',f.part)+fan('Side',f.side)+fan('Circulation',f.circulation,'')+fan('Exhaust',f.exhaust)+fan('Hotend',f.hotend)+fan('Board',f.board,f.board&&f.board.temp!==undefined?'computer '+f.board.temp+'°':'')+'</div>';
 h+='<div class="card">'+row('Polar cooler','Can be switched by hand after picking a mode',sw(f.polar&&f.polar.pct>0,'data-polar="'+(f.polar&&f.polar.pct>0?0:1)+'"',old||!f.polar),'')+row('Chamber',st.chamber?st.chamber[0]+'° now, target '+(st.chamber[1]||'off')+(st.chamber[1]?'°':''):'No chamber heater found','','')+'</div>';
 h+='</div><div class="cola">'+legend()+'<div class="box sub">Picking a mode sends the same commands as the printer screen. Fan speeds during a print still come from Orca\'s filament cooling settings.</div></div></div>';return h;}
function pBox(){var b=P().box||{},h=head('Filament &amp; BOX','Live from the printer');
 h+='<div class="cols"><div class="colm">'+boxChips();
 if(mac()>=60){var xe=extSlot(),xt=String(((xe.s||{}).type)||'').toUpperCase(),xsoft=xt.indexOf('TPU')>=0,xtemp=xsoft?225:xt.indexOf('PETG')>=0?240:(xt.indexOf('ABS')>=0||xt.indexOf('ASA')>=0)?250:220,xbusy=busy();
  h+='<div class="box"><div style="display:flex;align-items:center;gap:10px"><div style="flex:1"><div class="h" style="font-size:18px">External spool</div><div class="sub" style="margin-top:2px">Pull back: heats to '+xtemp+'°C and pulls the filament 100 mm back out of the extruder gears, no cut'+(xsoft?', slowly for TPU':'')+'. Then pull it out of the top by hand. Also for a cold pull.</div></div><button class="btn" data-act="extretract" data-temp="'+xtemp+'" data-soft="'+(xsoft?1:0)+'"'+(xbusy?' disabled':'')+'>Pull back</button></div></div>';}
 var f=S.plugin.filaments||[],sl=(b.slots||[]).filter(function(s){return s.slot<16||(s.slot===16&&s.material);});
 h+='<div class="box"><div class="h" style="font-size:18px">Match to Orca filaments</div><div class="sub" style="margin:2px 0 8px">Pick the filaments in Prepare. The slot for each colour can be sent with the print from the WarRig panel.</div><table><tr><th>Orca filament</th><th>Best BOX match</th><th>Status</th></tr>';
 f.forEach(function(x,i){var best=null;sl.forEach(function(s){if(s.state<1&&s.slot!==16)return;var st=String(s.type||s.material||'').toUpperCase(),sm=st&&String(x.type||'').toUpperCase()===st;var sc=(s.color||'').toUpperCase()===(x.color||'').toUpperCase();var score=(sm?2:0)+(sc?1:0);if(score&&(!best||score>best.score))best={s:s,score:score};});
  h+='<tr><td><span class="dot" style="display:inline-block;width:12px;height:12px;vertical-align:-1px;border-width:1px;background:'+esc(x.color)+'"></span> '+(i+1)+' · '+esc(x.name)+'</td><td>'+(best?(best.s.slot===16?'EXT':'S'+(best.s.slot+1))+' · '+esc(best.s.name||best.s.material):'—')+'</td><td>'+(!best?'<span style="color:var(--tt);font-weight:600">Not in the BOX</span>':best.score===3?'<span style="color:var(--ok);font-weight:600">Matches</span>':'<span style="color:var(--tt);font-weight:600">'+(best.score===2?'Colour differs':'Material differs')+'</span>')+'</td></tr>';});
 if(!f.length)h+='<tr><td colspan="3" class="sub">Open Prepare once so the plugin can see your filaments.</td></tr>';
 h+='</table></div><div class="lab">Options</div><div class="card">'+row('Turn spools while drying','Only runs with every slot unloaded',swConf('dry_roll',0))
 +row('Track spool weight','Keeps the grams left on each spool: set it once on the printer (Filament &gt; Edit slot), then every print takes off what it used',swVar('warrig_spool_track'))
 +row('Spoolman','When Moonraker has Spoolman, a linked slot takes its weight from Spoolman and books what each print used',swVar('warrig_spoolman'))+'</div></div>';
 h+='<div class="cola"><div class="box"><div class="lab" style="margin:0">Drying</div><div class="big" style="font-size:26px">'+(b.dry_left?esc(b.dry_mat)+' · '+b.dry_left+' min':'Not drying')+'</div><div class="sub">Start drying on the printer screen or in Companion.</div></div>'+legend()+'</div></div>';return h;}
function pPresets(){var h=head('Presets &amp; night mode','Shared with the printer screen and Companion'),d=!hasC('nm_on');
 h+='<div class="cols"><div class="colm"><div class="lab">Preheat presets'+TP+'</div><div class="card" style="padding:4px 16px"><table><tr><th>Preset</th><th>Nozzle °C</th><th>Bed °C</th><th>Chamber °C</th></tr>';
 for(var n=0;n<4;n++){h+='<tr><td>Preset '+(n+1)+'</td>'+['n','b','c'].map(function(x){return '<td><input class="n" type="number" min="0" value="'+esc(C('pre'+n+'_'+x,''))+'" data-confnum="pre'+n+'_'+x+'"></td>';}).join('')+'</tr>';}
 h+='</table></div><div class="lab">Night mode</div><div class="card">';
 h+=row('Night mode','Quieter fans, lights and screen between set times',swConf('nm_on',0));
 h+=row('From / to','','<span><input class="n" type="time" value="'+mins(C('nm_from',1320))+'" data-conftime="nm_from"> to <input class="n" type="time" value="'+mins(C('nm_to',420))+'" data-conftime="nm_to"></span>','');
 h+=row('Part fan limit','%','<input class="n" type="number" min="0" max="100" value="'+esc(C('nm_fan',60))+'" data-confnum="nm_fan">','');
 h+=row('Chamber and side fan limit','%','<input class="n" type="number" min="0" max="100" value="'+esc(C('nm_aux',40))+'" data-confnum="nm_aux">','');
 h+=row('Lights off','',swConf('nm_lights',1),'');
 h+=row('Screen brightness','%','<input class="n" type="number" min="5" max="100" value="'+esc(C('nm_bri',20))+'" data-confnum="nm_bri">','');
 h+=row('Beeps stay on','',swConf('nm_beep',1),'');
 h+='</div></div><div class="cola">'+legend()+'<div class="box sub">Temperatures are held to the printer\'s own limits. If the printer has to lower one, it changes here too.</div></div></div>';return h;}
function pSystem(){var d=busy(),h=head('System','Changed only while the printer is idle. Off = like stock.');
 h+='<div class="cols"><div class="colm"><div class="lab">Tweaks</div><div class="card">';
 h+=row('Small system log','Caps the log at 50 MB (stock 500 MB). Older log entries are deleted. On by default.',swConf('tw_log',build()>=59?1:0,d));
 h+=row('Wi-Fi always awake','Wi-Fi power save off. On by default.',swConf('tw_wifi',build()>=59?1:0,d));
 h+=row('Klipper priority','Klipper runs ahead of the other programs',swConf('tw_klip',0,d));
 if(build()>=116){var bf=Number(C('tw_fan',0));bf=bf<=0?0:bf===1?40:bf<=30?25:bf<=50?40:60;h+=row('Board fan',(build()>=121?'Stock: full speed whenever the Z motors are on, so always. Quiet: full when printing, heating or the extruder motor is on; when idle it speeds up if the printer gets warm (from 50°C, full at 65°C). It never stops. Switching between Stock and a level restarts Klipper (about 30 s) and asks first; another level needs no restart.':build()>=119?'Stock: full speed whenever the Z motors are on, so always. Quiet: full when printing, heating or the extruder motor is on; when idle it speeds up if the printer gets warm (from 50°C, full at 65°C). It never stops. Restarts Klipper (about 30 s), asks first.':'Stock: full speed whenever the Z motors are on, so always. Quiet: lower when idle, full when the nozzle, bed or chamber heats or the extruder runs. Restarts Klipper (about 30 s), asks first.'),'<div class="seg">'+[[0,'Stock'],[25,'25%'],[40,'40%'],[60,'60%']].map(function(o){return '<button class="'+(bf===o[0]?'on':'')+'" data-boardfan="'+o[0]+'"'+(d?' disabled':'')+'>'+o[1]+'</button>';}).join('')+'</div>');}
 h+=row('Motor tuning (TMC)','X and Y drivers, restarts Klipper (about 30 s)',swConf('tw_tmc',0,d));
 h+=row("Maker's cloud link off",build()&&build()<58?'Needs a newer WarRig on the printer':'Stops the maker\'s own remote link. WarRig Companion, the slicer and Tailscale keep working.',swConf('tw_tun',0,d||(build()&&build()<58)));
 h+='</div><div class="lab">Printer sounds</div><div class="card">';
 var ns=mac()&&mac()<42;
 h+=row('Stock beeps','Homing, print end, cancel',swConf('beep',1));
 h+=row('Print done',ns?'Needs a newer WarRig on the printer':'Three short beeps',swConf('snd_done',0,ns));
 h+=row('Filament runout',ns?'Needs a newer WarRig on the printer':'Beeps until someone touches the screen',swConf('snd_runout',0,ns));
 h+=row('Error',ns?'Needs a newer WarRig on the printer':'A long beep',swConf('snd_error',0,ns));
 h+='</div><div class="lab">Backups &amp; screen</div><div class="card">';
 h+=row('Back up after changes','Config backup on the printer',swConf('bk_auto',0));
 h+=row('Copy backups to USB','',swConf('bk_usb',0));
 h+=row('Screen brightness','Applied at the next printer start','<input class="n" type="number" min="5" max="100" value="'+esc(C('brightness',100))+'" data-confnum="brightness">');
 h+='</div></div><div class="cola">'+legend()+'<div class="box sub">'+(d?'<b style="color:var(--tt)">A print is running, so these are locked.</b> ':'')+'The printer won\'t change these while printing and switches them back.</div></div></div>';return h;}
function codeBox(){return '<span style="display:flex;gap:6px;flex-wrap:wrap"><input class="tx" id="acode" value="" placeholder="WR-4TC7" style="width:110px;text-transform:uppercase"><button class="btn p" data-act="paircode">Enter</button></span>';}
function pSettings(){var pl=S.plugin,h=head('Plugin settings','');
 h+='<div class="cols"><div class="colm"><div class="lab">Printer</div><div class="card">';
 h+=row('Printer address','Moonraker on your home network, or a WarRig Link','<span style="display:flex;gap:6px;flex-wrap:wrap"><input class="tx" id="host" value="'+esc(pl.host_text||'')+'" placeholder="192.168.0.66"><button class="btn" data-act="orcahost">Use Orca\'s</button><button class="btn p" data-act="savehost">Save</button></span>','');
 h+=row('Access code',(P().auth?'<b style="color:var(--warn)">'+esc(P().error||'')+'</b> ':'')+'Only if the access code is on (printer: Settings &gt; Network &gt; Access code). Also fills in OrcaSlicer\'s API Key box.',codeBox()+(pl.has_key&&!P().auth?' <span class="pill ok">Paired</span>':''),'');
 h+=row('Moonraker API key','Only if your printer needs one','<span style="display:flex;gap:6px"><input class="tx" id="apikey" type="password" value="" placeholder="'+(pl.has_key?'saved':'none')+'"><button class="btn" data-act="savekey">Save</button></span>','');
 h+='</div><div class="lab">OrcaSlicer</div><div class="card">';
 h+=row('Set up OrcaSlicer for WarRig','Puts WarRig\'s start G-code and the WR plate in the printer profile, and turns on the WarRig step and object labels in the process profile. Your own profiles are saved straight away.','<button class="btn p" data-act="setup">Set up</button>','');
 var c=pl.checks||{};
 function st(on,saved,okTxt){if(!on)return '<span class="pill warn">Missing</span>';if(saved===false)return '<span class="pill warn">Not saved</span>';return '<span class="pill ok">'+okTxt+'</span>';}
 function sd(on,saved,txt){return on&&saved===false?txt+'. Not saved yet: save the profile in OrcaSlicer or press Set up again, or it goes when OrcaSlicer restarts.':txt;}
 h+=row('Printer profile start G-code',c.start?sd(true,c.start_saved,'WarRig start G-code is in "'+esc(c.printer)+'"'):'Not set up yet',st(c.start,c.start_saved,'OK'),'');
 h+=row('WarRig step in the process profile',c.step?sd(true,c.step_saved,'This print\'s choices and the read-back are added when you slice'):'Not set up yet',st(c.step,c.step_saved,'OK'),'');
 h+=row('Object labels',sd(c.labels,c.labels_saved,'Skip object and the print-area bed mesh need them'),c.labels?st(true,c.labels_saved,'On'):'<span class="pill warn">Off</span>','');
 h+='</div><div class="lab">Plugin</div><div class="card">';
 h+=row('Show notices','After slicing and when the printer answers',sw(pl.notices,'data-plugin="notices" data-val="'+(pl.notices?0:1)+'"'),'');
 var u=pl.upd||{},ut;
 if(u.installed)ut='<span class="pill ok">'+esc(u.installed)+' installed</span>';
 else if(u.newer)ut='<button class="btn p" data-act="update_now">Update to '+esc(u.latest)+'</button>';
 else ut='<button class="btn" data-act="update_check">Check now</button>';
 var ud=u.installed?'Restart OrcaSlicer to use the new version.':u.error?esc(u.error):u.newer?'A newer WarRig plugin is on GitHub. It downloads, checks the file and keeps your settings; it starts after a restart.':(u.checked?'Plugin '+esc(pl.version)+' is the newest. Last checked '+new Date(u.checked*1000).toLocaleString([], {weekday:'short',hour:'2-digit',minute:'2-digit'})+'.':'Plugin '+esc(pl.version)+'.');
 h+=row('Plugin updates',ud,ut,'');
 h+=row('Check for updates','Once a day, from the WarRig plugin\'s GitHub releases. Asks before installing.',sw(pl.updates,'data-plugin="updates" data-val="'+(pl.updates?0:1)+'"'),'');
 h+='</div></div><div class="cola"><div class="box" style="text-align:center"><svg width="64" height="64" viewBox="0 0 64 64"><path d="M32 3l25 14.5v29L32 61 7 46.5v-29z" fill="none" stroke="#FF7A1A" stroke-width="3.5" stroke-linejoin="round"/><text x="32" y="40" text-anchor="middle" font-family="Segoe UI,sans-serif" font-weight="800" font-style="italic" font-size="20" fill="#FF7A1A">WR</text></svg><div class="h" style="font-size:20px">WarRig for OrcaSlicer</div><div class="sub">Plugin '+esc(pl.version)+' · WarRig Link api 2<br>Needs OrcaSlicer 2.5 or newer</div></div><div class="box sub">Home network only. OrcaSlicer asks once to let the plugin reach your printer; after changing the address, restart OrcaSlicer.</div></div></div>';return h;}
function pStopped(p){var k=p.stop;
 return '<div class="center"><div class="box" style="width:560px;padding:26px;display:flex;flex-direction:column;gap:12px;border-color:var(--warn)"><div class="h" style="font-size:28px;color:var(--warn)">'+esc(k.title)+'</div><div style="font-weight:600">'+esc(k.why)+'</div><div style="color:var(--t2)">'+esc(k.todo)+(k.kind===1?' If it happens again, save a diagnostic log on the printer.':'')+' A print that was running can be resumed on the printer screen after the restart.</div><div class="sub">Printer message: '+esc(k.msg||'-')+'</div>'+
 '<div style="display:flex;gap:8px">'+(k.kind===1?'<button class="btn p" data-act="fwrestart">Restart the printer</button>':'')+'<button class="btn" data-act="poll">Check again</button></div></div></div>';}
function pNotWarrig(){var p=P(),e=p.ok===false;if(e&&p.stop)return pStopped(p);
 return '<div class="center"><div class="box" style="width:540px;padding:26px;display:flex;flex-direction:column;gap:12px"><div class="h" style="font-size:28px">'+(S.plugin.host?(e?'Can\'t reach the printer':p.stock_screen?'The printer is on the stock screen':'This printer isn\'t running WarRig'):'Welcome to WarRig')+'</div><div style="color:var(--t2)">'+(S.plugin.host?(e?esc(p.error||'')+' WarRig options are locked and your G-code is left as Orca makes it.':(p.stock_screen?'WarRig is switched off on the printer, so WarRig options are locked and your G-code is sent exactly as OrcaSlicer makes it. Switch WarRig back on at the printer to unlock them (it can take up to 3 minutes to show here).':'WarRig options stay locked, and your G-code is sent exactly as OrcaSlicer makes it.')):'Type your printer\'s address (on the printer: Settings &gt; Network) and press Save, then restart OrcaSlicer once. Or add it in OrcaSlicer (Wi-Fi icon next to the printer, Octo/Klipper) and restart: the plugin finds it there.')+'</div>'+
 (S.plugin.host?'<div class="chk">'+(e?'✗':'✓')+' Printer at '+esc(S.plugin.host_text)+'</div><div class="chk">'+(e?'–':'✓')+' Moonraker answering</div><div class="chk">'+(e?'–':'✗')+(p.stock_screen?' WarRig screen running (stock screen is on)':' WarRig on the printer')+'</div>':'')+
 '<div style="display:flex;gap:8px;flex-wrap:wrap"><input class="tx" id="host" value="'+esc(S.plugin.host_text||'')+'" placeholder="192.168.0.66 or warrig://link…"><button class="btn" data-act="orcahost">Use Orca\'s</button><button class="btn p" data-act="savehost">Save</button><button class="btn" data-act="poll">Check again</button></div>'+(S.plugin.restart?'<div class="pill warn">Restart OrcaSlicer once so the plugin may reach this address.</div>':'')+(p.auth?'<div style="color:var(--t2)">Access code (printer: Settings &gt; Network)</div>'+codeBox():'')+'</div></div>';}
var PAGES={overview:pOverview,start:pStart,during:pDuring,after:pAfter,box:pBox,presets:pPresets,system:pSystem,air:pAir,settings:pSettings};
var lastErr="";function jserr(e){var t=String(e&&e.stack||e);if(t===lastErr)return;lastErr=t;try{send({cmd:"jserr",msg:t});}catch(x){}}
window.addEventListener("error",function(ev){jserr(ev.error||ev.message);});
function render(){try{render0();}catch(e){jserr(e);}}
function render0(){var p=P(),m=document.getElementById('main');
 document.getElementById('ver').textContent='Plugin '+(S.plugin.version||'');
 var sy=document.getElementById('sync'),ss=document.getElementById('syncsub');
 if(!S.plugin.host){sy.textContent='No printer yet';ss.textContent='';}
 else if(p.ok===false&&p.error==='Not checked yet.'){sy.innerHTML='<span style="color:var(--dim)">Connecting…</span>';ss.textContent='';}
 else if(p.ok===false){sy.innerHTML='<span style="color:var(--warn)">'+(p.stop?'Printer stopped':'Printer offline')+'</span>';ss.textContent=p.error||'';}
 else if(!p.warrig){sy.innerHTML='<span style="color:var(--warn)">'+(p.stock_screen?'Stock screen':'Not on WarRig')+'</span>';ss.textContent='Options locked';}
 else{sy.innerHTML='<span style="color:var(--ok)">Synced</span>';ss.textContent='WarRig '+esc((p.info||{}).version||'V1.0')+' · '+new Date().toLocaleTimeString();}
 var locked=!p.warrig||!p.api_ok;
 var navs=document.querySelectorAll('.nav[data-page]');for(var i=0;i<navs.length;i++)navs[i].classList.toggle('on',navs[i].getAttribute('data-page')===page);
 var keep=document.activeElement&&document.activeElement.tagName==='INPUT'&&m.contains(document.activeElement);
 if(keep)return;               // don't redraw under someone typing
 if(locked&&page!=='settings'){m.innerHTML=pNotWarrig();return;}
 m.innerHTML=(p.warrig&&!p.api_ok?'<div class="pill bad" style="margin-bottom:12px">This printer runs a newer WarRig than the plugin knows. Update the plugin; changes are locked.</div>':'')+PAGES[page]();}
// ---------------------------------------------------------------- events
document.addEventListener('click',function(e){var b=e.target.closest('button,[data-go]');if(!b||b.disabled)return;
 var pg=b.getAttribute('data-page');if(pg){page=pg;render();document.getElementById('main').scrollTop=0;return;}
 var go=b.getAttribute('data-go');if(go){page=go;render();return;}
 var v=b.getAttribute('data-var');if(v!==null){var val=b.getAttribute('data-val');send({cmd:'set_var',name:v,value:val});return;}
 var bfn=b.getAttribute('data-boardfan');if(bfn!==null){var bv=Number(bfn),bc=Number(C('tw_fan',0));if(bv===bc)return;
  if(build()>=121&&bc>0&&bv>0){send({cmd:'set_conf',key:'tw_fan',value:bv});return;}   // (build 121) another level: no restart
  ask('Save the board fan setting?',build()>=121?'Klipper restarts to switch the board fan control on or off (about 30 seconds) - the BOX checks its slots again, like after any restart. Changing the level later needs no restart. If Klipper does not come back, the setting goes back at once.':'Klipper reads it only when it starts, so it restarts (about 30 seconds). If it does not come back, the setting goes back at once.',function(){send({cmd:'set_conf',key:'tw_fan',value:bv});},'Save');return;}
 var skn=b.getAttribute('data-skipobj');if(skn!==null){ask('Skip '+b.getAttribute('data-num')+' · '+skn+'?','The other objects carry on. Can\'t be undone for this print.',function(){send({cmd:'skip_obj',name:skn});},'Skip');return;}
 var osn=b.getAttribute('data-objspeed');if(osn!==null){send({cmd:'obj_speed',name:osn,pct:Number(b.getAttribute('data-val'))});return;}
 var c=b.getAttribute('data-conf');if(c!==null){var cv=Number(b.getAttribute('data-val'));if(c==='tw_log'&&cv===1){ask('Small system log','Older log entries on the printer are deleted. Turn it on?',function(){send({cmd:'set_conf',key:c,value:cv});},'Turn on');return;}if(c==='tw_moves'){ask(cv===1?'Faster probing moves?':'Faster probing moves off?',cv===1?'The head moves between the probe points at 250 mm/s (stock 100), Z tilt at 300 mm/s (stock 150), and Z homing backs off 5 mm before its second touch (stock 10). Klipper restarts (about 30 seconds); if it does not come back the change is undone.':'Bed mesh and Z tilt travel go back to the stock speeds. Klipper restarts (about 30 seconds).',function(){send({cmd:'set_conf',key:c,value:cv});},cv===1?'Switch on':'Switch off');return;}send({cmd:'set_conf',key:c,value:cv});return;}
 var ar=b.getAttribute('data-air');if(ar!==null){send({cmd:'set_air',mode:Number(ar)});return;}
 var po=b.getAttribute('data-polar');if(po!==null){send({cmd:'set_polar',value:Number(po)});return;}
 var pl=b.getAttribute('data-plugin');if(pl!==null){send({cmd:'set_plugin',key:pl,value:Number(b.getAttribute('data-val'))});return;}
 var a=b.getAttribute('data-act');if(!a)return;
 if(a==='cancel'){ask('Stop the print?','The print is cancelled and can\'t be resumed.',function(){ask('Really stop?','Last chance: stop the print now.',function(){send({cmd:'cancel'});},'Stop print');},'Stop');return;}
 if(a==='stock'){ask('Everything like stock?','Every WarRig print option on the printer goes back to how the stock printer does it.',function(){send({cmd:'all_stock'});},'Turn off');return;}
 if(a==='update_now'){ask('Update the WarRig plugin?','It downloads the new version from GitHub, checks it and keeps your settings. It starts the next time you open OrcaSlicer.',function(){send({cmd:'update_now'});},'Update');return;}
 if(a==='savehost'){send({cmd:'save_host',host:document.getElementById('host').value});return;}
 if(a==='fwrestart'){ask('Restart the printer?','Klipper starts again (about a minute). Nothing is printed; Resume is offered on the printer screen when a print was running.',function(){send({cmd:'fw_restart'});},'Restart');return;}
 if(a==='extretract'){var xt2=Number(b.getAttribute('data-temp')),xs2=Number(b.getAttribute('data-soft'));ask('Pull back the external spool?','The nozzle heats to '+xt2+'°C, then the filament is pulled 100 mm back out of the gears. Pull it out of the top by hand when the printer says so.',function(){send({cmd:'ext_retract',temp:xt2,soft:xs2});},'Pull back');return;}
 if(a==='paircode'){send({cmd:'pair_code',code:document.getElementById('acode').value,orca:1});return;}
 if(a==='savekey'){send({cmd:'save_key',key:document.getElementById('apikey').value});return;}
 if(a==='setup'){ask('Set up OrcaSlicer for WarRig','The printer profile gets WarRig\'s start G-code and the WR build plate. The process profile gets the WarRig step and object labels. Your own profiles are saved straight away; a built-in profile has to be saved as your own first.',function(){send({cmd:'setup'});},'Set up');return;}
 send({cmd:a});});
document.addEventListener('change',function(e){var t=e.target;
 if(t.hasAttribute('data-pz')){send({cmd:'set_var',name:'warrig_pz_'+t.getAttribute('data-pz'),value:t.value});t.blur();return;}
 if(t.hasAttribute('data-confnum')){send({cmd:'set_conf',key:t.getAttribute('data-confnum'),value:Number(t.value)});t.blur();return;}
 if(t.hasAttribute('data-conftime')){var p=t.value.split(':');send({cmd:'set_conf',key:t.getAttribute('data-conftime'),value:Number(p[0])*60+Number(p[1]||0)});t.blur();return;}});
var lastJ='',pending=false;
orca.onMessage(function(m){if(!m)return;
 if(m.type==='state'){var j=JSON.stringify(m.data,function(k,v){return k==='t'?undefined:v;});offline=(m.data.printer&&m.data.printer.ok===false)?offline+1:0;S=m.data;
  if(j!==lastJ||pending){var a=document.activeElement;if(a&&a.tagName==='INPUT'&&a.type!=='checkbox'&&a.id&&a.value)pending=true;else{lastJ=j;pending=false;render();}}schedule();}
 else if(m.type==='result'){if(m.msg)toast(m.msg,!m.ok);setTimeout(function(){send({cmd:'poll'});},700);}});
function schedule(){clearTimeout(timer);var st=(P().status||{}).state||'';var ms=offline?Math.min(30000,5000*offline):(st==='printing'?2500:4000);if(P().error==='Not checked yet.')ms=600;timer=setTimeout(function(){if(document.visibilityState==='hidden'){schedule();return;}send({cmd:'poll'});},ms);}
document.addEventListener('visibilitychange',function(){if(document.visibilityState==='visible')send({cmd:'poll'});});
send({cmd:'poll'});
})();
</script>
"""
PANEL_HTML = r"""<style>
:root{--bg:#111317;--side:#15181D;--card:#1B1F25;--bd:#2B3038;--tx:#ECEEF1;--dim:#9AA1AB;--t2:#C9CED6;--acc:#FF7A1A;--accbg:#2A1C11;--ok:#6BD58A;--warn:#F0A318;--bad:#FF8F80;--okbg:#12261A;--okbd:#2E6B3F;--warnbg:#2A2210;--warnbd:#6B4A10;--badbg:#2A1414;--badbd:#6B2A20;--tt:#FFB27A;--ttbd:#7A4518;--to:#8EC3FF;--tobd:#2F5680;--tp:#B5BBC4;--tpbd:#4A505A;--off:#3A3F48;--dotbd:#5A616B;--line:#23272E;--pop:#22262D;--hover:#1F232A;--rbg:#4A1712;--inp:#0E1013;--hi:#FFFFFF;--soft:#15181D;--shadow:rgba(0,0,0,.5);--scrim:rgba(0,0,0,.55)}
html[data-orca-theme=light]{--bg:#F3F4F6;--side:#FFFFFF;--card:#FFFFFF;--bd:#DCDFE4;--tx:#1B1E23;--dim:#5F6670;--t2:#3B414A;--acc:#EA6A0C;--accbg:#FFEFE2;--ok:#1D8A44;--warn:#9A6200;--bad:#C2372C;--okbg:#E4F5EA;--okbd:#9FD4B2;--warnbg:#FFF4DC;--warnbd:#E5C27C;--badbg:#FDE8E5;--badbd:#EDB4AB;--tt:#B4530A;--ttbd:#F0BC90;--to:#1F6CC0;--tobd:#A3C6EE;--tp:#535A64;--tpbd:#C4C9D0;--off:#C7CCD3;--dotbd:#9BA1A9;--line:#E2E5E9;--pop:#FFFFFF;--hover:#ECEEF2;--rbg:#FDE3DF;--inp:#FFFFFF;--hi:#111418;--soft:#F1F2F5;--shadow:rgba(20,25,35,.18);--scrim:rgba(20,25,35,.35)}
html,body{background:var(--side)!important;color:var(--tx)!important;font:13px/1.45 "Segoe UI",Inter,system-ui,sans-serif!important}
button{background:none;border:0;padding:0;border-radius:0}
th,td{color:inherit}th{color:var(--dim)!important}td,th{border-bottom:1px solid var(--bd)!important}
::-webkit-scrollbar-thumb{background:var(--off)!important}
*{box-sizing:border-box}
html,body{margin:0;background:var(--side);color:var(--tx);font:13px/1.45 "Segoe UI",Inter,system-ui,sans-serif}
button{font:inherit;color:inherit}
.top{display:flex;align-items:center;gap:10px;padding:12px 14px;border-bottom:1px solid var(--line)}
.h{font-family:"Bahnschrift","Barlow Condensed","Segoe UI",sans-serif;font-weight:700;letter-spacing:.4px;text-transform:uppercase}
.wrap{padding:4px 14px 14px}
.lab{font-size:11px;font-weight:600;letter-spacing:1.1px;text-transform:uppercase;color:var(--dim);margin-top:10px}
.r{padding:9px 0;border-bottom:1px solid var(--bd);display:flex;flex-direction:column;gap:6px}.r:last-child{border:0}
.rt{display:flex;align-items:center;justify-content:space-between;gap:8px}
.d{font-size:11px;color:var(--dim)}
.tag{display:inline-block;font-size:9.5px;font-weight:700;letter-spacing:.5px;border-radius:6px;padding:0 5px;margin-left:6px;vertical-align:1px}
.to{color:var(--to);border:1px solid var(--tobd)}.tt{color:var(--tt);border:1px solid var(--ttbd)}
.seg{display:flex;gap:4px;flex-wrap:wrap}.seg button{border:1px solid var(--bd);background:var(--card);color:var(--t2);border-radius:7px;padding:4px 8px;font-size:11px;font-weight:600;cursor:pointer}
.seg button.on{background:var(--accbg);border-color:var(--acc);color:var(--hi)}
.sw{width:38px;height:22px;border-radius:11px;border:0;padding:2px;display:flex;cursor:pointer;background:var(--off);flex:none}.sw i{width:18px;height:18px;border-radius:9px;background:#FFFFFF;display:block}.sw.on{background:var(--acc);justify-content:flex-end}
select{background:var(--card);border:1px solid var(--bd);color:var(--tx);border-radius:7px;padding:3px 6px;font:inherit;font-size:12px}
.dot{display:inline-block;width:11px;height:11px;border-radius:6px;border:1px solid var(--dotbd);vertical-align:-1px;margin-right:4px}
.pill{display:inline-block;font-size:11px;font-weight:700;border-radius:20px;padding:3px 10px}
.ok{background:var(--okbg);border:1px solid var(--okbd);color:var(--ok)}.warn{background:var(--warnbg);border:1px solid var(--warnbd);color:var(--warn)}.bad{background:var(--badbg);border:1px solid var(--badbd);color:var(--bad)}
.note{font-size:11px;color:var(--dim);line-height:1.5;margin-top:10px}
.lock{padding:18px 14px;color:var(--t2)}
.sum{background:var(--card);border:1px solid #FF7A1A55;border-radius:10px;padding:10px 12px;margin-top:10px}
.sh{font-size:11px;font-weight:700;letter-spacing:1.1px;color:var(--acc);margin-bottom:4px}
.kv2{display:flex;justify-content:space-between;gap:8px;font-size:12px;padding:3px 0}.kv2 b{font-weight:600;text-align:right}
.src{font-style:normal;font-size:9px;font-weight:700;border-radius:5px;padding:0 4px;margin-left:5px;vertical-align:1px}
.src.f{color:var(--tt);border:1px solid var(--ttbd)}.src.s{color:var(--tp);border:1px solid var(--tpbd)}.src.p{color:var(--to);border:1px solid var(--tobd)}
.dl{font-size:11px;color:var(--warn);margin-top:3px}
</style>
<div class="top"><svg width="28" height="28" viewBox="0 0 64 64"><path d="M32 3l25 14.5v29L32 61 7 46.5v-29z" fill="none" stroke="#FF7A1A" stroke-width="3.5" stroke-linejoin="round"/><text x="32" y="40" text-anchor="middle" font-family="Segoe UI,sans-serif" font-weight="800" font-style="italic" font-size="20" fill="#FF7A1A">WR</text></svg>
<div style="flex:1"><div class="h" style="font-size:17px;line-height:1">WarRig · this print</div><div class="d" id="who">Connecting…</div></div></div>
<div id="body"></div>
<script>
(function(){
var S=null,timer=null;
var TO='<span class="tag to">SET IN ORCA</span>',TT='<span class="tag tt">THIS PRINT ONLY</span>';
function esc(v){var s=document.createElement('span');s.textContent=(v===undefined||v===null)?'':String(v);return s.innerHTML;}
function send(o){orca.postMessage(o);}
function seg(key,opts,cur){return '<div class="seg">'+opts.map(function(o){var on=String(o[0])===String(cur);return '<button class="'+(on?'on':'')+'" data-one="'+key+'" data-val="'+o[0]+'">'+o[1]+'</button>';}).join('')+'</div>';}
var lastErr="";function jserr(e){var t=String(e&&e.stack||e);if(t===lastErr)return;lastErr=t;try{send({cmd:"jserr",msg:t});}catch(x){}}
window.addEventListener("error",function(ev){jserr(ev.error||ev.message);});
function render(){try{render0();}catch(e){jserr(e);}}
function render0(){var b=document.getElementById('body'),w=document.getElementById('who');if(!S)return;var p=S.printer||{},pl=S.plugin||{};
 if(!pl.host){w.textContent='No printer yet';b.innerHTML='<div class="lock">Add your printer in the WarRig tab &gt; Plugin settings.</div>';return;}
 if(p.ok===false&&p.stop){w.innerHTML='<span style="color:var(--warn)">'+esc(p.stop.title)+'</span>';b.innerHTML='<div class="lock">'+esc(p.stop.why)+' '+esc(p.stop.todo)+' Restart it from the WarRig tab or on the printer.</div>';return;}
 if(p.ok===false&&p.auth){w.innerHTML='<span style="color:var(--warn)">Access code needed</span>';b.innerHTML='<div class="lock">'+esc(p.error||'')+' WarRig tab &gt; Plugin settings &gt; Access code.</div>';return;}
 if(p.ok===false){w.innerHTML='<span style="color:var(--warn)">Printer offline</span>';}
 else if(!p.warrig&&p.stock_screen){w.innerHTML='<span style="color:var(--warn)">Stock screen</span>';b.innerHTML='<div class="lock">The printer is on the stock screen, so WarRig options are locked. Your G-code is left exactly as OrcaSlicer makes it.</div>';return;}
 else if(!p.warrig){w.innerHTML='<span style="color:var(--warn)">Not on WarRig</span>';b.innerHTML='<div class="lock">This printer isn\'t running WarRig. Your G-code is left exactly as OrcaSlicer makes it.</div>';return;}
 else w.innerHTML='<span style="color:var(--ok)">'+esc(pl.host_text)+' · '+esc((p.info||{}).version||'WarRig')+' · unlocked</span>';
 var one=pl.one||{},h='<div class="wrap">';
 var v=p.vars||{},F='<i class="src f">FILE</i>',PR='<i class="src s">PRINTER</i>',SC='<i class="src p">SCREEN</i>',OR='<i class="src f">ORCA</i>';
 function pick(k,a,b){var x=one[k];return (x===null||x===undefined)?b+PR:a[x]+F;}
 var mPr=Number(v.warrig_skip_mesh)?'Saved mesh (reuse: always)':Number(v.warrig_smart_mesh)?'Reuse if same':'Probe new';
 var pp=String(v.warrig_plate_pick||'auto'),PN={smooth:'Smooth PEI',textured:'Textured PEI',cool:'Cool plate'};
 h+='<div class="sum"><div class="sh">THIS PRINT WILL USE</div>';
 h+='<div class="kv2"><span>Bed mesh</span><b>'+pick('mesh',{1:'Probe new',0:'Use saved'},mPr)+'</b></div>';
 h+='<div class="kv2"><span>Z tilt</span><b>'+pick('ztilt',{1:'Level',0:'Skip'},Number(v.warrig_skip_ztilt)?'Skip':'Level')+'</b></div>';
 h+='<div class="kv2"><span>Filament</span><b>'+pick('reload',{1:'Reload',0:'Keep filament loaded'},Number(v.warrig_keep_load)?'Keep filament loaded':'Reload')+'</b></div>';
 h+='<div class="kv2"><span>After the print</span><b>'+pick('after',{1:'Leave in head',2:'Back to tube'},Number(v.warrig_after)===1?'Leave in head':'Back to tube')+'</b></div>';
 if(Number(p.macros||0)>=63)h+='<div class="kv2"><span>Polar cooler</span><b>'+pick('polar',{1:'On',0:'Off'},Number(v.enable_polar_cooler)?'On':'Off')+'</b></div>';
 h+='<div class="kv2"><span>Build plate</span><b>'+(pp!=='auto'?esc(PN[pp]||pp)+SC:esc(pl.bed_type||'As picked in Orca')+OR)+'</b></div>';
 h+='<div class="kv2"><span>Prime line</span><b>Stock front lines'+PR+'</b></div>';
 h+='<div class="d" style="margin-top:6px">FILE choices are written into the G-code when you slice, so they go with the file, even by USB. Keep only works when the head still holds the same slot.</div></div>';
 h+='<div class="lab">In the file</div>';
  h+='<div class="r"><div class="rt"><div>Build plate'+TO+'<div class="d">'+(((p.vars||{}).warrig_plate_pick||'auto')==='auto'?'The plate picked in Orca is used':'The printer is set to <b>'+esc(p.vars.warrig_plate_pick)+'</b>, which wins over Orca')+'</div></div><b>'+esc(pl.bed_type||'')+'</b></div></div>';
 h+='<div class="lab">This print only</div>';
 h+='<div class="r"><div>Bed mesh'+TT+'</div>'+seg('mesh',[['','Printer'],[1,'Probe'],[0,'Use saved']],one.mesh===null||one.mesh===undefined?'':one.mesh)+'</div>';
 h+='<div class="r"><div>Z tilt'+TT+'</div>'+seg('ztilt',[['','Printer'],[1,'Level'],[0,'Skip']],one.ztilt===null||one.ztilt===undefined?'':one.ztilt)+'</div>';
 h+='<div class="r"><div>Reload filament'+TT+'</div>'+seg('reload',[['','Printer'],[1,'Reload'],[0,'Keep']],one.reload===null||one.reload===undefined?'':one.reload)+'</div>';
 h+='<div class="r"><div>After the print'+TT+'</div>'+seg('after',[['','Printer'],[1,'Leave in head'],[2,'Back to tube']],one.after===null||one.after===undefined?'':one.after)+'</div>';
 if(Number(p.macros||0)>=63)h+='<div class="r"><div>Polar cooler'+TT+'</div>'+seg('polar',[['','Printer'],[1,'On'],[0,'Off']],one.polar===null||one.polar===undefined?'':one.polar)+'</div>';
 var sl=((p.box||{}).slots||[]).filter(function(s){return s.slot<16&&s.state>=1;}),f=pl.filaments||[],map=pl.slot_map||{};
 if(sl.length&&f.length){h+='<div class="r"><div>Colour → BOX slot'+TT+'</div>';
  f.forEach(function(x,i){var cur=map[String(i)];h+='<div class="rt"><span><span class="dot" style="background:'+esc(x.color)+'"></span>'+(i+1)+' · '+esc(x.name)+'</span><select data-tool="'+i+'"><option value="">'+(Number(p.macros||0)>=55&&i>=Math.min(16,Number((p.vars||{}).box_count||0)*4)?'External spool (EXT)':Number(p.macros||0)>=50?'Same number (S'+(i+1)+')':'Printer')+'</option>'+sl.map(function(s){return '<option value="'+s.slot+'"'+(String(cur)===String(s.slot)?' selected':'')+'>S'+(s.slot+1)+' · '+esc(s.name||s.material)+(v['warrig_spool_g'+s.slot]!=null&&Number(v.warrig_spool_track)!==0?' · '+Math.round(Number(v['warrig_spool_g'+s.slot]))+' g':'')+'</option>';}).join('')+'</select></div>';});
  h+='</div>';}
 var lp=pl.last_print||{};
 if(pl.expect){h+='<div class="lab">Last print</div><div style="margin-top:6px"><span class="pill warn">Waiting for the print to start</span></div>';}
 else if(lp.t){var nm=String(lp.file||'').replace(/\.gcode(\.3mf)?$/i,'');var tm=new Date(lp.t*1000);
  h+='<div class="lab">Last print</div><div style="margin-top:6px">'+(!lp.from_orca?'<span class="pill ok">Started on the printer</span>':lp.diffs&&lp.diffs.length?'<span class="pill warn">⚠ Not quite as set</span>':'<span class="pill ok">✓ Printer used your choices</span>')+'</div>';
  h+='<div class="d" style="margin-top:4px">'+esc(nm||'print')+' · '+tm.toTimeString().slice(0,5)+' · '+esc(lp.summary||'')+'</div>';
  (lp.diffs||[]).forEach(function(x){h+='<div class="dl">'+esc(x)+'</div>';});}
 var lr=pl.last_request||{},a=p.ack||{};
 if(lr.id&&lr.map&&Object.keys(lr.map).length){h+='<div style="margin-top:6px">'+(a.id===lr.id?(a.result==='applied'?'<span class="pill ok">Colour-to-slot applied</span>':'<span class="pill bad">Colour-to-slot refused: '+esc(a.reason||'')+'</span>'):'<span class="pill warn">Colour-to-slot waiting</span>')+'</div>';}
 if(pl.notice){h+='<div style="margin-top:10px"><span class="pill warn">'+esc(pl.notice)+'</span></div>';}
 h+='<div class="note">"Printer" = the WarRig setting. Choices here go into the G-code when you slice. They reset after Orca sends a print to the printer; an exported file keeps them until you change them. Colour → BOX slot: filament 1 prints from S1, 2 from S2 and so on unless you pick a slot.</div></div>';
 b.innerHTML=h;}
document.addEventListener('click',function(e){var t=e.target.closest('button');if(!t)return;
 if(t.hasAttribute('data-prime')){send({cmd:'set_prime',value:Number(t.getAttribute('data-prime'))});return;}
 if(t.hasAttribute('data-one')){var v=t.getAttribute('data-val');send({cmd:'set_one',key:t.getAttribute('data-one'),value:v===''?null:Number(v)});return;}});
document.addEventListener('change',function(e){var t=e.target;if(t.hasAttribute('data-tool')){send({cmd:'set_map',tool:t.getAttribute('data-tool'),slot:t.value===''?null:Number(t.value)});}});
var lastJ='';
orca.onMessage(function(m){if(m&&m.type==='state'){var j=JSON.stringify(m.data,function(k,v){return k==='t'?undefined:v;});if(j!==lastJ){lastJ=j;S=m.data;render();}clearTimeout(timer);timer=setTimeout(function(){send({cmd:'poll'});},(S.printer&&S.printer.error==='Not checked yet.')?600:(S.printer&&S.printer.ok===false)?20000:5000);}
 else if(m&&m.type==='result'){setTimeout(function(){send({cmd:'poll'});},700);}});
send({cmd:'poll'});
})();
</script>
"""
PLATE_PNG = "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"

# ---------------------------------------------------------------------------------------------
# OrcaSlicer side: the WarRig tab, the WarRig panel in Prepare and the slicing step.
# ---------------------------------------------------------------------------------------------
import base64
import threading

import orca

CAP_TAB = "WarRig"
CAP_STEP = "WarRig print start"
CAP_PANEL = "WarRig panel"


def _plugin_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.path.join(os.path.expanduser("~"), "WarRigOrca")


def _data_dir():
    """OrcaSlicer's own folder (the one holding orca_plugins and user)."""
    parts = os.path.abspath(_plugin_dir()).split(os.sep)
    if "orca_plugins" in parts:
        return os.sep.join(parts[:parts.index("orca_plugins")])
    return ""


STATE_PATH = os.path.join(_plugin_dir(), "warrig_state.json")
LOG_PATH = os.path.join(_plugin_dir(), "warrig_log.txt")


def dlog(text):
    """A short log next to the plugin, for working out problems (kept under 200 KB)."""
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 200000:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s [%s] %s\n" % (time.strftime("%H:%M:%S"), threading.current_thread().name, text))
    except Exception:
        pass
USER_DIR = os.path.join(_data_dir(), "user") if _data_dir() else ""
TEXTURE_PATH = os.path.join(_plugin_dir(), "warrig_plate.png")


def parse_strings(s):
    """OrcaSlicer's serialized list of strings ('"a";"b"' or 'a;b') -> list."""
    out, i, s = [], 0, s or ""
    while i < len(s):
        if s[i] == '"':
            j, buf = i + 1, []
            while j < len(s) and s[j] != '"':
                if s[j] == "\\" and j + 1 < len(s):
                    j += 1
                    buf.append({"n": "\n", "r": "\r", "t": "\t"}.get(s[j], s[j]))
                else:
                    buf.append(s[j])
                j += 1
            out.append("".join(buf))
            i = j + 1
        else:
            j = s.find(";", i)
            j = len(s) if j < 0 else j
            out.append(s[i:j])
            i = j
        if i < len(s) and s[i] == ";":
            i += 1
    return out


def serialize_strings(values):
    return ";".join('"' + escape_cstyle(v) + '"' for v in values)


class Runtime:
    """Shared by every capability. The UI-thread parts and the slicing step meet in the state file."""

    def __init__(self):
        self.lock = threading.RLock()
        self.state = StateFile(STATE_PATH)
        # printer addresses OrcaSlicer let the plugin reach at load: the saved one and every one it has used
        self.profile_hosts = orca_profile_hosts()
        self.declared = set(o for o in [normalize_host(self.state.data.get("host", ""))[1]] +
                            list(self.state.data.get("known_hosts") or []) +
                            [x[1] for x in self.profile_hosts] if o)
        self._orca_t = 0.0
        self._asked = set()
        self._rig = None
        self._rig_key = None
        self.last = {"ok": False, "error": "Not checked yet."}
        self.last_t = 0.0
        self.panel = None
        self.notified = set()
        self._rb_t = 0.0
        # The printer is read on a background thread so OrcaSlicer never waits on the network.
        self._wake = threading.Event()
        self._threaded = False
        self._started = False
        self._seen_t = 0.0
        self._busy = False
        self._queue = []               # notices made on the worker, shown from the UI thread
        self._save_pending = False
        self._update_now = False
        self._update_check = False

    # ---- printer -------------------------------------------------------------------------------
    def rig(self):
        d = self.state.data
        key = (d.get("host"), d.get("api_key"))
        if not d.get("host"):
            return None
        if self._rig is None or self._rig_key != key:
            self._rig = WarRig(Moonraker(d["host"], d.get("api_key", "")))
            self._rig_key = key
        return self._rig

    def poll(self, max_age=1.0):
        """UI thread. Returns the newest snapshot straight away; the worker does the reading."""
        self._seen_t = time.time()
        self._polls = getattr(self, "_polls", 0) + 1
        if self._polls in (1, 2, 5) or self._polls % 100 == 0:
            dlog("page asked %d times; printer %s" % (self._polls, "OK" if (self.last or {}).get("ok") else (self.last or {}).get("error")))
        if time.time() - self._orca_t > 5:
            self._orca_t = time.time()
            self._follow_orca()
        self._start_worker()
        if self._threaded:
            if time.time() - self.last_t >= max_age:
                self._wake.set()
        elif time.time() - self.last_t >= max(max_age, 3.0):
            self._refresh()                 # no worker thread allowed: read here, at most every 3 s
        self._flush()
        self._notices()
        return self.last

    def _ask_access(self, origin):
        """UI thread: lets OrcaSlicer ask the person, there and then, to allow a new printer address, so
        no restart is needed. A request to the bare address (no port or path) is what OrcaSlicer stores
        as 'this printer, any port', the same as the addresses allowed at start-up."""
        if not origin or origin in self.declared:
            return True
        if origin in self._asked:
            return False                        # asked once this session and refused: don't ask again
        self._asked.add(origin)
        try:
            with urllib.request.urlopen(urllib.request.Request(origin, method="HEAD"), timeout=1.5):
                pass
        except PermissionError:
            dlog("access to %s refused" % origin)
            return False
        except Exception as e:                  # allowed; the printer just doesn't answer on that port
            if "permission" in str(e).lower() or "denied" in str(e).lower():
                dlog("access to %s refused (%s)" % (origin, e))
                return False
        self.declared.add(origin)
        dlog("access to %s allowed" % origin)
        return True

    def _follow_orca(self):
        """UI thread: use the printer address of the printer selected in OrcaSlicer, so picking another
        printer there (or changing its address) is followed without typing it in."""
        d = self.state.data
        h, origin = normalize_host(orca_print_host())
        if (not h or not is_home_network(h)) and not d.get("host") and len(self.profile_hosts) == 1:
            h, origin = self.profile_hosts[0]       # first run: the only printer address in OrcaSlicer's profiles
        if not h or not is_home_network(h):
            return
        known = list(d.get("known_hosts") or [])
        old = normalize_host(d.get("host", ""))[1]
        for o in (old, origin):                  # remember both, so switching back needs no restart
            if o and o not in known:
                known = (known + [o])[-12:]
        if known != list(d.get("known_hosts") or []):
            d["known_hosts"] = known
            self.state.save()
        if (d.get("host_auto", 1) or not d.get("host")) and h != d.get("host"):
            self._ask_access(origin)
            d["host"] = h
            d["host_auto"] = 1
            d["cache"] = {}                    # a different printer: forget the last one's details
            self._rig = None
            self.last = {"ok": False, "error": "Not checked yet."}
            self.last_t = 0.0
            self.state.save()
            self._wake.set()

    def _start_worker(self):
        if self._started:
            return
        self._started = True
        try:
            threading.Thread(target=self._work, name="WarRig link", daemon=True).start()
            self._threaded = True
            dlog("worker thread asked for")
        except Exception:
            self._threaded = False

    def _work(self):
        t0 = time.time()
        dlog("worker started, plugin %s" % PLUGIN_VERSION)
        while True:
            if time.time() - t0 > 15 or self._update_now or self._update_check:   # let OrcaSlicer finish starting
                try:
                    self._updates()
                except Exception:
                    pass
            # read the printer more often while it prints, less when idle, and back off while it's offline
            last = self.last or {}
            if last.get("ok") is False and last.get("error") != "Not checked yet.":
                gap = 15.0
            elif self._is_printing(last):
                gap = 2.5
            else:
                gap = 4.0
            self._wake.wait(gap)
            self._wake.clear()
            if time.time() - self._seen_t > 20:
                continue                    # no WarRig page open: don't talk to the printer
            try:
                self._refresh()
            except Exception:
                import traceback
                dlog("refresh failed: " + traceback.format_exc())

    @staticmethod
    def _is_printing(snap):
        st = snap.get("state")
        if st is None:
            st = ((snap.get("status") or {}).get("print_stats") or {}).get("state")
        return st in ("printing", "paused")

    def _refresh(self):
        if self._busy:
            return
        self._busy = True
        try:
            r = self.rig()
            if r is None:
                snap = {"ok": False, "error": "No printer address yet."}
            elif normalize_host(self.state.data["host"])[1] not in self.declared:
                # OrcaSlicer only lets the plugin reach the address it was given at start-up
                snap = {"ok": False, "error": "Restart OrcaSlicer once so the plugin may reach this printer."}
            else:
                try:
                    snap = r.refresh(full=True)
                    st = snap.get("status") or {}
                    # a filament change during the print start (before the first layer), like Home on the screen
                    if snap.get("warrig") and st.get("state") == "printing" and not st.get("layer") and \
                            (snap.get("macros") or 0) >= 54:
                        try:
                            snap["swap"] = r.swap_state()
                        except LinkError:
                            pass
                    self._cache(snap)
                    if snap.get("warrig"):
                        self.last = snap
                        self._readback(r)
                except AuthError as e:
                    snap = {"ok": False, "error": str(e), "auth": True}
                except LinkError as e:
                    snap = {"ok": False, "error": str(e)}
                    try:                           # Moonraker answers but Klipper stopped: say why, like the screen
                        kst, kmsg = r.klippy()
                        if kst in ("shutdown", "error"):
                            stop = klipper_stop(kmsg) if kst == "shutdown" or "unable to" in kmsg.lower() else None
                            if stop:
                                stop["msg"] = kmsg.split("\n")[0][:200]
                                snap = {"ok": False, "error": stop["title"], "stop": stop}
                            else:
                                snap = {"ok": False, "error": "Klipper isn't ready: %s" % kmsg.split("\n")[0][:160]}
                    except LinkError:
                        pass
                except Exception as e:             # never leave the page on "Not checked yet"
                    import traceback
                    dlog("read failed: " + traceback.format_exc())
                    snap = {"ok": False, "error": "The plugin couldn't read the printer (%s: %s)." % (type(e).__name__, e)}
            if snap.get("ok") is not (self.last or {}).get("ok") or snap.get("error") != (self.last or {}).get("error"):
                dlog("printer: %s" % ("read OK" if snap.get("ok") else snap.get("error")))
            self.last = snap
            self.last_t = time.time()
        finally:
            self._busy = False

    def _updates(self):
        """Worker thread: checks GitHub once a day (or when asked) and installs when the person said so."""
        d = self.state.data
        now = time.time()
        if self._update_now:
            self._update_now = False
            self._install_update()
            return
        if not (self._update_check or (d.get("updates", 1) and now - float(d.get("upd_checked") or 0) > UPDATE_EVERY)):
            return
        manual = self._update_check
        self._update_check = False
        d["upd_checked"] = int(now)
        try:
            rel = latest_release()
            d["upd_latest"] = rel
            d["upd_error"] = ""
        except Exception as e:
            d["upd_error"] = "Couldn't check for updates: %s" % e
            self._save_later()
            return
        self._save_later()
        newer = _vtuple(rel["version"]) > _vtuple(PLUGIN_VERSION)
        if newer and rel["asset"] and (manual or d.get("upd_notified") != rel["version"]):
            d["upd_notified"] = rel["version"]
            self._save_later()
            self._notify_update(rel["version"])
        elif manual and not newer:
            self._queue.append(("WarRig plugin %s is the newest." % PLUGIN_VERSION, False))

    def _notify_update(self, version):
        if not self.state.data.get("notices", 1):
            return
        try:
            L = orca.host.ui.NotificationLevel
            orca.host.ui.push_notification(L.RegularNotificationLevel,
                                           "WarRig plugin %s is available." % version, "Update now",
                                           lambda: (self.update_now(), True)[1])
        except Exception:
            self._queue.append(("WarRig plugin %s is available: WarRig tab > Plugin settings > Update now." % version, False))

    def update_now(self):
        """UI thread: the person asked to install; the worker downloads it."""
        self._update_now = True
        self._wake.set()

    def _install_update(self):
        d = self.state.data
        rel = d.get("upd_latest") or {}
        if not rel.get("asset") or not _vtuple(rel.get("version")) or _vtuple(rel["version"]) <= _vtuple(PLUGIN_VERSION):
            return
        try:
            import io
            import zipfile
            data = _http_get(rel["asset"], accept="application/octet-stream")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if n.replace("\\", "/").lower().endswith("warrig/warrig.py")]
                if not names:
                    raise ValueError("the zip has no WarRig/warrig.py")
                text = z.read(names[0]).decode("utf-8")
            check_update_file(text, rel["version"])
            path = os.path.join(_plugin_dir(), "warrig.py")
            try:
                with open(path, "r", encoding="utf-8") as f:
                    old = f.read()
                with open(path + ".previous", "w", encoding="utf-8", newline="") as f:
                    f.write(old)                       # the version before, in case it needs going back
            except OSError:
                pass
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            d["upd_installed"] = rel["version"]
            d["upd_error"] = ""
            self._save_later()
            self._queue.append(("WarRig plugin %s is installed. Restart OrcaSlicer to use it." % rel["version"], False))
        except Exception as e:
            d["upd_error"] = "The update didn't install: %s. Nothing was changed." % e
            self._save_later()
            self._queue.append((d["upd_error"], True))

    def _save_later(self):
        self._save_pending = True

    def _flush(self):
        """UI thread: saves the state file and shows notices the worker made."""
        if self._save_pending:
            self._save_pending = False
            self.state.save()
        q, self._queue = self._queue, []
        for text, warn in q:
            notify(text, warn)

    def _cache(self, snap):
        info = snap.get("info") or {}
        v = snap.get("vars") or {}
        c = {"warrig": bool(snap.get("warrig")) and bool(snap.get("api_ok")), "build": info.get("build"),
             "macros": snap.get("macros", 0), "features": info.get("features") or [],
             "fwretract": v.get("warrig_fwretract", 0), "t": int(time.time()),
             # the nozzle on the printer (screen: Settings > Printer), tenths of a mm
             "nozzle_d": int(_num((snap.get("conf") or {}).get("nozzle_d"), 0)),
             # for the external spool check when slicing (print macros 55)
             "box_slots": min(int(_num(v.get("box_count"), 0)) * 4, 16), "box_on": int(_num(v.get("enable_box"), 0)),
             "vt": {str(n): str(v.get("value_t%d" % n) or "") for n in range(16) if v.get("value_t%d" % n)}}
        old = dict(self.state.data.get("cache") or {})
        old.pop("t", None)
        new = dict(c)
        new.pop("t", None)
        if old != new:
            self.state.data["cache"] = c
            self._save_later()

    def _readback(self, rig):
        """Reads what the printer used at its newest print start and tells the person if it isn't what they picked."""
        d = self.state.data
        exp = d.get("expect") or {}
        fresh = bool(exp.get("t")) and time.time() - exp["t"] < 3 * 3600
        if exp and not fresh:
            d["expect"] = exp = {}
            self._save_later()
        if time.time() - self._rb_t < (5 if fresh else 120):
            return
        self._rb_t = time.time()
        try:
            got = rig.start_lines(200 if fresh else 60)
        except Exception:
            return
        if not got:
            return
        t, w, plate = got
        seen = float(d.get("seen_wrd") or 0)
        if t <= seen:
            return
        if fresh and t < exp["t"] - 300:
            fresh = False                   # an older print start (clocks may differ a little): not the one sent
        first = seen == 0 and not fresh
        used = used_from_wrd(w)
        chosen = exp.get("one") if fresh else None
        diffs = compare(chosen, used, w) if chosen else []
        st = (self.last or {}).get("status") or {}
        d["seen_wrd"] = t
        d["last_print"] = {
            "t": int(t), "file": st.get("file") or "", "used": used, "plate": plate,
            "chosen": chosen, "diffs": diffs, "summary": summary(used),
            "rev": w.get("rev", ""), "from_orca": bool(chosen is not None),
        }
        if fresh:
            d["expect"] = {}
        self._save_later()
        if first or not fresh or not d.get("notices", 1):
            return
        name = os.path.splitext(os.path.basename(d["last_print"]["file"] or "print"))[0].replace(".gcode", "")
        if diffs:
            self._queue.append(("WarRig · %s started, not quite as set: %s" % (name, "; ".join(diffs)), True))
        else:
            self._queue.append(("WarRig · %s started as set: %s" % (name, summary(used)), False))

    def _notices(self):
        d = self.state.data
        if not d.get("notices", 1):
            return
        lr = d.get("last_request") or {}
        ack = (self.last or {}).get("ack") or {}
        if lr.get("id") and ack.get("id") == lr["id"] and lr["id"] not in self.notified:
            self.notified.add(lr["id"])
            if ack.get("result") == "applied":
                notify("WarRig: the printer applied this print's options.")
            else:
                notify("WarRig: the printer refused this print's options: %s" % (ack.get("reason") or "no reason given"), True)
        n = d.get("pending_notice")
        if n:
            d["pending_notice"] = ""
            self.state.save()
            notify(n, True)

    # ---- what the pages show -----------------------------------------------------------------
    def view(self):
        d = self.state.data
        host, origin = normalize_host(d.get("host", ""))
        v = {
            "version": PLUGIN_VERSION,
            "host": host,
            "host_text": (host.replace("http://", "").replace(":7125", "") if host else ""),
            "has_key": bool(d.get("api_key")),
            "restart": bool(host) and origin not in self.declared,
            "host_auto": int(d.get("host_auto", 1)),
            "prime_near": int(d.get("prime_near", 1)),
            "one": d.get("one") or {},
            "slot_map": d.get("slot_map") or {},
            "notices": int(d.get("notices", 1)),
            "last_request": d.get("last_request") or {},
            "last_print": d.get("last_print") or {},
            "expect": bool((d.get("expect") or {}).get("t")),
            "notice": d.get("last_step_notice", ""),
            "updates": int(d.get("updates", 1)),
            "upd": {"latest": (d.get("upd_latest") or {}).get("version", ""),
                    "newer": bool(_vtuple((d.get("upd_latest") or {}).get("version")) and
                                  _vtuple((d.get("upd_latest") or {}).get("version")) > _vtuple(PLUGIN_VERSION)),
                    "installed": d.get("upd_installed", "") if d.get("upd_installed") != PLUGIN_VERSION else "",
                    "checked": int(d.get("upd_checked") or 0), "error": d.get("upd_error", ""),
                    "url": (d.get("upd_latest") or {}).get("url", "")},
        }
        v.update(orca_view())
        return v

    def state_msg(self, force=False):
        printer = self.poll(0 if force else 1.0)
        return {"type": "state", "data": {"plugin": self.view(), "printer": printer}}

    # ---- commands from both pages --------------------------------------------------------------
    def handle(self, msg):
        cmd = (msg or {}).get("cmd")
        d = self.state.data
        try:
            if cmd == "poll":
                return self.state_msg()
            if cmd == "jserr":
                dlog("page error: %s" % str(msg.get("msg", ""))[:500])
                return {"type": "logged"}
            r = self.rig()
            if cmd == "set_var":
                self._need(r).set_var(msg.get("name"), msg.get("value"))
                return self._done("Saved on the printer.")
            if cmd == "set_conf":
                self._need(r).set_conf({msg.get("key"): msg.get("value")})
                return self._done("Saved on the printer.")
            if cmd == "set_air":
                self._need(r).set_air(msg.get("mode"))
                return self._done("Air system set.")
            if cmd == "set_polar":
                self._need(r).set_polar(msg.get("value"))
                return self._done("")
            if cmd == "all_stock":
                self._need(r).all_stock()
                return self._done("Every print option is back to stock.")
            if cmd == "fw_restart":
                if r is None:
                    raise LinkError("Add the printer address first.")
                r.firmware_restart()
                self._wake.set()
                return self._done("Restarting the printer. It takes about a minute.")
            if cmd == "ext_retract":
                t = self._need(r).ext_retract(msg.get("temp", 220), bool(msg.get("soft")))
                return self._done("Heating to %d°C, then the filament is pulled back out of the gears. Pull it out "
                                  "of the top by hand when the printer says so." % t)
            if cmd == "skip_obj":
                self._need(r).skip_object(msg.get("name"))
                self._wake.set()
                return self._done("Skipped. The other objects carry on.")
            if cmd == "obj_speed":
                self._need(r).object_speed(msg.get("name", ""), msg.get("pct"))
                return self._done("%s: speed %s%%." % (msg.get("name", ""), msg.get("pct")))
            if cmd in ("pause", "resume", "cancel"):
                getattr(self._need(r), cmd)()
                return self._done({"pause": "Pausing.", "resume": "Resuming.", "cancel": "Stopping the print."}[cmd])
            if cmd == "save_host":
                return self._save_host(msg.get("host", ""))
            if cmd == "orcahost":
                h = orca_print_host()
                if not h:
                    raise LinkError("The selected Orca printer profile has no printer address.")
                r = self._save_host(h)
                self.state.data["host_auto"] = 1     # follow OrcaSlicer's printer again
                self.state.save()
                return r
            if cmd == "pair_code":
                return self._pair(msg.get("code", ""), msg.get("orca", 1))
            if cmd == "save_key":
                d["api_key"] = (msg.get("key") or "").strip()
                self.state.save()
                return self._done("API key saved.")
            if cmd == "set_plugin":
                if msg.get("key") in ("notices", "updates"):
                    d[msg["key"]] = 1 if msg.get("value") else 0
                    self.state.save()
                return self._done("")
            if cmd == "update_check":
                self._update_check = True
                self._wake.set()
                return self._done("Checking GitHub for a newer WarRig plugin.")
            if cmd == "update_now":
                self.update_now()
                return self._done("Downloading the update.")
            if cmd == "set_prime":
                d["prime_near"] = 1 if msg.get("value") else 0
                self.state.save()
                return self._done("")
            if cmd == "set_one":
                k = msg.get("key")
                if k in ONE_PRINT_KEYS:
                    v = msg.get("value")
                    d.setdefault("one", {})[k] = None if v is None else int(v)
                    self.state.save()
                return self._done("")
            if cmd == "set_map":
                m = d.setdefault("slot_map", {})
                if msg.get("slot") is None:
                    m.pop(str(msg.get("tool")), None)
                else:
                    m[str(int(msg.get("tool")))] = int(msg.get("slot"))
                self.state.save()
                return self._done("")
            if cmd == "setup":
                return self._done(orca_setup(), True)
            if cmd == "open_panel":
                try:
                    open_panel()
                except Exception as e:
                    dlog("panel didn't open: %s" % e)
                    raise LinkError("The WarRig panel couldn't open (%s)." % e)
                # OrcaSlicer only shows panels on the Prepare and Preview tabs, and a plugin can't switch tabs
                return self._done("WarRig panel opened. Go to the Prepare tab: it's on the right.")
            return self._done("Unknown request.", False)
        except LinkError as e:
            return self._done(str(e), False)
        except Exception as e:                      # never let a page request break OrcaSlicer
            return self._done("Something went wrong: %s" % e, False)

    def _need(self, r):
        if r is None:
            raise LinkError("Add your printer's address first (Plugin settings).")
        return r

    def _done(self, msg, ok=True):
        self.last_t = 0.0          # read fresh straight away
        self._wake.set()
        return {"type": "result", "ok": ok, "msg": msg}

    def _save_host(self, text):
        host, origin = normalize_host(parse_link(text))
        if not host:
            raise LinkError("That isn't a printer address.")
        if not is_home_network(host):
            raise LinkError("Only printers on your home network (or Tailscale) can be added.")
        self.state.data["host"] = host
        self.state.data["host_auto"] = 0         # typed in: stop following OrcaSlicer's printer
        known = list(self.state.data.get("known_hosts") or [])
        if origin not in known:
            self.state.data["known_hosts"] = (known + [origin])[-12:]
        self.state.save()
        self._rig = None
        if not self._ask_access(origin):
            return self._done("Saved. OrcaSlicer didn't allow %s: restart OrcaSlicer once and press Yes." % origin)
        return self._done("Printer saved.")

    def _pair(self, text, put_in_orca=1):
        """UI thread: the printer's access code -> its key, kept by the plugin (and OrcaSlicer if asked)."""
        d = self.state.data
        code = normalize_access_code(text)
        if not code:
            raise LinkError("Access codes look like WR-4TC7 (on the printer: Settings > Network).")
        host = d.get("host")
        if not host:
            raise LinkError("Add the printer address first.")
        if normalize_host(host)[1] not in self.declared:
            raise LinkError("Restart OrcaSlicer once so the plugin may reach this printer, then enter the code.")
        key = Moonraker(host, "").pair(code)
        d["api_key"] = key
        self.state.save()
        self._rig = None
        msg = "Access code accepted."
        if put_in_orca:
            msg += " " + orca_set_apikey(key, host)
        return self._done(msg)

    # ---- the slicing step -----------------------------------------------------------------------
    def post_process(self, ctx):
        with self.lock:
            self.state.load()
            d = self.state.data
            cache = d.get("cache") or {}
            if not d.get("host") or not cache.get("warrig"):
                return "printer not on WarRig: file left as sliced"
            notes = []
            macros = int(cache.get("macros") or 0)
            host = (ctx.host or "").strip()
            to_printer = bool(host) and host.lower() != "file"
            one = {k: v for k, v in (d.get("one") or {}).items() if v is not None}
            done = []
            if macros >= 30:
                smap_file = (d.get("slot_map") or {}) if macros >= MAP_MACROS else {}
                found, start, lines = patch_file(ctx.gcode_path, 0, one, macros, smap_file)   # 1.2.3: the printer draws the stock front lines (NEAR ignored since macros 35)
                if not found or not start:
                    notes.append("This printer profile has no WarRig start G-code. WarRig tab > Plugin settings > Set up.")
                else:
                    done.append("prime line set")
                if any("once_soft" in x for x in lines):
                    done.append("soft filament: slower printing")
                lines = [x for x in lines if "once_soft" not in x]
                if any("once_map" in x for x in lines):
                    done.append("colour-to-slot written into the file")
                lines = [x for x in lines if "value_t" not in x and "once_map" not in x]
                if lines:
                    done.append("%d choice%s written into the file" % (len(lines), "" if len(lines) == 1 else "s"))
                if one and len(lines) < len(one):
                    notes.append("Some of this print's choices need newer WarRig print macros and were left out.")
            elif one:
                notes.append("This print's choices need WarRig print macros rev 30 or newer.")
            ext = ext_spool_note(ctx.gcode_path, cache, (d.get("slot_map") or {}) if macros >= MAP_MACROS else {}) \
                if macros >= EXT_MACROS else ""
            if ext:
                notes.append(ext)
            noz = nozzle_note(ctx.config_value("nozzle_diameter"), cache.get("nozzle_d"))
            if noz:
                notes.append(noz)
            orca_fw = str(ctx.config_value("use_firmware_retraction") or "0").strip().startswith("1")
            if int(cache.get("fwretract") or 0) == 1 and not orca_fw:
                notes.append("The printer uses firmware retraction but this Orca printer profile doesn't.")
            smap = (d.get("slot_map") or {}) if macros < MAP_MACROS else {}   # rev 50+: it went into the file
            allowed = normalize_host(d["host"])[1] in self.declared
            if to_printer:
                # read back what the printer uses when this print starts
                d["expect"] = {"t": int(time.time()), "one": {k: (d.get("one") or {}).get(k) for k in ONE_PRINT_KEYS}}
            if to_printer and smap and not allowed:
                notes.append("Restart OrcaSlicer once so WarRig can send this print's colour-to-slot choices.")
            if to_printer and smap and allowed:
                try:
                    rig = WarRig(Moonraker(d["host"], d.get("api_key", ""), timeout=4))
                    rid = rig.send_next_print({}, smap)
                    if rid:
                        d["last_request"] = {"id": rid, "t": int(time.time()), "opts": {}, "map": smap}
                        d["slot_map"] = {}
                        done.append("colour-to-slot sent")
                except (LinkError, PermissionError) as e:
                    notes.append("This print's colour-to-slot choices weren't sent: %s" % e)
            if to_printer:
                d["one"] = {k: None for k in ONE_PRINT_KEYS}       # this print only: back to the printer's setting
                if macros >= MAP_MACROS:
                    d["slot_map"] = {}
            d["last_step_notice"] = " ".join(notes)
            if notes:
                d["pending_notice"] = "WarRig: " + " ".join(notes)
            self.state.save()
            return ", ".join(done) or "nothing to change"


START_EXT_RE = re.compile(r"^\s*PRINT_START\b[^\n]*\bEXTRUDER=(\d+)", re.M)


def nozzle_note(orca_value, printer_tenths):
    """The printer knows its nozzle (Settings > Printer, 0.2 / 0.4 / 0.6 / 0.8) and asks at Start print when a file
    was sliced for another size - say so when slicing, so it's fixed before sending."""
    d = int(_num(printer_tenths, 0))
    if d not in (2, 4, 6, 8):
        return ""
    try:
        o = float(str(orca_value or "").split(",")[0].strip())
    except ValueError:
        return ""
    if o <= 0 or abs(o - d / 10.0) < 0.05:
        return ""
    return ("This file is sliced for a %.1f mm nozzle, but the printer has %.1f mm (Settings > Printer on the "
            "printer). Pick the %.1f mm printer profile in Orca, or change the nozzle on the printer." % (o, d / 10.0, d / 10.0))


def ext_spool_note(path, cache, smap):
    """Print macros 55: when the first filament is past the BOX's slots and no BOX slot is picked for it, the
    printer prints it from the external spool with the BOX off - and stops if that spool isn't loaded."""
    nsl = int(_num(cache.get("box_slots"), 0))
    if nsl <= 0 or not int(_num(cache.get("box_on"), 0)):
        return ""
    ext = None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                m = START_EXT_RE.match(line)
                if m:
                    ext = int(m.group(1))
                    break
                if i > 200000:
                    break
    except OSError:
        return ""
    if ext is None or ext < nsl:
        return ""
    pick = (smap or {}).get(str(ext), (smap or {}).get(ext))
    if pick is not None and 0 <= int(_num(pick, -1)) < nsl:
        return ""
    vt = str((cache.get("vt") or {}).get(str(ext)) or "")
    if pick is None and vt.startswith("slot") and vt[4:].isdigit() and int(vt[4:]) < nsl:
        return ""
    return ("Filament %d isn't in the BOX (it has %d slots), so the printer prints it from the external spool with the "
            "BOX off. Load it first (Filament > Load EXT), or pick a BOX slot for it in the WarRig panel." % (ext + 1, nsl))


def notify(text, warn=False):
    try:
        L = orca.host.ui.NotificationLevel
        orca.host.ui.push_notification(L.WarningNotificationLevel if warn else L.RegularNotificationLevel, text)
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------
# Plugin updates from the GitHub releases (asks before installing; takes effect after a restart)
# ---------------------------------------------------------------------------------------------
UPDATE_REPO = "RuntimeRangerVS/WarRig-Orcaslicer-Plugin"
UPDATE_API = "https://api.github.com/repos/%s/releases/latest" % UPDATE_REPO
UPDATE_ORIGINS = ["https://api.github.com", "https://github.com",
                  "https://objects.githubusercontent.com", "https://release-assets.githubusercontent.com"]
UPDATE_EVERY = 24 * 3600


def _vtuple(v):
    m = re.match(r"^\s*[vV]?(\d+)\.(\d+)\.(\d+)", str(v or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def _http_get(url, accept="application/vnd.github+json", limit=4 * 1024 * 1024):
    req = urllib.request.Request(url, headers={"User-Agent": "WarRig-OrcaPlugin/" + PLUGIN_VERSION, "Accept": accept})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download too big")
    return data


def latest_release():
    """{"version","tag","notes","url","asset"} of the newest GitHub release, or raises."""
    rel = json.loads(_http_get(UPDATE_API).decode("utf-8"))
    tag = str(rel.get("tag_name") or "")
    if not _vtuple(tag):
        raise ValueError("the newest release has no version number")
    asset = ""
    for a in rel.get("assets") or []:
        n = str(a.get("name") or "")
        if n.lower().endswith(".zip") and "warrig" in n.lower():
            asset = str(a.get("browser_download_url") or "")
            break
    return {"version": ".".join(str(x) for x in _vtuple(tag)), "tag": tag, "asset": asset,
            "notes": str(rel.get("body") or "")[:2000], "url": str(rel.get("html_url") or "")}


def check_update_file(text, version):
    """The downloaded warrig.py must be this plugin, the version the release says, and valid Python."""
    if "@orca.plugin" not in text or "class WarRigPlugin" not in text:
        raise ValueError("the download is not the WarRig plugin")
    m = re.search(r'^PLUGIN_VERSION = "([^"]+)"', text, re.M)
    if not m or _vtuple(m.group(1)) != _vtuple(version):
        raise ValueError("the download is not version %s" % version)
    compile(text, "warrig.py", "exec")


def _pb():
    try:
        return orca.host.preset_bundle()
    except Exception:
        return None


def _cfg(pb, key):
    try:
        v = pb.full_config_value(key)
        return "" if v is None else str(v)
    except Exception:
        return ""


def orca_profile_hosts():
    """Printer addresses saved in the person's own OrcaSlicer printer profiles (Wi-Fi icon > Host),
    read from the profile files, so the plugin can be allowed to reach them when OrcaSlicer starts."""
    found = []
    try:
        if not USER_DIR or not os.path.isdir(USER_DIR):
            return found
        for acct in os.listdir(USER_DIR):
            mdir = os.path.join(USER_DIR, acct, "machine")
            if not os.path.isdir(mdir):
                continue
            for name in os.listdir(mdir):
                if not name.lower().endswith(".json"):
                    continue
                try:
                    with open(os.path.join(mdir, name), "r", encoding="utf-8") as f:
                        v = (json.load(f) or {}).get("print_host")
                except Exception:
                    continue
                h, origin = normalize_host(v if isinstance(v, str) else "")
                if h and is_home_network(h) and h not in [x[0] for x in found]:
                    found.append((h, origin))
    except Exception:
        pass
    return found[:12]


def orca_print_host():
    pb = _pb()
    if pb is None:
        return ""
    try:
        v = str(pb.current_printer_preset().config_value("print_host") or "")
    except Exception:
        v = ""
    return v or str(_cfg(pb, "print_host") or "")   # the printer connection may sit in the full config


def orca_view():
    """Filaments, plate and set-up checks, read from OrcaSlicer (UI thread only)."""
    pb = _pb()
    if pb is None:
        return {"filaments": [], "bed_type": "", "checks": {}}
    names = []
    try:
        names = [str(n) for n in pb.current_filament_preset_names()]
    except Exception:
        pass
    cols = parse_strings(_cfg(pb, "filament_colour"))
    types = parse_strings(_cfg(pb, "filament_type"))
    fil = [{"name": n, "color": cols[i] if i < len(cols) else "#888888",
            "type": types[i] if i < len(types) else ""} for i, n in enumerate(names)]
    try:
        printer = pb.current_printer_preset().name
    except Exception:
        printer = ""
    steps = parse_strings(_cfg(pb, "slicing_pipeline_plugin"))
    sg = _saved_value(pb, "printers", "machine_start_gcode")
    ss = _saved_value(pb, "prints", "slicing_pipeline_plugin")
    sl = _saved_value(pb, "prints", "exclude_object")
    return {
        "filaments": fil,
        "bed_type": _cfg(pb, "curr_bed_type"),
        "checks": {"start": start_gcode_is_warrig(_cfg(pb, "machine_start_gcode").replace("\\n", "\n")),
                   "printer": printer, "step": CAP_STEP in steps,
                   "labels": _cfg(pb, "exclude_object") == "1",
                   # None = can't tell; False = set now but not saved, so it goes when OrcaSlicer restarts
                   "start_saved": None if sg is None else start_gcode_is_warrig(sg.replace("\\n", "\n")),
                   "step_saved": None if ss is None else CAP_STEP in parse_strings(ss),
                   "labels_saved": None if sl is None else sl == "1"},
    }


def write_texture():
    try:
        with open(TEXTURE_PATH, "wb") as f:
            f.write(base64.b64decode(PLATE_PNG))
        return True
    except OSError:
        return False


PLUGIN_ENTRY = "warrig;;" + CAP_STEP        # how OrcaSlicer lists this step in a process profile's "plugins"


def _selected(pb, kind):
    try:
        return getattr(pb, kind).get_selected_preset()
    except Exception:
        return None


def _user_file(preset):
    """The profile's own .json file, when it is one of the user's profiles OrcaSlicer saved."""
    try:
        if preset is None or not preset.is_user():
            return ""
        f = preset.file or ""
    except Exception:
        return ""
    if not f.lower().endswith(".json") or not USER_DIR:
        return ""
    if not os.path.abspath(f).lower().startswith(os.path.abspath(USER_DIR).lower() + os.sep):
        return ""
    return f if os.path.isfile(f) else ""


def _save_profile_file(path, change):
    """Writes the change into the saved profile, so it stays after OrcaSlicer restarts."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("not a profile")
    change(data)
    text = json.dumps(data, ensure_ascii=False, indent="\t", sort_keys=True) + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _add(lst, value):
    lst = list(lst) if isinstance(lst, list) else ([lst] if lst else [])
    if value not in lst:
        lst.append(value)
    return lst


def orca_set_apikey(key, host):
    """UI thread: puts the printer's key in OrcaSlicer's printer connection (the API Key box), when the
    selected printer is this one, so Send to printer works with the access code on too."""
    h, _ = normalize_host(orca_print_host())
    if h != host:
        return "OrcaSlicer's selected printer has another address, so its API Key box was left alone."
    try:
        tx = orca.host.preset.printer.begin_update()
        tx.set("printhost_apikey", key)
        tx.commit()
    except Exception:
        return "OrcaSlicer's API Key box couldn't be filled in; Send to printer may ask for it."
    pr = _selected(_pb(), "printers")
    f = _user_file(pr)
    if f:
        try:
            _save_profile_file(f, lambda data: data.__setitem__("printhost_apikey", key))
            return "Also saved in OrcaSlicer's printer connection."
        except Exception:
            pass
    return ("Also put in OrcaSlicer's printer connection: save the printer profile in OrcaSlicer to keep it.")


def orca_setup():
    """Edits the active printer and process profiles and, when they are the user's own profiles, saves the
    change into their files too, so it is kept after a restart."""
    done, failed, saved, unsaved = [], [], [], []
    pb = _pb()
    texture = write_texture()
    try:
        tx = orca.host.preset.printer.begin_update()
        tx.set("machine_start_gcode", escape_cstyle(ORCA_START_GCODE))
        if texture:
            tx.set("bed_custom_texture", escape_cstyle(TEXTURE_PATH))
        tx.commit()
        done.append("printer profile")
    except Exception as e:
        failed.append("printer profile (%s)" % e)
    try:
        steps = parse_strings(_cfg(pb, "slicing_pipeline_plugin")) if pb else []
        tx = orca.host.preset.process.begin_update()
        if CAP_STEP not in steps:
            tx.set("slicing_pipeline_plugin", serialize_strings(steps + [CAP_STEP]))
        tx.set("exclude_object", "1")
        tx.commit()
        done.append("process profile")
    except Exception as e:
        failed.append("process profile (%s)" % e)

    def printer_change(d):
        d["machine_start_gcode"] = ORCA_START_GCODE
        if texture:
            d["bed_custom_texture"] = TEXTURE_PATH

    def process_change(d):
        d["slicing_pipeline_plugin"] = _add(d.get("slicing_pipeline_plugin"), CAP_STEP)
        d["plugins"] = _add(d.get("plugins"), PLUGIN_ENTRY)
        d["exclude_object"] = "1"

    for kind, change in (("printers", printer_change), ("prints", process_change)):
        if (kind == "printers" and "printer profile" not in done) or (kind == "prints" and "process profile" not in done):
            continue
        pr = _selected(pb, kind) if pb else None
        name = getattr(pr, "name", "") if pr is not None else ""
        f = _user_file(pr)
        if not f:
            unsaved.append(name or kind)
            continue
        try:
            _save_profile_file(f, change)
            saved.append(name)
        except Exception as e:
            unsaved.append("%s (%s)" % (name, e))
    if failed:
        raise LinkError("Set up didn't finish: " + "; ".join(failed) + ". Changes that worked are kept.")
    msg = "Set up the %s." % " and ".join(done)
    if saved:
        msg += " Saved in " + " and ".join('"%s"' % n for n in saved) + "."
    if unsaved:
        msg += (" Save " + " and ".join('"%s"' % n for n in unsaved) + " yourself in OrcaSlicer"
                " (built-in profiles can't be changed: save them as your own profile).")
    return msg


def _saved_value(pb, kind, key):
    """The value in the saved profile (not the unsaved edit)."""
    pr = _selected(pb, kind)
    try:
        v = pr.config_value(key) if pr is not None else None
    except Exception:
        return None
    return None if v is None else str(v)


RT = None


def runtime():
    global RT
    if RT is None:
        RT = Runtime()
    return RT


def open_panel():
    rt = runtime()
    if rt.panel is not None and rt.panel.is_open():
        rt.panel.show()
        return

    def on_message(m):
        if isinstance(m, str):
            try:
                m = json.loads(m)
            except ValueError:
                m = {}
        reply = rt.handle(m)
        if rt.panel is not None:
            rt.panel.post(reply)

    def on_close():
        rt.panel = None
    rt.panel = orca.host.ui.create_dock_panel(html=PANEL_HTML, title="WarRig", width=340, height=640,
                                              on_message=on_message, on_close=on_close, dock="right")


class WarRigTab(orca.pages.PagesPluginCapabilityBase):
    def get_name(self):
        return CAP_TAB

    def get_ui(self):
        return TAB_HTML

    def on_message(self, message):
        try:
            m = json.loads(message) if isinstance(message, str) else (message or {})
        except ValueError:
            m = {}
        self.post_message(runtime().handle(m))


class WarRigStep(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self):
        return CAP_STEP

    def execute(self, ctx):
        if ctx.step != orca.slicing.Step.psGCodePostProcess or not ctx.gcode_path:
            return orca.ExecutionResult.success()
        try:
            return orca.ExecutionResult.success("WarRig: " + runtime().post_process(ctx))
        except Exception as e:                      # never stop an export because of WarRig
            return orca.ExecutionResult.success("WarRig skipped: %s" % e)


class WarRigPanel(orca.script.ScriptPluginCapabilityBase):
    def get_name(self):
        return CAP_PANEL

    def execute(self):
        open_panel()            # host UI calls are carried over to the UI thread
        return orca.ExecutionResult.success("WarRig panel opened in Prepare.")


@orca.plugin
class WarRigPlugin(orca.base):
    def register_capabilities(self):
        orca.register_capability(WarRigTab)
        orca.register_capability(WarRigStep)
        orca.register_capability(WarRigPanel)
        st = StateFile(STATE_PATH).data
        origin = normalize_host(st.get("host", ""))[1]
        # every printer address used before, so switching printers in OrcaSlicer needs no restart
        others = [o for o in (st.get("known_hosts") or []) if o and o != origin][-12:]
        for _h, o in orca_profile_hosts():     # and every address in OrcaSlicer's own printer profiles
            if o and o != origin and o not in others:
                others.append(o)
        ask = {"threading": True}            # the printer is read on a background thread (no freezes)
        ask["network"] = ([origin] if origin else []) + others + UPDATE_ORIGINS   # the printers, and GitHub for updates
        if USER_DIR:
            ask["fs_readwrite"] = [os.path.join(USER_DIR, "*")]   # Set up saves into your own profiles
        try:
            orca.request_permissions(**ask)
        except TypeError:                     # older OrcaSlicer without some of these
            if origin:
                orca.request_permissions(network=[origin])
        try:
            runtime()._start_worker()         # checks for plugin updates even before a WarRig page is opened
        except Exception:
            pass
