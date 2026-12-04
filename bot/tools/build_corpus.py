#!/usr/bin/env python3
"""Construit le corpus du bot documentaire (JSONL) a partir des 4 PDF.

- Code du numerique : 1 chunk = 1 article, avec Livre / Titre / Chapitre / Section.
- PSEN, SND, SNIA (documents strategiques) : chunks de ~250-350 mots, avec numero de page.
Chaque chunk porte un champ `type_source` : 'loi' (contraignant) ou 'strategie' (orientation).
"""
import json, re, subprocess, sys
from pathlib import Path

import os
UP = Path(os.environ.get("PDF_DIR", "/mnt/user-data/uploads"))  # dossier contenant les 4 PDF
OUT = Path(os.environ.get("OUT_DIR", "./out")); OUT.mkdir(parents=True, exist_ok=True)

SOURCES = {
    "code": dict(file="Code_du_Numerique_RDC_MEN_vjtquy.pdf",
                 titre="Code du numérique (Ordonnance-loi n° 23/010 du 13 mars 2023)",
                 type_source="loi"),
    "psen": dict(file="PSEN_V_01_MARS_2026_vdaopn.pdf",
                 titre="Projet de politique sectorielle de l'économie numérique (PSEN, v. mars 2026)",
                 type_source="strategie"),
    "snd":  dict(file="SND-RDC_Version_imprimer_KKO_VF_compressed_o1f6dw.pdf",
                 titre="Stratégie nationale de gouvernance des données de la RDC (SND)",
                 type_source="strategie"),
    "snia": dict(file="SNIA-RDC_FINAL_DRAFT_fl3ckz.pdf",
                 titre="Stratégie nationale de l'intelligence artificielle de la RDC – Horizon 2030 (SNIA)",
                 type_source="strategie"),
}

def pages(pdf):
    """Texte par page (liste), via pdftotext -layout."""
    raw = subprocess.run(["pdftotext", "-layout", str(pdf), "-"],
                         capture_output=True, text=True).stdout
    return raw.split("\f")

# ---------------------------------------------------------------- Code
NOISE = [
    re.compile(r"^\s*Ministère de l.Économie Numérique — Kinshasa.*Page\s+\d+\s*/\s*\d+\s*$"),
    re.compile(r"^\s*RÉPUBLIQUE DÉMOCRATIQUE DU CONGO\s+Code du Numérique\s*$"),
    re.compile(r"^\s*MINISTÈRE DE L.ÉCONOMIE NUMÉRIQUE\s+Ordonnance-loi n° 23/010.*$"),
]
RE_LIVRE   = re.compile(r"^\s*(LIVRE\s+(?:PRÉLIMINAIRE|PREMIER|[IVX]+))\s*:\s*(.*)$")
RE_TITRE   = re.compile(r"^\s*(TITRE\s+[IVX]+)\s*:\s*(.*)$")
RE_CHAP    = re.compile(r"^\s*(CHAPITRE\s+[IVX]+)\s*:\s*(.*)$")
RE_SECTION = re.compile(r"^\s*(Section\s+\d+)\s*:\s*(.*)$")
RE_ART     = re.compile(r"^\s*Article\s+(\d+)(?:\s*(bis|ter|quater))?\s*\.?\s*$")

