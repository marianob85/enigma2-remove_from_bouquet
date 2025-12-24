#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from pathlib import Path
import re, unicodedata
from optparse import OptionParser
from typing import List, Set, Tuple, Dict, Optional

# --- Wzorce
SERVICE_RE = re.compile(r'^\s*#SERVICE\b', re.IGNORECASE)
DESC_RE    = re.compile(r'^\s*#DESCRIPTION\s+(?P<name>.*)\s*$', re.IGNORECASE)
CTRL_WS_RE = re.compile(r'[\u200b\u200c\u200d\uFEFF]')
HEX_RE     = re.compile(r'^[0-9A-Fa-f]+$')

# --- Normalizacje / utils
def cleanse(s: str) -> str:
    s = CTRL_WS_RE.sub("", s)
    s = "".join(ch if (ord(ch) >= 32 or ch == "\n") else " " for ch in s)
    return " ".join(s.strip().split())

def strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))

def name_key(s: str) -> str:
    # porównywanie nazw: bez akcentów, małe litery, tylko [a-z0-9+] (plus zostawiamy)
    s = cleanse(strip_accents(s)).lower()
    return "".join(ch for ch in s if ch.isalnum() or ch == '+')

def norm_ref_token(s: str) -> str:
    return cleanse(s).rstrip(":").lower()

def hex_norm(h: str) -> str:
    h = h.strip().lstrip("0").lower()
    return h if h else "0"

# --- #SERVICE parsowanie
def extract_ref_and_tail(service_line: str) -> Tuple[str, str]:
    if not SERVICE_RE.match(service_line): return "", ""
    rest = cleanse(SERVICE_RE.sub("", service_line, count=1))
    if not rest: return "", ""
    parts = rest.split(None, 1)
    ref = norm_ref_token(parts[0])
    tail = parts[1].strip() if len(parts) == 2 else ""
    return ref, tail

def ref_token_to_id(ref_token: str) -> Optional[str]:
    """Pełny ref → kanoniczne ID ':sid:tsid:onid:ns:' (heksy bez wiodących zer)."""
    if not ref_token: return None
    p = ref_token.split(':')
    if len(p) < 7: return None
    sid, tsid, onid, ns = hex_norm(p[3]), hex_norm(p[4]), hex_norm(p[5]), hex_norm(p[6])
    return f":{sid}:{tsid}:{onid}:{ns}:"

def name_matches(name_or_tail: str, needles_keys: List[str]) -> bool:
    if not name_or_tail or not needles_keys: return False
    hay = name_key(name_or_tail)
    return any(nk in hay for nk in needles_keys)

