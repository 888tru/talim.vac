import re
import hashlib

_SPACE_RE = re.compile(r"\s+")
_NON_WORD_RE = re.compile(r"[^\w\s\-\+/#]", re.UNICODE)

def normalize_text(s: str) -> str:
    if not s:
        return ""
    s = s.strip().lower()
    s = s.replace("\u00a0", " ")
    s = _SPACE_RE.sub(" ", s)
    s = _NON_WORD_RE.sub("", s)
    s = _SPACE_RE.sub(" ", s).strip()
    return s

def cut(s: str, n: int) -> str:
    return (s or "")[:n]

def build_fingerprint(v: dict) -> str:
    title = normalize_text(v.get("title", ""))
    company = normalize_text(v.get("company", ""))
    location = normalize_text(v.get("location", ""))
    salary = normalize_text(v.get("salary", ""))
    desc = normalize_text(cut(v.get("description", ""), 250))
    base = f"{title}|{company}|{location}|{salary}|{desc}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()

def normalize_row(row: dict, mapping: dict, source: str) -> dict:
    # link: если нет — создаём стабильный суррогат
    link = (row.get(mapping.get("link", "")) or "").strip()

    if not link:
        channel = (row.get(mapping.get("channel", "")) or "").strip()
        date = (row.get(mapping.get("date", "")) or "").strip()
        title = (row.get(mapping.get("title", "")) or "").strip()
        link = f"{channel}_{date}_{title}".strip("_")

    return {
        "source": source,
        "title": (row.get(mapping.get("title", "")) or "").strip(),
        "company": (row.get(mapping.get("company", "")) or "").strip(),
        "salary": (row.get(mapping.get("salary", "")) or "").strip(),
        "location": (row.get(mapping.get("location", "")) or "").strip(),
        "employment": (row.get(mapping.get("employment", "")) or "").strip(),
        "work_format": (row.get(mapping.get("work_format", "")) or "").strip(),
        "contact": (row.get(mapping.get("contact", "")) or "").strip(),
        "description": (row.get(mapping.get("description", "")) or "").strip(),
        "link": link,
        "original_date": (row.get(mapping.get("date", "")) or "").strip(),
    }

def is_good(v: dict, min_title_len: int = 4, min_desc_len: int = 40):
    title = (v.get("title") or "").strip()
    desc = (v.get("description") or "").strip()

    if len(title) < min_title_len:
        return False, "bad_title"
    if len(desc) < min_desc_len:
        return False, "bad_description"

    # базовый антиспам (можешь расширить)
    bad_words = ["курс", "обучение", "платное обучение"]
    low = (title + " " + desc).lower()
    if any(w in low for w in bad_words):
        return False, "blacklist_words"

    return True, "ok"