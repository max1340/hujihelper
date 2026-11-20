#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HUJI Moodle Calendar Sync Script
Syncs Moodle events from the iCal export feed across multiple time windows,
parses and classifies them accurately, preserves historical semester events,
saves to local JSON/ICS, and pushes to Firebase Realtime Database.
Scheduled to run twice daily (08:00 and 20:00).
"""

import os
import sys
import json
import time
import re
import urllib.request
import urllib.error
from datetime import datetime, timezone
try:
    from zoneinfo import ZoneInfo
    ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")
except Exception:
    ISRAEL_TZ = datetime.now().astimezone().tzinfo

MOODLE_BASE_URL = (
    "https://moodle.huji.ac.il/2026-27/calendar/export_execute.php?"
    "userid=80891&authtoken=4097c2345fc9e8671654ad6fc22f506a1796a2e6&preset_what=all"
)
MOODLE_URL = f"{MOODLE_BASE_URL}&preset_time=recentupcoming"
MOODLE_WINDOWS = ("recentupcoming", "custom", "monthnow")

FB_RTDB_BASE = "https://pc-building-b3d74-default-rtdb.europe-west1.firebasedatabase.app/huji_study_app"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ICS_FILE = os.path.join(SCRIPT_DIR, "moodle_export.ics")
JSON_FILE = os.path.join(SCRIPT_DIR, "moodle_events.json")
LOG_FILE = os.path.join(SCRIPT_DIR, "moodle_sync.log")

COURSE_MAP = {
    "80153": "la",    # אלגברה ליניארית 1
    "83312": "mech",  # מכניקה ויחסות פרטית
    "80114": "am",    # מתמטיקה שימושית 1
    "76639": "cs",    # מבוא למדעי המחשב
}

# Historical Oct 2026 events that rolled out of Moodle's recentupcoming/monthnow windows,
# preserved so completed tasks in Firebase taskDoneMap stay matched to course eligibility.
HISTORICAL_SEED_EVENTS = [
    {
        "id": "30811@moodle.huji.ac.il/2026-27",
        "c": "am",
        "t": "מבדק 1 על שבוע 1",
        "d": "2026-10-20",
        "time": "23:59",
        "end_d": "2026-10-20",
        "end_time": "23:59",
        "type": "check",
        "i": "📝",
        "desc": "המבדק על החומר של שבוע 1  - פרק 1, עמודים 1-1 עד 1-5 של חומר הקורס.\nבכל שאלה, צריך לציין את כל האפשריות הנכונות.\n \nשמו לב: 0 (סקלר) שונה מ-0 או 0 (וקטור).\n\nNote: If you have difficulty viewing the quiz, try a different browser.\n\nבהצלחה!",
        "categories": "80114-מתמטיקה שימושית (1)",
        "isMoodle": True,
        "timestamp": 1792529940000,
    },
    {
        "id": "20300@moodle.huji.ac.il/2026-27",
        "c": "mech",
        "t": "תרגיל בית 1",
        "d": "2026-10-22",
        "time": "14:00",
        "end_d": "2026-10-22",
        "end_time": "14:00",
        "type": "assignment",
        "i": "📋",
        "desc": "נתקעתם בשאלה ולא הצלחתם להתקדם? קבוצות הסדנה פתוחות בפניכם; המדריכים שם בשביל לעזור לכם.\n\nלשאלות מנהלתיות לגבי התרגילים (טעות בתרגיל או בפתרון, שפה או ניסוח לא ברור, איחור בהגשה של לא יותר מכמה שעות מסיבות מוצדקות מאוד) - יש לפנות לבני בכתובת benny.radon@mail.huji.ac.il.",
        "categories": "83312-מכניקה ויחסות פרטית לתלמידי הנדסה",
        "isMoodle": True,
        "timestamp": 1792666800000,
    },
    {
        "id": "34820@moodle.huji.ac.il/2026-27",
        "c": "cs",
        "t": "תרגיל 1",
        "d": "2026-10-22",
        "time": "23:58",
        "end_d": "2026-10-22",
        "end_time": "23:58",
        "type": "assignment",
        "i": "📋",
        "desc": "",
        "categories": "76639_1-מבוא למדעי המחשב עבור הנדסת חשמל ופיסיקה יישומית",
        "isMoodle": True,
        "timestamp": 1792702680000,
    },
    {
        "id": "34822@moodle.huji.ac.il/2026-27",
        "c": "cs",
        "t": "Quiz 1",
        "d": "2026-10-22",
        "time": "23:58",
        "end_d": "2026-10-22",
        "end_time": "23:58",
        "type": "quiz",
        "i": "✏️",
        "desc": "Quiz for Lecture 1 - בקוויז זה יש לכם אפשרות של עד 2 ניסיונות להגשת הבוחן. ציון הקוויז הוא חלק מציון מגן.\n\nיש להעביר את המודל לשפה האנגלית על מנת לראות את הקוויז בצורה מסודרת.",
        "categories": "76639_1-מבוא למדעי המחשב עבור הנדסת חשמל ופיסיקה יישומית",
        "isMoodle": True,
        "timestamp": 1792702680000,
    },
    {
        "id": "51472@moodle.huji.ac.il/2026-27",
        "c": "la",
        "t": "תרגיל בית 1",
        "d": "2026-10-25",
        "time": "23:00",
        "end_d": "2026-10-25",
        "end_time": "23:00",
        "type": "assignment",
        "i": "📋",
        "desc": "שימו לב: אין לרשום בפתרון התרגיל פרטים מזהים.\nגודל הקובץ המקסימלי שניתן להעלות הוא 10MB.",
        "categories": "80153-אלגברה ליניארית לתלמידי הנדסה ומדעים 1",
        "isMoodle": True,
        "timestamp": 1792962000000,
    },
    {
        "id": "30850@moodle.huji.ac.il/2026-27",
        "c": "am",
        "t": "בוחן 1 על פרק 0",
        "d": "2026-10-25",
        "time": "23:59",
        "end_d": "2026-10-25",
        "end_time": "23:59",
        "type": "quiz",
        "i": "✏️",
        "desc": "כדי לעשות את בוחן 1, צריך להכנס קודם ל\"בוחן 1 על פרק 0\" ולקבל דף שאלות. דף השאלות הזה פרטי - כל תלמיד מקבל משהו קצת שונה . אתם צריכים לכתוב את הפתרונות המלאים על דף (לא רק התוצאות) ואז לסרוק את זה לקובץ PDF ולעלות למערכת כאן.  מותר גם לכתוב ביד על טבלט ואז לשמור כקובץ PDF ולעלות, אבל אסור \"להדפיס\" פתרון דרך  WORD, TEX, LYX או כדומה, חוץ מבמקרים שיש אישור מטעם האוניברסיטה להשתמש במחשב במבחנים. \n\nצריך ללחוץ על הכפתור \"להגיש\" אחרי שבדקתם שמה שעליתם נראת בסדר.",
        "categories": "80114-מתמטיקה שימושית (1)",
        "isMoodle": True,
        "timestamp": 1792965540000,
    },
    {
        "id": "30865@moodle.huji.ac.il/2026-27",
        "c": "am",
        "t": "מבדק 2",
        "d": "2026-10-28",
        "time": "23:59",
        "end_d": "2026-10-28",
        "end_time": "23:59",
        "type": "check",
        "i": "📝",
        "desc": "",
        "categories": "80114-מתמטיקה שימושית (1)",
        "isMoodle": True,
        "timestamp": 1793224740000,
    },
    {
        "id": "20301@moodle.huji.ac.il/2026-27",
        "c": "mech",
        "t": "תרגיל בית 2",
        "d": "2026-10-29",
        "time": "21:00",
        "end_d": "2026-10-29",
        "end_time": "21:00",
        "type": "assignment",
        "i": "📋",
        "desc": "נתקעתם בשאלה ולא הצלחתם להתקדם? קבוצות הסדנה פתוחות בפניכם; המדריכים שם בשביל לעזור לכם.\n\nלשאלות מנהלתיות לגבי התרגילים (טעות בתרגיל או בפתרון, שפה או ניסוח לא ברור, איחור בהגשה של לא יותר מכמה שעות מסיבות מוצדקות מאוד) - יש לפנות לבני בכתובת benny.radon@mail.huji.ac.il.",
        "categories": "83312-מכניקה ויחסות פרטית לתלמידי הנדסה",
        "isMoodle": True,
        "timestamp": 1793300400000,
    },
    {
        "id": "34852@moodle.huji.ac.il/2026-27",
        "c": "cs",
        "t": "Quiz 2",
        "d": "2026-10-29",
        "time": "23:58",
        "end_d": "2026-10-29",
        "end_time": "23:58",
        "type": "quiz",
        "i": "✏️",
        "desc": "Quiz for Lecture 2 - בקוויז זה יש לכם אפשרות של עד 2 ניסיונות להגשת הבוחן. יש קנס על מענה שגוי.\n\nרק בשאלה 1 אין הגבלה על מספר נסיונות המענה.\n\nציון הקוויז הוא חלק מציון מגן עבור ציון עובר (60 ומעלה) בקוויז.\n\nהערה 1:  ב Quiz 2 שאלה 5 - מומלץ  לקרוא על הערך concierge ( האופרטור _ ) בתת פרק 1.2,\n\nהערה 2:  שימו לב: כאשר אתם עונים על הקוויז יש להעביר את המודל למצב תצוגה באנגלית!\nאחרת שורות קוד כמו\n_ = a\nמוצגות הפוך\na = _",
        "categories": "76639_1-מבוא למדעי המחשב עבור הנדסת חשמל ופיסיקה יישומית",
        "isMoodle": True,
        "timestamp": 1793311080000,
        "open_d": "2026-10-18",
        "open_time": "14:35",
    },
    {
        "id": "34901@moodle.huji.ac.il/2026-27",
        "c": "cs",
        "t": "תרגיל 2",
        "d": "2026-10-29",
        "time": "23:58",
        "end_d": "2026-10-29",
        "end_time": "23:58",
        "type": "assignment",
        "i": "📋",
        "desc": "הערות ורמזים:\n\nשאלה 2) בשאלה 2 ויתכן שגם בשאלות נוספות בתרגיל עליכם להשתמש בפונקציה SPLIT על מחרוזות.\n\nראו הסבר על ()s.split בקובץ 4-Ex2_.pdf [1] שהועלה לתיקיה של Lecture 2 [2] במודל.\n\nשאלה 6) בשאלה 6 מומלץ להעזר בשיטות על מחרוזות. קראו בעיון את הקובץ CS23-strings-input-2.1.pdf [3]  מהתיקיה  Lecture 2 [2] .\n\n\nLinks:\n------\n[1] https://moodle.huji.ac.il/2026-27/pluginfile.php/293806/mod_folder/content/0/4-Ex2_.pdf?forcedownload=1\n[2] https://moodle.huji.ac.il/2026-27/mod/folder/view.php?id=103260\n[3] https://moodle.huji.ac.il/2026-27/pluginfile.php/293806/mod_folder/content/0/CS23-strings-input-2.1.pdf?forcedownload=1",
        "categories": "76639_1-מבוא למדעי המחשב עבור הנדסת חשמל ופיסיקה יישומית",
        "isMoodle": True,
        "timestamp": 1793311080000,
        "open_d": "2026-10-18",
        "open_time": "12:20",
    },
]


def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as e:
        print(f"Failed writing to log file: {e}", file=sys.stderr)


def fetch_moodle_ics(url=MOODLE_URL):
    log("Fetching iCal feed from Moodle HUJI...")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) HUJI-StudyApp/1.0"
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        content = resp.read().decode("utf-8")
    log(f"Successfully downloaded {len(content)} bytes of iCal data.")
    return content


def unfold_lines(text):
    unfolded = []
    for line in text.splitlines():
        line = line.rstrip("\r\n")
        if line.startswith(" ") or line.startswith("\t"):
            if unfolded:
                unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def extract_raw_vevents(ics_text):
    lines = unfold_lines(ics_text)
    events = []
    cur = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            parts = line.split(":", 1)
            raw_key = parts[0].split(";")[0]
            val = parts[1]
            cur[raw_key] = val
    return events


def parse_iso_dt(dt_str):
    if not dt_str:
        return None
    dt_str = dt_str.strip()
    try:
        if dt_str.endswith("Z"):
            base_dt = datetime.strptime(dt_str, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return base_dt.astimezone(ISRAEL_TZ)
        elif "T" in dt_str:
            clean_str = dt_str[:15]
            return datetime.strptime(clean_str, "%Y%m%dT%H%M%S").replace(tzinfo=ISRAEL_TZ)
        else:
            return datetime.strptime(dt_str[:8], "%Y%m%d").replace(tzinfo=ISRAEL_TZ)
    except Exception as e:
        log(f"Date parse warning for '{dt_str}': {e}")
        return None


def clean_event_title(t):
    s = (t or "").strip()
    s = re.sub(r"^יש להגיש את\s*['\"]?", "", s)
    s = re.sub(r"\s+closes$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+is due$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+opens$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+נסגרת$", "", s)
    s = re.sub(r"\s+נסגר$", "", s)
    s = re.sub(r"\s+נפתחת$", "", s)
    s = re.sub(r"\s+נפתח$", "", s)
    s = re.sub(r"['\"]?\s*$", "", s)
    s = re.sub(r"^תאריך הגשה\s*", "", s)
    s = re.sub(r"^הגשה\s+", "", s)
    s = re.sub(r"^נפתח ב\s+", "", s)
    s = re.sub(r"\s*[-–]\s*תיבת הגשה$", "", s)
    return s.strip()


def _classify_text(text_l):
    if any(k in text_l for k in ["שאלת־סקר", "שאלת-סקר", "סקר", "הצבעה", "שעת קבלה"]):
        return "poll", "🗳️"
    if any(k in text_l for k in ["מבחן", "בחינה", "בחינת", "מועד א", "מועד ב"]):
        return "exam", "🔴"
    if "מבדק" in text_l:
        return "check", "📝"
    if (
        "תרגיל בית" in text_l
        or re.search(r"תרגיל\s*\d", text_l)
        or "תיבת הגשה" in text_l
    ):
        return "assignment", "📋"
    if any(k in text_l for k in ["בוחן", "quiz", "קוויז"]):
        return "quiz", "✏️"
    if any(k in text_l for k in ["הגשה", "להגיש", "יש להגיש", "תאריך הגשה", "due", "is due"]):
        return "assignment", "📋"
    if any(k in text_l for k in ["נוכחות", "הרצאה", "תרגול"]):
        return "lecture", "🎓"
    return None


def detect_type_and_icon(summary, desc):
    summary_l = (summary or "").lower()
    desc_l = (desc or "").lower()

    # Graded quiz feedback/rubric releases are milestones, not quiz deadlines
    if "כאן ניתן לראות את הבוחן" in desc_l or "הבוחן נבדק בהתאם למחוון" in desc_l:
        return "milestone", "📊"

    # Reservist Form 3010 submission boxes are administrative milestones
    if "טפסי 3010" in summary_l or "מילואימניקים" in summary_l:
        return "milestone", "📌"

    res = _classify_text(summary_l)
    if res:
        return res
    res = _classify_text(desc_l)
    if res:
        return res
    return "milestone", "📌"


def _merge_desc(existing_desc, extra_desc):
    d1 = (existing_desc or "").strip()
    d2 = (extra_desc or "").strip()
    if not d2:
        return d1
    if not d1:
        return d2
    if d2 in d1:
        return d1
    if d1 in d2:
        return d2
    # Put concise topic/chapter summaries before longer generic instructions
    if len(d2) < len(d1):
        return f"{d2}\n\n{d1}"
    return f"{d1}\n\n{d2}"


def normalize_event(ev):
    cleaned = dict(ev)
    title = clean_event_title(cleaned.get("t", ""))
    desc = cleaned.get("desc", "")
    ev_type, icon = detect_type_and_icon(title, desc)
    if ev_type == "milestone" and icon == "📊" and "ציונים ומשוב" not in title:
        title = f"{title} — ציונים ומשוב"
    cleaned["t"] = title
    cleaned["type"] = ev_type
    cleaned["i"] = icon
    return cleaned


def deduplicate_events(events):
    deduped = []
    seen_idx = {}
    for ev in events:
        key = (ev["c"], ev["d"], ev["t"])
        if key in seen_idx:
            kept = deduped[seen_idx[key]]
            kept["desc"] = _merge_desc(kept.get("desc", ""), ev.get("desc", ""))
            if not kept.get("open_d") and ev.get("open_d"):
                kept["open_d"] = ev["open_d"]
                kept["open_time"] = ev.get("open_time")
            continue
        seen_idx[key] = len(deduped)
        deduped.append(ev)
    deduped.sort(key=lambda x: (x["d"], x.get("time") or ""))
    return deduped


def parse_raw_vevents(events):
    log(f"Found {len(events)} raw VEVENT blocks in iCal.")

    parsed = []
    openings = {}
    standalone_openings = []

    for ev in events:
        uid = ev.get("UID", "")
        summary = ev.get("SUMMARY", "").replace(r"\,", ",").replace(r"\n", " ").strip()
        desc = (
            ev.get("DESCRIPTION", "")
            .replace(r"\,", ",")
            .replace(r"\n", "\n")
            .replace(r"\;", ";")
            .strip()
        )
        categories = ev.get("CATEGORIES", "")

        # Course detection
        course_key = "gen"
        for c_num, c_k in COURSE_MAP.items():
            if c_num in categories or c_num in summary or c_num in desc:
                course_key = c_k
                break

        dt_start = parse_iso_dt(ev.get("DTSTART", ""))
        dt_end = parse_iso_dt(ev.get("DTEND", ""))

        if not dt_start:
            continue

        # Skip lecture attendance checks ("נוכחות בהרצאות")
        if "נוכחות" in summary or "נוכחות" in desc:
            continue

        ev_type, icon = detect_type_and_icon(summary, desc)
        cleaned_title = clean_event_title(summary)
        if ev_type == "milestone" and icon == "📊" and "ציונים ומשוב" not in cleaned_title:
            cleaned_title = f"{cleaned_title} — ציונים ומשוב"

        summary_l = summary.lower()
        is_opening = (
            summary.startswith("נפתח ב")
            or summary_l.endswith(" opens")
            or summary.endswith(" נפתח")
            or summary.endswith(" נפתחת")
        )

        ev_obj = {
            "id": uid,
            "c": course_key,
            "t": cleaned_title,
            "d": dt_start.strftime("%Y-%m-%d"),
            "time": dt_start.strftime("%H:%M"),
            "end_d": dt_end.strftime("%Y-%m-%d") if dt_end else None,
            "end_time": dt_end.strftime("%H:%M") if dt_end else None,
            "type": ev_type,
            "i": icon,
            "desc": desc,
            "categories": categories,
            "isMoodle": True,
            "timestamp": int(dt_start.timestamp() * 1000),
        }

        if is_opening:
            openings[(course_key, cleaned_title)] = (ev_obj["d"], ev_obj["time"])
            standalone_openings.append(ev_obj)
            continue

        parsed.append(ev_obj)

    # Attach opening metadata to matching deadline events, or keep standalone opening events
    deadline_keys = {(ev["c"], ev["t"]) for ev in parsed}
    for ev in parsed:
        op = openings.get((ev["c"], ev["t"]))
        if op:
            ev["open_d"], ev["open_time"] = op

    for op_ev in standalone_openings:
        if (op_ev["c"], op_ev["t"]) not in deadline_keys:
            op_ev["open_d"] = op_ev["d"]
            op_ev["open_time"] = op_ev["time"]
            parsed.append(op_ev)

    deduped = deduplicate_events(parsed)
    log(f"Successfully processed {len(deduped)} events (after deduplication and cleaning).")
    return deduped


def parse_moodle_events(ics_text):
    return parse_raw_vevents(extract_raw_vevents(ics_text))


def merge_with_history(fresh_events, existing_events):
    by_id = {}
    for seed in HISTORICAL_SEED_EVENTS:
        norm_seed = normalize_event(seed)
        by_id[norm_seed["id"]] = norm_seed

    for old in existing_events or []:
        if not isinstance(old, dict) or not old.get("id"):
            continue
        norm_old = normalize_event(old)
        by_id[norm_old["id"]] = norm_old

    for fresh in fresh_events or []:
        if not isinstance(fresh, dict) or not fresh.get("id"):
            continue
        norm_fresh = normalize_event(fresh)
        prev = by_id.get(norm_fresh["id"])
        if prev:
            norm_fresh["desc"] = _merge_desc(norm_fresh.get("desc", ""), prev.get("desc", ""))
            if not norm_fresh.get("open_d") and prev.get("open_d"):
                norm_fresh["open_d"] = prev["open_d"]
                norm_fresh["open_time"] = prev.get("open_time")
        by_id[norm_fresh["id"]] = norm_fresh

    return deduplicate_events(list(by_id.values()))


def fetch_all_windows():
    raw_by_uid = {}
    ordered_raw = []
    primary_ics = None

    for window in MOODLE_WINDOWS:
        url = f"{MOODLE_BASE_URL}&preset_time={window}"
        try:
            ics_text = fetch_moodle_ics(url)
            if window == "recentupcoming":
                primary_ics = ics_text
            for ev in extract_raw_vevents(ics_text):
                uid = ev.get("UID")
                if not uid or uid in raw_by_uid:
                    continue
                raw_by_uid[uid] = ev
                ordered_raw.append(ev)
        except Exception as err:
            if window == "recentupcoming":
                raise
            log(f"Warning: optional window '{window}' failed ({err}); continuing.")

    return primary_ics, ordered_raw


def load_existing_json():
    if not os.path.exists(JSON_FILE):
        return []
    try:
        with open(JSON_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        log(f"Warning reading existing {JSON_FILE}: {e}")
        return []


def sync_to_firebase(events):
    log("Pushing synced events to Firebase Realtime Database...")
    now_ts = int(time.time() * 1000)

    headers = {"Content-Type": "application/json"}

    # Push events
    events_url = f"{FB_RTDB_BASE}/moodleEvents.json"
    ev_data = json.dumps(events, ensure_ascii=False).encode("utf-8")
    req_ev = urllib.request.Request(events_url, data=ev_data, headers=headers, method="PUT")
    with urllib.request.urlopen(req_ev, timeout=20) as resp:
        log(f"Firebase moodleEvents status: {resp.status}")

    # Push lastSync
    sync_url = f"{FB_RTDB_BASE}/moodleLastSync.json"
    sync_meta = {
        "timestamp": now_ts,
        "dateFormatted": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "eventCount": len(events),
        "status": "success",
    }
    sync_data = json.dumps(sync_meta).encode("utf-8")
    req_sync = urllib.request.Request(sync_url, data=sync_data, headers=headers, method="PUT")
    with urllib.request.urlopen(req_sync, timeout=20) as resp:
        log(f"Firebase moodleLastSync status: {resp.status}")


def run_sync():
    log("--- Starting HUJI Moodle Calendar Sync ---")
    try:
        primary_ics, combined_raw = fetch_all_windows()

        # Save local recentupcoming ics copy
        if primary_ics:
            with open(ICS_FILE, "w", encoding="utf-8") as f:
                f.write(primary_ics)

        fresh_events = parse_raw_vevents(combined_raw)
        existing_events = load_existing_json()
        merged_events = merge_with_history(fresh_events, existing_events)
        log(f"Merged total: {len(merged_events)} events (with preserved semester history).")

        # Save local json copy
        with open(JSON_FILE, "w", encoding="utf-8") as f:
            json.dump(merged_events, f, ensure_ascii=False, indent=2)

        # Push to Firebase
        try:
            sync_to_firebase(merged_events)
        except Exception as fb_err:
            log(f"Firebase sync warning (local files still updated): {fb_err}")

        log(f"Sync complete! {len(merged_events)} events saved locally and pushed to cloud.")
        return 0
    except Exception as e:
        log(f"Sync error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(run_sync())
