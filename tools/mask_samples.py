#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "casparser>=1.0",
#   "pdfplumber>=0.11",
#   "beautifulsoup4>=4.12",
# ]
# ///
"""Mask personal data in financial sample files before sharing them.

Runs fully offline. Originals are never modified and no mapping file is written.

Supported inputs (folder is scanned recursively):
  .pdf                     -> <name>.pdf.txt (layout text) and, for CAS files, <name>.cas.json
  .eml                     -> <name>.eml.txt (headers + text) and <name>.eml.html (masked HTML);
                              PDF attachments are processed like .pdf files
  .txt .csv .html .htm     -> same extension, masked
  .json                    -> masked JSON

Usage (dependencies are pinned in mask_samples.py.lock, which uv uses automatically):
  uv run --locked tools/mask_samples.py --config ~/arthascope-private/mask_config.toml \
      --input ~/arthascope-private/samples --output ~/arthascope-private/masked

After changing the script's dependencies, refresh the lock: uv lock --script tools/mask_samples.py
"""

from __future__ import annotations

import argparse
import email
import getpass
import hashlib
import hmac
import json
import re
import secrets
import sys
import tempfile
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from email import policy
from pathlib import Path

PERSONAL_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com",
    "live.com", "icloud.com", "me.com", "rediffmail.com", "protonmail.com", "proton.me",
}

# casparser JSON keys that always hold personal identifiers.
SENSITIVE_JSON_KEYS = {
    "PAN", "pan", "folio", "gift_folio", "client_id", "dp_id", "pran", "ucc", "mobile", "address",
}

TEXT_EXTS = {".txt", ".csv", ".html", ".htm"}


@dataclass
class Rule:
    name: str
    pattern: re.Pattern[str]
    group: int = 0
    keep_prefix: int = 0
    keep_idx: tuple[int, ...] = ()
    must_have_digit: bool = False


