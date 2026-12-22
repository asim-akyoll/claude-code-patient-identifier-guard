#!/usr/bin/env python3
"""Patient-identifier guard for Claude Code.

Runs as a Claude Code hook and stops text that contains patient identifiers
before it reaches the model.

  UserPromptSubmit  -> scans the prompt you typed or pasted, and any text
                       file you attach with @path
  PreToolUse (Read) -> scans a file before Claude is allowed to open it

It also works by hand:

  python3 phi_guard.py --scan letter.txt      list what was found
  python3 phi_guard.py --redact letter.txt    print a copy with placeholders

Everything runs locally. Nothing is sent anywhere and nothing is logged.

What it catches
  - CPF numbers (check digits verified, formatted or not)
  - CNS / SUS card numbers (15 digits, checksum verified)
  - RG and medical record numbers when they follow a label
  - Dates of birth when they follow a label
  - Names when they follow a label (Paciente:, Nome:, Patient:, Name:)
  - Names listed in an optional local file, patients.txt, next to this script
  - Email addresses and Brazilian phone numbers

What it cannot catch
  - A name written in free text with no label, unless it is in patients.txt
  - Identifiers inside images, scanned PDFs or other non-text files
  - A blocked prompt is not sent to the model, but Claude Code may still keep
    it in its local history on your own computer
"""
import json
import os
import re
import sys
import unicodedata

MAX_FILE_BYTES = 2_000_000
TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".html", ".htm", ".xml",
    ".rtf", ".tex", ".yaml", ".yml", ".log", "",
}

DATE = r"\d{1,2}\s*[/.\-]\s*\d{1,2}\s*[/.\-]\s*\d{2,4}"
NAME_WORD = r"[A-ZÀ-Ý][a-zà-ÿ']+"
NAME_LINK = r"(?:da|de|do|das|dos|e|van|von|del|della|di)"
FULL_NAME = rf"{NAME_WORD}(?:[ \t]+(?:{NAME_LINK}[ \t]+)?{NAME_WORD}){{1,5}}"

LABELLED = [
    ("date of birth",
     rf"(?i:\b(?:data\s+de\s+nascimento|nascimento|nascid[oa]\s+em|d\.?\s?n\.?|dob|date\s+of\s+birth|born(?:\s+on)?)\b)\s*[:\-]?\s*({DATE})"),
    ("name",
     rf"(?i:\b(?:paciente|nome(?:\s+completo)?|patient(?:\s+name)?|name|sr\.?|sra\.?|mr\.?|mrs\.?|ms\.?)\b)[ \t]*[:\-]?[ \t]*({FULL_NAME})"),
    ("RG",
     r"(?i:\bR\.?G\.?\b)\s*(?:n[ºo°.]*)?\s*[:\-]?\s*(\d{1,2}\.?\d{3}\.?\d{3}\s*-?\s*[\dXx])"),
    ("medical record number",
     r"(?i:\b(?:prontu[aá]rio|registro|mrn|medical\s+record(?:\s+number)?)\b)\s*(?:n[ºo°.]*)?\s*[:#\-]?\s*(\d{4,12})"),
]

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?55\s*)?\(?\d{2}\)?\s*9?\d{4}\s*[\-\s]\s*\d{4}(?!\d)")
CPF = re.compile(r"(?<![\d.])\d{3}\.?\d{3}\.?\d{3}\s*-?\s*\d{2}(?![\d.])")
CNS = re.compile(r"(?<!\d)[12789]\d{2}\s?\d{4}\s?\d{4}\s?\d{4}(?!\d)")


def cpf_is_valid(raw):
    d = [int(c) for c in re.sub(r"\D", "", raw)]
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        total = sum(d[i] * (n + 1 - i) for i in range(n))
        if (total * 10 % 11) % 10 != d[n]:
            return False
    return True


def cns_is_valid(raw):
    d = [int(c) for c in re.sub(r"\D", "", raw)]
    return len(d) == 15 and sum(v * (15 - i) for i, v in enumerate(d)) % 11 == 0


