#!/usr/bin/env python3
"""
rebrand_proto.py — erzeugt SOH.proto (STORM OF HONEY Fork) aus WAProto.proto.

Nur Bezeichnernamen werden umgeschrieben. Feldnummern, Typen und Struktur
bleiben 1:1 erhalten -> das Wire-Format ist zu 100% WhatsApp-kompatibel.

MIGRATION: Sobald WhatsApp eine neue WAProto.proto veröffentlicht, einfach
diese hier drüberlaufen lassen:
    python3 rebrand_proto.py
(SOH.proto wird deterministisch neu generiert. Felder, die WhatsApp neu
hinzufügt/ändert, landen automatisch im Fork.)

Strategie pro Bezeichner (left-to-right Scan, längster/höchster Priorität
gewinnt, keine Re-Scans des Ersetzungstextes -> keine Endlos-Schleifen):
  * Explizite Prefix-Regeln (AI_RICH_RESPONSE, AIRichResponse, META_AI, ...)
  * Generalisierte Regeln mit Boundary:
      edge  : nur am Wortanfang oder nach '_'
      camel : edge + camelCase-Grenze (vorher lower, aktuell upper)
      loose : überall (für Composite wie verifiedBizName, ugcBot)
    Die 'camel'-Grenze schließt reine Akronyme aus (WAIL/KAIOS/MAIBA:
    deren 'AI' klebt zwischen zwei Großbuchstaben -> bleibt unangetastet).
"""
import re
import sys
import argparse

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# (pattern, replacement, boundary_mode)
# Reihenfolge: spezifisch -> generisch. Boundary-Modi siehe Modul-Docstring.
RULES = [
    # --- explizit / gebrandet (edge) ---
    # explizite Field-Mappings (vom User vorgegeben, vollstaendige Token)
    ("whatsappBizAcctFbid", "sohAppAcctId", "edge"),
    ("whatsappAcctNumber",   "sohAppAcctNumber", "edge"),
    ("whatsappAcctEmail",    "sohAppAcctEmail", "edge"),
    # AI_RICH_RESPONSE behält RICH_RESPONSE als Deskriptor (SOH_RICH_RESPONSE_*),
    # damit es nicht mit RICH_RESPONSE_* -> SOH_* kollidiert (5 Enum-Werte:
    # CODE, GRID_IMAGE, INLINE_IMAGE, LATEX, TABLE). Beide bleiben SOH-gebrandet.
    ("AI_RICH_RESPONSE", "SOH_RICH_RESPONSE", "edge"),
    ("RICH_RESPONSE",      "SOH",            "edge"),
    ("AIRichResponse",   "StormOfHoney",   "edge"),
    ("aiRichResponse",   "stormofhoney",   "edge"),
    # lowercase richResponse* (Felder) -> sohResponse*
    ("richResponse",     "sohResponse",    "edge"),
    ("AI_RESPONSE",      "SOH",            "edge"),
    ("AI_STUDIO",        "SOH",            "edge"),
    ("AIRich",           "SOH",            "edge"),
    ("AIHome",           "SOHHome",        "edge"),
    ("AIMedia",          "SOHMedia",       "edge"),
    ("AIProvenance",     "SOHProvenance",  "edge"),
    ("AIMeta",           "SOHMeta",        "edge"),
    ("AIQuery",          "SOHQuery",       "edge"),
    ("AIRegenerate",     "SOHRegenerate",  "edge"),
    ("AISubscription",   "SOHSubscription","edge"),
    ("AIThreadInfo",     "SOHThreadInfo",  "edge"),
    ("AISTUDIO",         "SOHSTUDIO",      "edge"),
    ("aiRich",           "soh",            "edge"),
    ("META_AI",          "SOH",            "edge"),
    ("createdWithGenAi", "SOHcreated",     "edge"),
    ("editedWithGenAi",  "SOHedited",      "edge"),
    # --- Business / Bot (edge, fängt Xxx* am Anfang / nach '_') ---
    ("BizAI",            "SOH",            "edge"),
    ("BizAi",            "SOH",            "edge"),
    ("BIZ_AI",           "SOH",            "edge"),
    ("Biz",              "SOH",            "edge"),
    ("bizAi",            "sohBiz",         "edge"),
    ("biz",              "sohBiz",         "edge"),
    ("BIZ_",             "SOH_",           "edge"),
    # BotAgent -> SOHAgent (nicht SOH), sonst kollidiert BotAgentMetadata mit
    # BotMetadata (beide -> SOHMetadata, doppelte Message-Definition).
    ("BotAgent",         "SOHAgent",       "edge"),
    ("Bot",              "SOH",            "edge"),
    ("BOT_",             "SOH_",           "edge"),
    # --- generisches AI (nur Anfang / nach '_': schuetzt Akronyme
    #     WAIL/KAIOS/MAIBA und Mid-Word-Composite wie whatsappBizAcctFbid) ---
    ("Ai",               "SOH",            "edge"),
    ("AI",               "SOH",            "edge"),
    ("ai", "soh", "edge"),
]