def build_code():
    cfg = SOURCES["code"]
    pgs = pages(UP / cfg["file"])
    lines = []  # (page, text)
    for i, p in enumerate(pgs, start=1):
        for ln in p.splitlines():
            if any(n.match(ln) for n in NOISE):
                continue
            lines.append((i, ln.rstrip()))

    # sauter la table des matieres : on commence au premier "Article 1."
    start = next(k for k, (_, l) in enumerate(lines) if l.strip().startswith("ORDONNE"))
    ctx = dict(livre="", titre="", chapitre="", section="")
    chunks, cur = [], None
    pending_head = {}  # en-tetes continues sur 2 lignes

    def flush():
        nonlocal cur
        if cur:
            cur["texte"] = re.sub(r"\n{3,}", "\n\n", "\n".join(cur.pop("_l")).strip())
            chunks.append(cur)
        cur = None

    k = start
    while k < len(lines):
        pg, ln = lines[k]
        m = RE_ART.match(ln)
        if m:
            flush()
            num = m.group(1) + (f" {m.group(2)}" if m.group(2) else "")
            cur = dict(id=f"code-art-{num.replace(' ', '-')}", source="code",
                       type_source=cfg["type_source"], document=cfg["titre"],
                       article=num, page=pg, **{k2: v for k2, v in ctx.items()}, _l=[])
        else:
            # hierarchie (une ligne de titre peut se poursuivre a la ligne suivante)
            for rx, key in ((RE_LIVRE, "livre"), (RE_TITRE, "titre"),
                            (RE_CHAP, "chapitre"), (RE_SECTION, "section")):
                mm = rx.match(ln)
                if mm:
                    label, rest = mm.group(1), mm.group(2).strip()
                    # continuation eventuelle (ligne suivante en MAJUSCULES sans 'Article')
                    nxt = lines[k + 1][1].strip() if k + 1 < len(lines) else ""
                    if nxt and nxt.upper() == nxt and not RE_ART.match(nxt) \
                       and not any(r.match(nxt) for r in (RE_LIVRE, RE_TITRE, RE_CHAP, RE_SECTION)):
                        rest += " " + nxt; k += 1
                    ctx[key] = f"{label} : {rest}"
                    # un niveau superieur remet a zero les niveaux inferieurs
                    order = ["livre", "titre", "chapitre", "section"]
                    for low in order[order.index(key) + 1:]:
                        ctx[low] = ""
                    break
            else:
                if cur is not None:
                    cur["_l"].append(ln)
        k += 1
    flush()
    return split_long(chunks)

RE_DEF = re.compile(r"^\s*(\d+)\.\s+([^:\n]{1,120}?)\s*:")

def split_long(chunks, max_words=350):
    """Article > max_words : decoupe par definition numerotee ou par paragraphes."""
    out = []
    for c in chunks:
        if len(c["texte"].split()) <= max_words:
            out.append(c); continue
        parts, buf, w = [], [], 0
        for para in re.split(r"\n(?=\s*\d+\.\s|\s*[a-z]\)\s|\s*-\s)|\n\s*\n", c["texte"]):
            pw = len(para.split())
            if buf and w + pw > max_words:
                parts.append("\n".join(buf)); buf, w = [], 0
            buf.append(para); w += pw
        if buf: parts.append("\n".join(buf))
        for i, p in enumerate(parts, 1):
            d = dict(c); d["texte"] = p.strip()
            d["id"] = f"{c['id']}-p{i}"; d["partie"] = f"{i}/{len(parts)}"
            out.append(d)
    return out

# ---------------------------------------------------------------- Strategies
def words(s): return len(s.split())

def build_strategy(key, target=300, hard_max=420):
    cfg = SOURCES[key]
    pgs = pages(UP / cfg["file"])
    chunks, buf, buf_pages, n = [], [], [], 0

    def flush():
        nonlocal buf, buf_pages, n
        txt = re.sub(r"[ \t]+", " ", "\n".join(buf)).strip()
        txt = re.sub(r"\n{3,}", "\n\n", txt)
        if words(txt) >= 40:
            n += 1
            p0, p1 = min(buf_pages), max(buf_pages)
            chunks.append(dict(id=f"{key}-{n:04d}", source=key, type_source=cfg["type_source"],
                               document=cfg["titre"], article="", livre="", titre="", chapitre="",
                               section="", page=p0, page_fin=p1, texte=txt))
        buf, buf_pages = [], []

    for i, p in enumerate(pgs, start=1):
        for para in re.split(r"\n\s*\n", p):
            para = para.strip()
            if not para or re.fullmatch(r"\d+", para):
                continue
            if sum(words(x) for x in buf) + words(para) > hard_max and buf:
                flush()
            buf.append(para); buf_pages.append(i)
            if sum(words(x) for x in buf) >= target:
                flush()
    if buf: flush()
    return chunks

def main():
    allc = build_code()
    for k in ("psen", "snd", "snia"):
        allc += build_strategy(k)
    with open(OUT / "corpus.jsonl", "w", encoding="utf-8") as f:
        for c in allc:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    from collections import Counter
    print("Chunks par source:", dict(Counter(c["source"] for c in allc)))
    print("Total:", len(allc))

if __name__ == "__main__":
    main()
