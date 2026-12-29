"""Identify a KICD curriculum design from the words on its own cover pages (never from the file name alone).

identify(text, file_name) -> {grade, learning_area, edition, year, combined_grades, source, notes}
Grade and learning area come from the cover; the file name is only a cross-check / last resort.
Learning-area names are canonicalised so the same subject is always one family, whatever the file is called."""
import re

_WORDS = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5", "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "TEN": "10", "ELEVEN": "11", "TWELVE": "12",
          "MOJA": "1", "MBILI": "2", "TATU": "3", "NNE": "4", "TANO": "5", "SITA": "6", "SABA": "7", "NANE": "8", "TISA": "9", "KUMI": "10"}
_NUM = r"(\d{1,2}|ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|ELEVEN|TWELVE|MOJA|MBILI|TATU|NNE|TANO|SITA|SABA|NANE|TISA|KUMI)"

# (canonical name, regex on the upper-case cover text).  Order matters: specific before general.
AREAS = [
    ("Community Service Learning", r"COMMUNITY\s+SERVICE[\s-]*LEARNING|\bCSL\b"),
    ("English Language Activities", r"ENGLISH\s+LANGUAGE\s+ACTIVITIES"),
    ("Kiswahili Activities", r"KISWAHILI\s+ACTIVITIES"),
    ("Mathematical Activities", r"MATHEMATICS?\s+ACTIVITIES|MATHEMATICAL\s+ACTIVITIES"),
    ("Environmental Activities", r"ENVIRONMENTAL\s+ACTIVITIES"),
    ("Creative Activities", r"CREATIVE\s+(ARTS\s+)?ACTIVITIES"),
    ("Religious Activities", r"RELIGIOUS\s+(EDUCATION\s+)?ACTIVITIES"),
    ("Fasihi ya Kiswahili", r"FASIHI\s+YA\s+KISWAHILI"),
    ("Kiswahili Lugha", r"LUGHA\s+YA\s+KISWAHILI|KISWAHILI\s+LUGHA"),
    ("Literature in English", r"LITERATURE\s+IN\s+ENGLISH"),
    ("Essential Mathematics", r"ESSENTIAL\s+MATHEMATICS"),
    ("Core Mathematics", r"CORE\s+MATHEMATICS"),
    ("Christian Religious Education", r"CHRISTIAN\s+RELIGIOUS|\bC\.?R\.?E\b"),
    ("Islamic Religious Education", r"ISLAMIC\s+RELIG|\bI\.?R\.?E\b"),
    ("Hindu Religious Education", r"HINDU\s+RELIG|\bH\.?R\.?E\b"),
    ("Pre-Technical Studies", r"PRE[\s-]*TECHNICAL"),
    ("Integrated Science", r"INTEGRATED\s+SCIENCE"),
    ("General Science", r"GENERAL\s+SCIENCE"),
    ("Science and Technology", r"SCIENCE\s+AND\s+TECHNOLOGY"),
    ("Social Studies", r"SOCIAL\s+STUDIES"),
    ("Agriculture and Nutrition", r"AGRICULTURE\s+(AND|&)\s+NUTRITION"),
    ("Applied Agriculture", r"APPLIED\s+AGRICULTURE"),
    ("Creative Arts and Sports", r"CREATIVE\s+ARTS\s+(AND|&)\s+SPORTS"),
    ("Creative Arts", r"CREATIVE\s+ARTS"),
    ("Physical and Health Education", r"PHYSICAL\s+(AND|&)\s+HEALTH|PHYSICAL\s+HEALTH"),
    ("Physical Education", r"PHYSICAL\s+EDUCATION\s+(AND|&)\s+SPORTS|PHYSICAL\s+EDUCATION"),
    ("Health Education", r"HEALTH\s+EDUCATION"),
    ("Life Skills Education", r"LIFE\s+SI?KILLS|LIFE\s+SILLS"),
    ("Home Science", r"HOME\s*SCIENCE"),
    ("Business Studies", r"BUSINESS\s+STUDIES"),
    ("Computer Science", r"COMPUTER\s+SCIENCE"),
    ("Computer Studies", r"COMPUTER\s+STUDIES"),
    ("Information and Communication Technology", r"INFORMATION\s+(AND|&)\s+COMMUNICATION"),
    ("History and Citizenship", r"HISTORY\s+(AND|&)\s+CITIZENSHIP"),
    ("Indigenous Languages", r"INDIGENOUS\s+LANGUAGES?|INDIGEOUS"),
    ("Visual Arts", r"VISUAL\s+ARTS"),
    ("Fine Arts", r"FINE\s+ARTS"),
    ("Music and Dance", r"MUSIC\s+(AND|&)\s+DANCE"),
    ("Theatre and Film", r"THEATRE\s+(AND|&)\s+FILM"),
    ("Sports and Recreation", r"SPORTS\s+(AND|&)\s+RECREATION"),
    ("Building Construction", r"BUILDING\s+(AND\s+)?CONSTRUCTION"),
    ("Electrical Technology", r"ELECTRICAL\s+TECHNOLOGY|ELECTRICITY"),
    ("Aviation Technology", r"AVIATION"),
    ("Metal Technology", r"METAL\s+TECHNOLOGY"),
    ("Wood Technology", r"WOOD\s+TECHNOLOGY"),
    ("Power Mechanics", r"POWER\s+MECHANICS"),
    ("Mandarin Chinese", r"MANDARIN|MANADARIN|CHINESE"),
    ("Mathematics", r"MATHEMATICS|HESABU"),
    ("Kiswahili", r"KISWAHILI"),
    ("English", r"\bENGLISH\b"),
    ("Arabic", r"\bARABIC\b"), ("French", r"\bFRENCH\b"), ("German", r"\bGERMAN\b"),
    ("Biology", r"\bBIOLOGY\b"), ("Chemistry", r"\bCHEMISTRY\b"), ("Physics", r"\bPHYSICS\b"), ("Geography", r"\bGEOGRAPHY\b"),
    ("Music", r"\bMUSIC\b"), ("Agriculture", r"AGRICULTURE"), ("Pre-Primary", r"PRE[\s-]*PRIMARY|\bPP\s*[12]\b"),
]
_AREA_RX = [(n, re.compile(rx)) for n, rx in AREAS]