# Zweiter Durchlauf: nur Kuerzungs-Regeln (Request A/B). Diese greifen nach dem
# Haupt-Rename auf dessen Ergebnisse zurueck (STORM_OF_HONEY_* bzw.
# StormOfHoneySubMessageType entstehen erst im Hauptlauf). Keine Re-Scans des
# Ersetzungstextes noetig, da die Ergebnisse (SOH_/sohSubMessageType) keine
# dieser Muster erneut enthalten -> keine Endlos-Schleife.
SHORTEN_RULES = [
    ("STORM_OF_HONEY_", "SOH_", "edge"),
    ("StormOfHoneySubMessageType", "sohSubMessageType", "edge"),
]

# Diese Bezeichner enthalten after-rebrand bewusst noch AI/Biz/Bot und sind OK
# (Ergebnisformen des Renamers bzw. absichtlich nicht angefasste Akronyme).
WHITELIST_REMAINDER = re.compile(r"(SOH|soh|STORM_OF_HONEY|StormOfHoney|stormofhoney|sohBiz|WAIL|KAIOS|MAIBA)")


def _real_leftover(t: str) -> bool:
    """Echter Rest = rename() wuerde den Bezeichner noch veraendern (boundary-
    korrekt), und er ist keine bewusst belassene Ergebnis-/Akronym-Form."""
    return t != rename(t) and not WHITELIST_REMAINDER.search(t)


def match_at(tok: str, i: int, pat: str, mode: str) -> bool:
    if tok[i:i + len(pat)] != pat:
        return False
    if i == 0:
        return True
    prev = tok[i - 1]
    cur = pat[0]
    if mode == "edge":
        return prev == "_"
    if mode == "camel":
        return prev == "_" or (prev.islower() and cur.isupper())
    if mode == "loose":
        return True
    return False


def clean(name: str) -> str:
    """Nachbearbeitung: redundante SOH-Marken zusammenfalten (Request A).
    - adjazente Doubles: SOHSOH -> SOH, SOH_SOH -> SOH, ...
    - redundanten Innen-Brand entfernen, wenn der Name schon vorn gebrandet ist
      (SOH_CHAT_SHORTCUT_SOH_STUDIO -> SOH_CHAT_SHORTCUT_STUDIO)
    - trailingen _SOH am Wortende mitnehmen (SOH_CHAT_SHORTCUT_SOH -> ..._SHORTCUT)."""
    for a, b in (("SOHSOH", "SOH"), ("SOH_SOH", "SOH"),
                 ("sohsoh", "soh"), ("soh_soh", "soh"),
                 ("_SOH_SOH_", "_SOH_")):
        if a in name:
            name = name.replace(a, b)
    if name.startswith("SOH_") or name.startswith("soh_") \
       or re.match(r"^(SOH|soh)[A-Za-z]", name):
        name = name.replace("_SOH_", "_")
        if name.endswith("_SOH"):
            name = name[:-4]
    return name


def _scan(tok: str, rules) -> str:
    out = []
    i = 0
    n = len(tok)
    while i < n:
        matched = False
        for pat, repl, mode in rules:
            if match_at(tok, i, pat, mode):
                out.append(repl)
                i += len(pat)
                matched = True
                break
        if not matched:
            out.append(tok[i])
            i += 1
    return "".join(out)


def rename(tok: str) -> str:
    """Haupt-Rename (Pass 1): alle AI/Biz/Bot-Feature-Regeln."""
    return _scan(tok, RULES)


def post_rename(tok: str) -> str:
    """Pass 2: Kuerzungs-Regeln (Request B) + Redundanz-Bereinigung."""
    return clean(_scan(tok, SHORTEN_RULES))