@dataclass
class Masker:
    salt: bytes
    literals: list[str]
    keep_last4: bool = False
    counts: Counter = field(default_factory=Counter)
    originals: set[str] = field(default_factory=set)
    _cache: dict[tuple[str, str], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.rules = self._build_rules()

    def _build_rules(self) -> list[Rule]:
        # Email/UPI first so a whole handle like "ravi.sharma88" is masked, not just "ravi" inside it.
        rules: list[Rule] = [
            Rule("email", re.compile(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)\b"), group=1),
            Rule("upi_id", re.compile(r"(?<![\w.@])([\w.-]{2,})@[a-zA-Z]{2,}\b(?![.\w])"), group=1),
        ]
        lits = sorted({x.strip() for x in self.literals if x and x.strip()}, key=len, reverse=True)
        if lits:
            alt = "|".join(re.escape(x) for x in lits)
            rules.append(Rule("config_literal", re.compile(rf"(?<!\w)(?:{alt})(?!\w)", re.IGNORECASE)))
        flags = re.IGNORECASE
        rules += [
            Rule("pan", re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b"), keep_idx=(3,)),
            Rule("epf_member_id", re.compile(r"\b[A-Z]{5}\d{10,17}\b"), keep_prefix=2),
            Rule("nsdl_demat_id", re.compile(r"\bIN\d{6}(?:\s?\d{8})?\b"), keep_prefix=2),
            Rule("ifsc", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), keep_prefix=5),
            Rule(
                "labelled_id",
                re.compile(
                    r"\b(?:folio(?:\s*no\.?)?|client\s*id|dp\s*id|bo\s*id|pran(?:\s*no\.?)?|uan"
                    r"|member\s*id|customer\s*id|cust\s*id|crn|cif(?:\s*no\.?)?|ucc"
                    r"|policy\s*no\.?|loan\s*a/c(?:\s*no\.?)?|ppf\s*a/c(?:\s*no\.?)?)"
                    r"\s*[:.#-]?\s*([A-Z0-9][A-Z0-9/-]*(?:\s?/\s?[A-Z0-9]+)?)",
                    flags,
                ),
                group=1,
                must_have_digit=True,
            ),
            Rule("card_number", re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b")),
            Rule("aadhaar", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
            Rule("phone", re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")),
            Rule("long_number", re.compile(r"(?<!\d)(?<!\d[.,])\d{9,18}(?!\d)(?![.,]\d)")),
        ]
        if not self.keep_last4:
            rules += [
                Rule("masked_account", re.compile(r"(?:[Xx*]{2,}[ -]?)+(\d{2,6})\b"), group=1),
                Rule(
                    "account_suffix",
                    re.compile(
                        r"\b(?:a/c|acct|account|card|ac)\.?\s*(?:no\.?|number|ending(?:\s+with)?|xx)?"
                        r"\s*[:#-]?\s*(\d{3,6})\b",
                        flags,
                    ),
                    group=1,
                ),
            ]
        return rules

    def _stream(self, seed: str, n: int) -> bytes:
        out, i = b"", 0
        while len(out) < n:
            out += hmac.new(self.salt, f"{i}|{seed}".encode(), hashlib.sha256).digest()
            i += 1
        return out

    def fake_like(self, value: str, *, kind: str, keep_prefix: int = 0, keep_idx: tuple[int, ...] = ()) -> str:
        """Shape-preserving fake: digits->digits, letters->letters (same case), rest kept."""
        key = (kind, value.lower())
        if key not in self._cache:
            stream = self._stream(f"{kind}|{value.lower()}", len(value))
            chars = []
            for i, (ch, b) in enumerate(zip(value, stream)):
                if i < keep_prefix or i in keep_idx:
                    chars.append(ch)
                elif ch.isdigit():
                    chars.append(str(b % 10))
                elif ch.isalpha() and ch.isascii():
                    chars.append(chr(ord("a") + b % 26))
                else:
                    chars.append(ch)
            self._cache[key] = "".join(chars)
        fake = self._cache[key]
        # Apply this occurrence's casing so "JOHN" and "John" map to the same fake word.
        return "".join(f.upper() if o.isupper() else f for o, f in zip(value, fake))

    def _record(self, rule: str, original: str) -> None:
        self.counts[rule] += 1
        if len(original) >= 4:
            self.originals.add(original)

    def mask_text(self, text: str) -> str:
        spans: list[tuple[int, int, str]] = []

        def overlaps(s: int, e: int) -> bool:
            return any(s < e2 and s2 < e for s2, e2, _ in spans)

        for rule in self.rules:
            for m in rule.pattern.finditer(text):
                s, e = m.span(rule.group)
                value = m.group(rule.group)
                if not value or overlaps(s, e):
                    continue
                if rule.must_have_digit and not any(c.isdigit() for c in value):
                    continue
                if rule.name == "email" and m.group(2).lower() not in PERSONAL_EMAIL_DOMAINS:
                    continue  # keep institutional senders (e.g. alerts@hdfcbank.net) for parser rules
                fake = self.fake_like(value, kind=rule.name, keep_prefix=rule.keep_prefix, keep_idx=rule.keep_idx)
                spans.append((s, e, fake))
                self._record(rule.name, value)

        for s, e, fake in sorted(spans, reverse=True):
            text = text[:s] + fake + text[e:]
        return text

    def mask_json(self, obj, parent_key: str = ""):
        if isinstance(obj, dict):
            out = {}
            holds_person = "PAN" in obj or parent_key in {"investor_info", "owners"}
            for k, v in obj.items():
                if isinstance(v, str) and v and (k in SENSITIVE_JSON_KEYS or (k == "name" and holds_person)):
                    out[k] = self.fake_like(v, kind=f"json_{k}")
                    self._record(f"json_{k}", v)
                elif k == "email" and isinstance(v, str) and "@" in v:
                    local, domain = v.split("@", 1)
                    out[k] = f"{self.fake_like(local, kind='email')}@{domain}"
                    self._record("json_email", local)
                elif k == "nominees" and isinstance(v, list):
                    out[k] = [self.fake_like(x, kind="json_name") if isinstance(x, str) else x for x in v]
                    for x in v:
                        if isinstance(x, str):
                            self._record("json_nominee", x)
                else:
                    out[k] = self.mask_json(v, k)
            return out
        if isinstance(obj, list):
            return [self.mask_json(x, parent_key) for x in obj]
        if isinstance(obj, str):
            return self.mask_text(obj)
        return obj

    def leftovers(self, text: str) -> list[str]:
        low = text.lower()
        return sorted({o for o in self.originals if o.lower() in low})


class PdfPasswords:
    def __init__(self, prompt: bool) -> None:
        self.prompt = prompt
        self.known: list[str] = [""]

    @staticmethod
    def _try(path: Path, pw: str):
        import pdfplumber

        try:
            return pdfplumber.open(path, password=pw)
        except Exception as exc:
            # pdfplumber wraps pdfminer's PDFPasswordIncorrect in its own exception type.
            if "PasswordIncorrect" in f"{type(exc).__name__} {exc!r}":
                return None
            raise

    def open(self, path: Path):
        for pw in self.known:
            if pdf := self._try(path, pw):
                return pdf, pw
        while self.prompt:
            pw = getpass.getpass(f"Password for {path.name} (blank to skip): ")
            if not pw:
                break
            if pdf := self._try(path, pw):
                self.known.append(pw)
                return pdf, pw
            print("  wrong password, try again")
        return None, None


def process_pdf(path: Path, out_base: Path, masker: Masker, pwds: PdfPasswords, notes: list[str]) -> list[Path]:
    pdf, pw = pwds.open(path)
    if pdf is None:
        notes.append(f"SKIPPED {path.name}: password not provided")
        return []
    written = []
    with pdf:
        pages = [p.extract_text(layout=True) or "" for p in pdf.pages]
    text = "".join(f"\n===== page {i} =====\n{t}" for i, t in enumerate(pages, 1))
    txt_out = out_base.with_name(out_base.name + ".pdf.txt")
    txt_out.write_text(masker.mask_text(text), encoding="utf-8")
    written.append(txt_out)

    try:
        import casparser

        raw = casparser.read_cas_pdf(str(path), pw or "", output="json")
        data = json.loads(raw) if isinstance(raw, str) else raw
        cas_out = out_base.with_name(out_base.name + ".cas.json")
        cas_out.write_text(json.dumps(masker.mask_json(data), indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(cas_out)
        notes.append(f"{path.name}: parsed as CAS ({data.get('file_type', '?')})")
    except Exception as exc:  # noqa: BLE001 - any failure just means "not a supported CAS"
        notes.append(f"{path.name}: not parsed as CAS ({type(exc).__name__}: {str(exc)[:120]})")
    return written


def html_to_text(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    lines = (ln.strip() for ln in soup.get_text("\n").splitlines())
    return "\n".join(ln for ln in lines if ln)


def process_eml(path: Path, out_base: Path, masker: Masker, pwds: PdfPasswords, notes: list[str]) -> list[Path]:
    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    plain = html = ""
    attachments = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        if part.get_filename():
            attachments.append(part)
        elif ctype == "text/plain" and not plain:
            plain = part.get_content()
        elif ctype == "text/html" and not html:
            html = part.get_content()

    # Only safe headers are kept; Received/DKIM/Message-ID etc. leak IPs and addresses.
    header = "\n".join(f"{h}: {msg.get(h, '')}" for h in ("From", "To", "Subject", "Date"))
    body = plain or (html_to_text(html) if html else "")
    written = []
    txt_out = out_base.with_name(out_base.name + ".eml.txt")
    names = ", ".join(a.get_filename() for a in attachments) or "none"
    txt_out.write_text(
        masker.mask_text(f"{header}\nAttachments: {names}\n\n----- BODY -----\n{body}"), encoding="utf-8"
    )
    written.append(txt_out)
    if html:
        html_out = out_base.with_name(out_base.name + ".eml.html")
        html_out.write_text(masker.mask_text(html), encoding="utf-8")
        written.append(html_out)

    for att in attachments:
        fname = att.get_filename()
        if not fname.lower().endswith(".pdf"):
            notes.append(f"{path.name}: attachment {fname} ignored (not a PDF)")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            tmp_pdf = Path(tmp) / Path(fname).name
            tmp_pdf.write_bytes(att.get_payload(decode=True))
            att_base = out_base.with_name(f"{out_base.name}.{masker.mask_text(Path(fname).stem)}")
            written += process_pdf(tmp_pdf, att_base, masker, pwds, notes)
    return written


def load_config(path: Path | None) -> tuple[bytes, list[str]]:
    if path is None:
        print("WARNING: no --config; names/addresses will NOT be masked, only patterns.", file=sys.stderr)
        return secrets.token_bytes(32), []
    try:
        cfg = tomllib.loads(path.expanduser().read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        # Don't echo the line itself; it contains personal data.
        sys.exit(f"ERROR: config file has a syntax error: {exc}\n"
                 "Check quotes and commas on that line, e.g. [\"a b\", \"c d\"].")
    salt = cfg.get("secret", {}).get("salt", "")
    if not salt or salt == "change-me":
        print("WARNING: set [secret].salt in config for consistent fakes across runs.", file=sys.stderr)
        salt_bytes = secrets.token_bytes(32)
    else:
        salt_bytes = salt.encode()
    ident = cfg.get("identity", {})
    literals = [str(v) for values in ident.values() if isinstance(values, list) for v in values]
    # Also mask each word of multi-word names (e.g. a lone first name in an email greeting).
    for name in ident.get("names", []):
        literals += [w for w in str(name).split() if len(w) >= 3]
    return salt_bytes, literals


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, help="TOML config with your identity strings and salt")
    ap.add_argument("--input", type=Path, required=True, help="file or folder with original samples")
    ap.add_argument("--output", type=Path, required=True, help="folder for masked copies")
    ap.add_argument("--keep-last4", action="store_true", help="keep account/card last digits (XX1234)")
    ap.add_argument("--no-prompt", action="store_true", help="never prompt for PDF passwords")
    args = ap.parse_args()

    salt, literals = load_config(args.config)
    masker = Masker(salt=salt, literals=literals, keep_last4=args.keep_last4)
    pwds = PdfPasswords(prompt=not args.no_prompt and sys.stdin.isatty())

    src = args.input.expanduser().resolve()
    out_dir = args.output.expanduser().resolve()
    if out_dir == src or src in out_dir.parents:
        print("ERROR: --output must not be inside --input", file=sys.stderr)
        return 2
    # Names with ":" are Windows alternate-data-stream leftovers (e.g. "x.eml:Zone.Identifier").
    files = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file() and ":" not in p.name)
    out_dir.mkdir(parents=True, exist_ok=True)

    notes: list[str] = []
    written: list[Path] = []
    for f in files:
        rel = f.name if src.is_file() else str(f.relative_to(src))
        out_path = out_dir / masker.mask_text(rel)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        stem_path = out_path.with_suffix("")
        ext = f.suffix.lower()
        try:
            if ext == ".pdf":
                written += process_pdf(f, stem_path, masker, pwds, notes)
            elif ext == ".eml":
                written += process_eml(f, stem_path, masker, pwds, notes)
            elif ext == ".json":
                data = json.loads(f.read_text(encoding="utf-8"))
                out_path.write_text(json.dumps(masker.mask_json(data), indent=2, ensure_ascii=False), encoding="utf-8")
                written.append(out_path)
            elif ext in TEXT_EXTS:
                out_path.write_text(masker.mask_text(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
                written.append(out_path)
            else:
                notes.append(f"SKIPPED {rel}: unsupported type {ext or '(none)'}")
        except Exception as exc:  # noqa: BLE001 - report and continue with other files
            notes.append(f"ERROR {rel}: {type(exc).__name__}: {exc}")

    # Verify: no masked original may survive in any output file.
    problems = []
    for p in written:
        left = masker.leftovers(p.read_text(encoding="utf-8", errors="replace"))
        if left:
            problems.append(f"{p.relative_to(out_dir)}: {len(left)} original value(s) still present")

    report = ["Masking report", "==============", f"Files in: {len(files)}   Files out: {len(written)}", ""]
    report += ["Masked values by rule:"] + [f"  {k:16} {v}" for k, v in sorted(masker.counts.items())] + [""]
    # Notes carry original file names and error text, which can hold IDs (e.g. a PRAN in the name).
    report += ["Notes:"] + [f"  {masker.mask_text(n)}" for n in notes] + [""]
    report += ["Leftover check:"] + ([f"  !! {p}" for p in problems] or ["  OK - no masked originals found in outputs"])
    report += ["", "Before sharing: open a few outputs and eyeball them (names in unusual spellings,",
               "addresses, PIN codes and employer names are only caught if listed in the config)."]
    (out_dir / "_mask_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