# --- Parser lamedb4/5 → name_key -> { ':sid:tsid:onid:ns:' }
def parse_lamedb_name_to_ids(lamedb_path: Path) -> Dict[str, Set[str]]:
    """
    Obsługuje:
      • lamedb5: para linii 's:<...>' oraz 'n:<nazwa>'
      • lamedb4: linia 'sid:ns:tsid:onid[:typ[:flagi]]' oraz **następna GOŁA linia z nazwą**,
                 a po niej dopiero p:/c:/t:/C:...
    Dla obu form buduje ID w układzie STON (sid, tsid, onid, ns).
    """
    if not lamedb_path or not lamedb_path.is_file():
        return {}
    lines = lamedb_path.read_text(encoding="utf-8", errors="replace").splitlines()
    name2ids: Dict[str, Set[str]] = {}
    in_services = False

    # bufor aktualnego rekordu
    cur_sid = cur_tsid = cur_onid = cur_ns = ""
    expect_name = False  # po rekordzie lamedb4 oczekujemy gołej nazwy; po 's:' lamedb5 oczekujemy 'n:'

    i, N = 0, len(lines)
    while i < N:
        raw = lines[i]
        line = cleanse(raw)

        # Sekcje
        if line == "services":
            in_services = True; i += 1; continue
        if line == "end":
            in_services = False; i += 1; continue
        if not in_services:
            i += 1; continue

        # --- lamedb5: s:... + n:...
        if line.startswith("s:"):
            # Łap pierwsze 4 heksy i spróbuj dwóch interpretacji.
            toks = [t for t in line[2:].split(":") if t and HEX_RE.match(t)]
            if len(toks) >= 4:
                h0,h1,h2,h3 = map(hex_norm, toks[:4])
                # najpierw zakładamy klasyczny STON (sid,tsid,onid,ns)
                cur_sid, cur_tsid, cur_onid, cur_ns = h0, h1, h2, h3
                # ale lamedb5 bywa różny — jeśli później nazwa nie zadziała,
                # wprowadzimy też mapowanie alternatywne (sid,ns,tsid,onid) w ścieżce n:
            expect_name = True
            i += 1; continue

        # --- lamedb4: 'sid:ns:tsid:onid[:typ[:flagi]]'
        parts = line.split(":")
        if len(parts) >= 4 and all(HEX_RE.match(tok) for tok in parts[:4]):
            # interpretacja SNSO → STON
            s0, ns0, ts0, on0 = map(hex_norm, parts[:4])
            cur_sid, cur_tsid, cur_onid, cur_ns = s0, ts0, on0, ns0
            expect_name = True  # następna NIEprefiksowana linia to nazwa
            i += 1; continue

        # --- Nazwa (lamedb5: 'n:<name>'; lamedb4: goła linia)
        if expect_name:
            name_line = None
            if line.startswith("n:"):
                name_line = line[2:].strip()
            else:
                # lamedb4: goła nazwa — upewnij się, że nie zaczyna się od p:/c:/t:/C:
                if not (line.startswith(("p:","c:","t:","C:")) or line == ""):
                    name_line = line

            if name_line is not None:
                key = name_key(name_line)
                if cur_sid and cur_tsid and cur_onid and cur_ns:
                    # Kanoniczne ID STON
                    can_id = f":{cur_sid}:{cur_tsid}:{cur_onid}:{cur_ns}:"
                    name2ids.setdefault(key, set()).add(can_id)
                # Dla bezpieczeństwa: dodaj też alternatywę SNSO→STON odwrotnie (sid,ns,tsid,onid → STON)
                # (gdy s: miało jednak układ SNSO)
                alt_id = f":{cur_sid}:{cur_onid}:{cur_tsid}:{cur_ns}:"
                name2ids.setdefault(key, set()).add(alt_id)
                expect_name = False
                i += 1
                continue

        # Inne linie w sekcji (p:/c:/t:/C:) – pomiń
        i += 1

    return name2ids

# --- Znalezienie lamedb
def find_lamedb(explicit: Optional[str], base_dir: Path) -> Optional[Path]:
    if explicit:
        p = Path(explicit)
        if p.is_file(): return p
        if p.is_dir():
            for n in ("lamedb5","lamedb"):
                f = p / n
                if f.is_file(): return f
    for n in ("lamedb5","lamedb"):
        for f in base_dir.rglob(n):
            if f.is_file(): return f
    for f in (Path("/etc/enigma2/lamedb5"), Path("/etc/enigma2/lamedb")):
        if f.is_file(): return f
    return None

# --- Zbiór plików bukietów (rekurencyjnie)
def collect_bouquet_files(base_dir: Path) -> List[Path]:
    pats = ["userbouquet.*.tv","userbouquet.*.radio","*.tv","*.radio"]
    seen, files = set(), []
    for pat in pats:
        for p in base_dir.rglob(pat):
            if p.is_file() and p not in seen:
                seen.add(p); files.append(p)
    return sorted(files)

# --- Przetwarzanie jednego pliku
def process_file(path: Path, name_needles: List[str], ref_needles: Set[str],
                 ids_from_lamedb: Set[str], bouquet_keys, dry_run: bool, debug: bool) -> int:
    
    name_keys = [name_key(n) for n in name_needles if n.strip()]
    ref_tokens_exact = {norm_ref_token(r) for r in ref_needles if r.strip()}

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

    bouquet_name = read_bouquet_name(lines)
    bouquet_key = name_key(bouquet_name)

    # filtr bukietu
    if bouquet_keys:
        if not any(bk in bouquet_key for bk in bouquet_keys):
            if debug:
                print(f"[skip] {path} (bukiet='{bouquet_name}')")
            return 0

    out: List[str] = []
    removed = 0
    i, N = 0, len(lines)

    while i < N:
        line = lines[i]
        if SERVICE_RE.match(line):
            svc_line = line
            ref_token, tail = extract_ref_and_tail(svc_line)
            can_id = ref_token_to_id(ref_token)  # ':sid:tsid:onid:ns:'

            next_is_desc = (i + 1 < N) and bool(DESC_RE.match(lines[i+1]))
            name = DESC_RE.match(lines[i+1]).group("name") if next_is_desc else ""

            remove_exact = bool(ref_tokens_exact) and (ref_token in ref_tokens_exact)
            remove_by_id = bool(ids_from_lamedb) and (can_id in ids_from_lamedb)
            remove_by_nm = name_matches(name if next_is_desc else tail, name_keys)

            if debug:
                print(f"[{path}] REF='{ref_token}' ID='{can_id}' "
                      f"{'(DESC)' if next_is_desc else '(TAIL)'}='{cleanse(name if next_is_desc else tail)}' "
                      f"-> exact={remove_exact} by_id={remove_by_id} by_name={remove_by_nm}")

            if remove_exact or remove_by_id or remove_by_nm:
                removed += 1
                i += 2 if next_is_desc else 1
                continue
            else:
                out.append(svc_line)
                if next_is_desc:
                    out.append(lines[i+1]); i += 2
                else:
                    i += 1
                continue

        out.append(line); i += 1

    if not dry_run and removed > 0:
        #path.with_suffix(path.suffix + ".bak").write_text("\n".join(lines) + "\n", encoding="utf-8")
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return removed