def rebrand(text: str):
    result = []
    i = 0
    n = len(text)
    mapping = {}
    changed = 0
    while i < n:
        c = text[i]
        # line comment
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j == -1 else j
            result.append(text[i:j])
            i = j
            continue
        # block comment
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            result.append(text[i:j])
            i = j
            continue
        # string literal
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            result.append(text[i:j])
            i = j
            continue
        m = IDENT.match(text, i)
        if m:
            tok = m.group(0)
            new = post_rename(rename(tok))
            if new != tok:
                mapping[tok] = new
                changed += 1
            result.append(new)
            i = m.end()
        else:
            result.append(c)
            i += 1
    return "".join(result), mapping, changed


def collect_identifiers(text: str):
    """Alle Bezeichner (Kommentare/Strings übersprungen) als Menge."""
    out = set()
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            i = text.find("\n", i); i = n if i == -1 else i; continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2); i = n if j == -1 else j + 2; continue
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            i = min(j + 1, n); continue
        m = IDENT.match(text, i)
        if m:
            out.add(m.group(0)); i = m.end()
        else:
            i += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="WAProto.proto")
    ap.add_argument("--dst", default="SOH.proto")
    ap.add_argument("--report", default="rebrand_report.txt")
    ap.add_argument("--check", action="store_true",
                    help="nur prüfen, ob AI/Biz/Bot-Feature-Bezeichner übrig sind")
    args = ap.parse_args()

    text = open(args.src, encoding="utf-8").read()
    out, mapping, changed = rebrand(text)

    if args.check:
        idents = collect_identifiers(out)
        leftovers = sorted(t for t in idents if _real_leftover(t))
        print(f"Übrige AI/Biz/Bot-Feature-Bezeichner in {args.dst}: {len(leftovers)}")
        for t in leftovers:
            print("  ", t)
        sys.exit(0 if not leftovers else 1)

    open(args.dst, "w", encoding="utf-8").write(out)

    lines = ["SOH rebrand report", "=" * 64,
             f"source: {args.src}  ->  {args.dst}",
             f"identifiers renamed: {changed}",
             f"distinct names:      {len(mapping)}",
             "=" * 64, ""]
    for old in sorted(mapping, key=lambda k: (len(k), k)):
        lines.append(f"{old}  ->  {mapping[old]}")
    open(args.report, "w", encoding="utf-8").write("\n".join(lines))

    # Wire-Kompatibilität: Struktur (Bezeichner entfernt) + Feldnummern
    def strip(s): return IDENT.sub("@", s)
    struct_ok = strip(text) == strip(out)
    fa = sorted(re.findall(r"=\s*(\d+)\s*;", text))
    fb = sorted(re.findall(r"=\s*(\d+)\s*;", out))

    # Migration-Check: übrige Feature-Bezeichner?
    idents = collect_identifiers(out)
    leftovers = sorted(t for t in idents if _real_leftover(t))

    # Sicherheit: Kollisionen (verschiedene Quell-Bezeichner -> gleicher
    # Ziel-Bezeichner bricht protoc ab: Enum-Werte sind dateiweit eindeutig,
    # Message-Namen ebenfalls). collect_identifiers gibt eine Menge zurück,
    # daher hier über das volle Mapping (inkl. unveraenderte) pruefen.
    from collections import defaultdict
    src_idents = collect_identifiers(text)
    rev = defaultdict(list)
    for old in src_idents:
        rev[post_rename(rename(old))].append(old)
    dup = sorted(f"{new} <= {sorted(olds)}" for new, olds in rev.items()
                 if len(olds) > 1)
    multi_soh = sorted(t for t in idents if t.count("SOH") > 1 or t.count("soh") > 1)

    print(f"wrote {args.dst} ({len(out)} bytes, {out.count(chr(10))} lines)")
    print(f"wrote {args.report}")
    print(f"renamed: {changed} vorkommen / {len(mapping)} namen")
    print(f"struktur (bezeichner entfernt) identisch: {struct_ok}")
    print(f"feldnummern identisch: {fa == fb}  (felder: {len(fa)})")
    print(f"uebrige AI/Biz/Bot-feature-bezeichner: {len(leftovers)}"
          + ("  -> " + ", ".join(leftovers) if leftovers else ""))
    print(f"doppelte bezeichner (kritisch!): {len(dup)}"
          + ("  -> " + ", ".join(dup[:20]) if dup else ""))
    print(f"namen mit >1x SOH (request A): {len(multi_soh)}"
          + ("  -> " + ", ".join(multi_soh) if multi_soh else ""))


if __name__ == "__main__":
    main()
