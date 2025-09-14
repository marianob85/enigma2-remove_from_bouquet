#!/usr/bin/env python3
from pathlib import Path
import re
from optparse import OptionParser
from typing import List, Set, Tuple

SERVICE_RE = re.compile(r'^\s*#SERVICE\b', re.IGNORECASE)
DESC_RE    = re.compile(r'^\s*#DESCRIPTION\s+(?P<name>.*)\s*$', re.IGNORECASE)
CTRL_WS_RE = re.compile(r'[\u200b\u200c\u200d\uFEFF]')  # zero-width/BOM

def cleanse(s: str) -> str:
    s = CTRL_WS_RE.sub("", s)
    return " ".join(s.strip().split())

def norm_text(s: str, ignore_case: bool=True) -> str:
    s = cleanse(s)
    return s.lower() if ignore_case else s

def norm_ref(s: str) -> str:
    # ujednolicenie referencji: spacje out, bez końcowych ':', lower
    return cleanse(s).rstrip(":").lower()

def extract_ref_and_tail(service_line: str) -> Tuple[str, str]:
    """Z linii #SERVICE zwraca (ref, tail). Tail to tekst po pierwszym tokenie ref (może być pusty)."""
    if not SERVICE_RE.match(service_line):
        return "", ""
    rest = cleanse(SERVICE_RE.sub("", service_line, count=1))
    if not rest:
        return "", ""
    parts = rest.split(None, 1)
    ref = norm_ref(parts[0])
    tail = parts[1].strip() if len(parts) == 2 else ""
    return ref, tail

def should_remove_by_name(name: str, needles_norm: List[str], ignore_case: bool) -> bool:
    if not name or not needles_norm:
        return False
    hay = norm_text(name, ignore_case)
    return any(n in hay for n in needles_norm)

def process_file(
    path: Path,
    names_needles: List[str],
    refs_needles: Set[str],
    ignore_case: bool,
    dry_run: bool,
    debug: bool
) -> int:
    names_norm = [norm_text(n, ignore_case) for n in names_needles if n.strip()]
    refs_norm  = {norm_ref(r) for r in refs_needles if r.strip()}

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out: List[str] = []
    removed = 0
    i = 0
    N = len(lines)

    while i < N:
        line = lines[i]

        if SERVICE_RE.match(line):
            # Zbierz blok wpisu: #SERVICE [+ ewentualny #DESCRIPTION]
            svc_line = line
            ref, tail = extract_ref_and_tail(svc_line)

            name = ""
            next_is_desc = (i+1 < N)
            if next_is_desc:
                m = DESC_RE.match(lines[i+1])
                if m:
                    name = m.group("name")
                else:
                    next_is_desc = False

            remove_ref  = bool(refs_norm)  and (ref in refs_norm)
            # jeżeli jest #DESCRIPTION – użyj jego nazwy; w przeciwnym razie spróbuj „ogona” z #SERVICE
            basis_name  = name if next_is_desc else tail
            remove_name = should_remove_by_name(basis_name, names_norm, ignore_case)

            if debug:
                print(f"[{path.name}] REF='{ref}' "
                      f"{'(DESC)' if next_is_desc else '(TAIL)'}='{cleanse(basis_name)}' "
                      f"-> remove_ref={remove_ref} remove_name={remove_name}")

            if remove_ref or remove_name:
                removed += 1
                # pomijamy #SERVICE i ewentualny #DESCRIPTION
                i += 2 if next_is_desc else 1
                continue
            else:
                # zachowujemy wpis
                out.append(svc_line)
                if next_is_desc:
                    out.append(lines[i+1])
                    i += 2
                else:
                    i += 1
                continue

        # zwykła linia
        out.append(line)
        i += 1

    if not dry_run and removed > 0:
        backup = path.with_suffix(path.suffix + ".bak")
        backup.write_text("\n".join(lines) + "\n", encoding="utf-8")
        path.write_text("\n".join(out) + "\n", encoding="utf-8")

    return removed

def process_dir(
    directory: Path,
    names_needles: List[str],
    refs_needles: Set[str],
    ignore_case: bool,
    dry_run: bool,
    debug: bool
) -> int:
    removed_total = 0
    patterns = ["userbouquet.*.*", "*.tv", "*.radio"]
    files = []
    for pat in patterns:
        files.extend(sorted(directory.glob(pat)))
    seen = set()
    for p in files:
        if p in seen or not p.is_file():
            continue
        seen.add(p)
        removed_total += process_file(p, names_needles, refs_needles, ignore_case, dry_run, debug)
    return removed_total

def main():
    usage = "usage: %prog --dir <katalog> [--names <n1,n2,...>] [--refs <r1,r2,...>] [options]"
    parser = OptionParser(usage=usage)
    parser.add_option("-d", "--dir",   dest="directory", help="Katalog z bukietami (np. /etc/enigma2)")
    parser.add_option("-n", "--names", dest="names",     help="Nazwy/fragmenty (CSV), np. 'CANAL+ EXTRA 1 HD,4K'")
    parser.add_option("-r", "--refs",  dest="refs",      help="Pełne referencje (CSV), np. '1:0:1:32E1:190:13E:820000:0:0:0:'")
    parser.add_option("--dry-run", action="store_true", dest="dry_run", default=False, help="Podgląd (bez zapisu)")
    parser.add_option("--case-sensitive", action="store_true", dest="case_sensitive", default=False, help="Nazwy rozróżniają wielkość liter")
    parser.add_option("--debug", action="store_true", dest="debug", default=False, help="Diagnostyka dopasowań")

    (opts, _args) = parser.parse_args()
    if not opts.directory:
        parser.error("Podaj katalog przez --dir")
    if not opts.names and not opts.refs:
        parser.error("Podaj co najmniej --names lub --refs")

    directory = Path(opts.directory)
    names = [s.strip() for s in opts.names.split(",")] if opts.names else []
    refs  = {s.strip() for s in opts.refs.split(",")} if opts.refs else set()

    removed = process_dir(
        directory, names_needles=names, refs_needles=refs,
        ignore_case=not opts.case_sensitive, dry_run=opts.dry_run, debug=opts.debug
    )
    print(f"(dry-run) Do usunięcia: {removed}" if opts.dry_run else f"Usunięto {removed} wpisów")

if __name__ == "__main__":
    main()