# --- Przetwarzanie katalogu
def process_dir(base_dir: Path, name_needles: List[str], ref_needles: Set[str],
                ids_from_lamedb: Set[str], bouquet_keys, dry_run: bool, debug: bool) -> int:
    total = 0
    files = collect_bouquet_files(base_dir)
    if debug: print(f"[scan] plików bukietów: {len(files)}")
    for p in files:
        total += process_file(p, name_needles, ref_needles, ids_from_lamedb, bouquet_keys, dry_run, debug)
    return total

def read_bouquet_name(lines):
    for l in lines:
        if l.startswith("#NAME"):
            return cleanse(l[5:])
    return ""

# --- CLI
def main():
    usage = "usage: %prog --dir <katalog> [--names <n1,n2,...>] [--refs <r1,r2,...>] [--lamedb <plik|katalog>] [options]"
    parser = OptionParser(usage=usage)
    parser.add_option("-d","--dir",    dest="directory", help="Katalog (rekurencyjnie) z bukietami")
    parser.add_option("-n","--names",  dest="names",     help="Nazwy/fragmenty (CSV), np. 'CANAL+ EXTRA,4K'")
    parser.add_option("-r","--refs",   dest="refs",      help="Pełne referencje (CSV), opcjonalnie")
    parser.add_option("-l","--lamedb", dest="lamedb",    help="Ścieżka do lamedb/lamedb5 lub katalogu")
    parser.add_option("--dry-run", action="store_true", dest="dry_run", default=False, help="Podgląd (bez zapisu)")
    parser.add_option("--debug",   action="store_true", dest="debug",   default=False, help="Diagnostyka")
    parser.add_option("-b", "--bouquets", dest="bouquets", help="Usuwaj kanały tylko z wybranych bukietów (CSV, np. 'Canal+ France,Canal+ 4K')" )

    (o, _a) = parser.parse_args()
    if not o.directory: parser.error("Podaj katalog przez --dir")
    if not o.names and not o.refs: parser.error("Podaj co najmniej --names lub --refs")

    bouquet_filters = [s.strip() for s in o.bouquets.split(",")] if o.bouquets else []
    bouquet_keys = [name_key(b) for b in bouquet_filters]

    base_dir = Path(o.directory)
    names = [s.strip() for s in o.names.split(",")] if o.names else []
    refs  = {s.strip() for s in o.refs.split(",")} if o.refs else set()

    lam = find_lamedb(o.lamedb, base_dir) if names else None
    ids_from_lamedb: Set[str] = set()
    if names and lam and lam.is_file():
        name2ids = parse_lamedb_name_to_ids(lam)
        needles = [name_key(n) for n in names if n.strip()]
        for k, ids in name2ids.items():
            if any(n in k for n in needles):
                ids_from_lamedb.update(ids)
        if o.debug:
            print(f"[lamedb] {lam} → dopasowane ID: {len(ids_from_lamedb)}")
    elif names and o.debug:
        print("[lamedb] nie znaleziono (podaj --lamedb)")

    removed = process_dir(base_dir, names, refs, ids_from_lamedb, bouquet_keys, o.dry_run, o.debug)
    print(f"(dry-run) Do usunięcia: {removed}" if o.dry_run else f"Usunięto {removed} wpisów")

if __name__ == "__main__":
    main()