def fold(text):
    """Lower-case and strip accents, keeping the string the same length."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0]
        out.append(base.lower())
    return "".join(out)


def load_patient_names():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patients.txt")
    names = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if len(line) >= 5 and not line.startswith("#"):
                    names.append(line)
    except OSError:
        pass
    return names


def find(text):
    """Return a list of (start, end, kind) for every identifier found."""
    hits = []
    for kind, pattern in LABELLED:
        for m in re.finditer(pattern, text):
            hits.append((m.start(1), m.end(1), kind))
    for m in CPF.finditer(text):
        if cpf_is_valid(m.group()):
            hits.append((m.start(), m.end(), "CPF"))
    for m in CNS.finditer(text):
        if cns_is_valid(m.group()):
            hits.append((m.start(), m.end(), "CNS"))
    for m in EMAIL.finditer(text):
        hits.append((m.start(), m.end(), "email"))
    for m in PHONE.finditer(text):
        hits.append((m.start(), m.end(), "phone"))
    folded = fold(text)
    for name in load_patient_names():
        for m in re.finditer(r"(?<!\w)" + re.escape(fold(name)) + r"(?!\w)", folded):
            hits.append((m.start(), m.end(), "name on patient list"))
    hits.sort()
    merged = []
    for start, end, kind in hits:
        if merged and start < merged[-1][1]:
            continue
        merged.append((start, end, kind))
    return merged


def summarise(hits):
    counts = {}
    for _, _, kind in hits:
        counts[kind] = counts.get(kind, 0) + 1
    return ", ".join(f"{n} x {kind}" for kind, n in sorted(counts.items()))


def redact(text, hits):
    out, last = [], 0
    for start, end, kind in hits:
        out.append(text[last:start])
        out.append("[" + kind.upper().replace(" ", "_") + "]")
        last = end
    out.append(text[last:])
    return "".join(out)


def read_text_file(path):
    if os.path.splitext(path)[1].lower() not in TEXT_SUFFIXES:
        return None
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return None
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def block(message):
    sys.stderr.write(message + "\n")
    sys.exit(2)


def block_prompt(message):
    """Block a prompt without echoing the blocked text back to the screen."""
    print(json.dumps({"decision": "block", "reason": message,
                      "suppressOriginalPrompt": True}))
    sys.exit(0)


def run_hook():
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except ValueError:
        sys.exit(0)
    name = event.get("hook_event_name", "")
    if name == "UserPromptSubmit":
        prompt = event.get("prompt", "")
        hits = find(prompt)
        if hits:
            block_prompt(
                "Blocked before sending: this prompt looks like it contains patient "
                f"identifiers ({summarise(hits)}). Remove them or replace them with "
                "placeholders, then send again."
            )
        # Files pulled in with @path skip the Read tool, so check them here.
        for mention in re.findall(r"(?<!\S)@(\"[^\"]+\"|\S+)", prompt):
            path = mention.strip('"')
            if not os.path.isabs(path):
                path = os.path.join(event.get("cwd") or os.getcwd(), path)
            text = read_text_file(path) if os.path.isfile(path) else None
            if text and find(text):
                block_prompt(
                    f"Blocked before sending: {os.path.basename(path)} looks like it "
                    f"contains patient identifiers ({summarise(find(text))}). Use a "
                    "de-identified copy (phi_guard.py --redact)."
                )
    elif name == "PreToolUse" and event.get("tool_name") == "Read":
        path = (event.get("tool_input") or {}).get("file_path", "")
        text = read_text_file(path) if path else None
        if text:
            hits = find(text)
            if hits:
                block(
                    f"Blocked: {os.path.basename(path)} looks like it contains patient "
                    f"identifiers ({summarise(hits)}). Do not read this file. Ask the "
                    "user for a de-identified copy (phi_guard.py --redact)."
                )
    sys.exit(0)


def run_cli(mode, path):
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8", errors="replace")
    hits = find(text)
    if mode == "--redact":
        sys.stdout.buffer.write(redact(text, hits).encode("utf-8"))
        return
    if not hits:
        print("No patient identifiers found.")
        return
    print(f"Found: {summarise(hits)}")
    for start, _, kind in hits:
        line = text.count("\n", 0, start) + 1
        print(f"  line {line}: {kind}")
    sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--scan", "--redact"):
        run_cli(sys.argv[1], sys.argv[2])
    else:
        run_hook()