def _grade(text, file_name):
    t = text
    m = re.search(r"\bPRE[\s-]*PRIMARY\s*(ONE|TWO|1|2)\b|\bPP\s*([12])\b", t)
    if m: return "PP" + (_WORDS.get(m.group(1), m.group(1)) if m.group(1) else m.group(2)), None, "cover"
    m = re.search(r"\bGRADE\s*(\d{1,2})\s*(?:&|AND|,|-)\s*(?:GRADE\s*)?(\d{1,2})\b", t)
    if m: return m.group(1), [m.group(1), m.group(2)], "cover"
    m = re.search(r"\bGRADE\s*" + _NUM + r"\b", t) or re.search(r"\bGRE?DI\s*YA\s*" + _NUM + r"\b", t) or re.search(r"\bGREDI\s*YA\s*" + _NUM, t)
    if m: return _WORDS.get(m.group(1), m.group(1)), None, "cover"
    f = re.search(r"GRADE[\s._-]*(\d{1,2})", file_name, re.I) or re.search(r"\b(PP[12])\b", file_name, re.I)
    if f: return f.group(1).upper(), None, "file name"
    return None, None, None


def _edition(text):
    """Edition year = latest year attached to a publication word (published / revised / toleo ...), else a year in the title block."""
    ctx = [int(m.group(1)) for m in re.finditer(r"(?:PUBLISHED|REVISED|REVISION|EDITION|TOLEO[A-Z ]{0,25}|ILIYOREKEBISHWA|REKEBISHWA)\s*(?:IN\s*|:)?\s*(?:[A-Z]+,?\s*)?(20[12]\d)\b", text)]
    if ctx: return max(ctx)
    yrs = [int(y) for y in re.findall(r"\b(20[12]\d)\b", text[:900])]
    return max(yrs) if yrs else None


def identify(text, file_name=""):
    """text: the first pages of the design (OCR text for scanned covers)."""
    t = re.sub(r"\s+", " ", (text or "").upper())
    head = t[:900]                                     # title block only: the body mentions many other subjects
    grade, combined, gsrc = _grade(head, file_name)
    if grade is None: grade, combined, gsrc = _grade(t[:3000], file_name)
    area, asrc, hits = None, None, []
    best = None
    for n, rx in _AREA_RX:
        m = rx.search(head)
        if m: hits.append((m.start(), -len(m.group(0)), n))
    if hits:
        hits.sort(); area, asrc = hits[0][2], "cover"
        # prefer a more specific multi-word match that overlaps the earliest one (e.g. 'Creative Arts and Sports' over 'Creative Arts')
        first_pos = hits[0][0]
        close = [h for h in hits if abs(h[0] - first_pos) <= 2]
        if close: area = sorted(close, key=lambda h: h[1])[0][2]
    if not area:
        stem = re.sub(r"(?i)^\d+\s*|grade[\s._-]*\d+|\.pdf$|curriculum|designs?|[_.-]+", " ", file_name).upper()
        for n, rx in _AREA_RX:
            if rx.search(stem): area, asrc = n, "file name"; break
    notes = []
    fg = re.search(r"GRADE[\s._-]*(\d{1,2})", file_name, re.I) or re.search(r"\b(PP[12])\b", file_name, re.I)
    if fg and grade and fg.group(1).upper() != grade and gsrc == "cover": notes.append(f"file name says {fg.group(1).upper()} but the cover says {grade}")
    return {"grade": grade, "learning_area": area, "edition": _edition(t[:3500]), "combined_grades": combined, "source": {"grade": gsrc, "area": asrc}, "notes": notes}


def cover_text(path, pages=3, ocr=True, force_ocr=False):
    """First pages as text; scanned covers are OCR-ed (pdftoppm + tesseract)."""
    import pdfplumber, subprocess, tempfile, os, glob
    txt = ""
    with pdfplumber.open(path) as pdf:
        for pg in pdf.pages[:pages]: txt += "\n" + (pg.extract_text() or "")
    if (len(txt.strip()) >= 60 and not force_ocr) or not ocr: return txt
    d = tempfile.mkdtemp(prefix="cov_")
    try:
        subprocess.run(["pdftoppm", "-r", "110", "-f", "1", "-l", "2", "-png", path, os.path.join(d, "p")], check=False, capture_output=True, timeout=120)
        for im in sorted(glob.glob(os.path.join(d, "p*.png"))):
            r = subprocess.run(["tesseract", im, "-"], capture_output=True, text=True, timeout=120); txt += "\n" + r.stdout
    finally:
        import shutil; shutil.rmtree(d, ignore_errors=True)
    return txt
