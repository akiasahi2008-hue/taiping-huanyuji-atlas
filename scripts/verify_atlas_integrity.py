#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
『太平寰宇記』歴史GIS 受け入れ検証スクリプト
JSON / CSV / GeoJSON / JS バンドル / HTML / README / Notebook の件数・整合性・欠落・重複を自動検査する。
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
GJ = BASE / "geojson"
JS = BASE / "js"


def load_js_bundle(path: Path, prefix: str) -> dict:
    raw = path.read_text(encoding="utf-8")
    idx = raw.index(prefix) + len(prefix)
    end = raw.index(";\n", idx)
    return json.loads(raw[idx:end])


def main() -> int:
    errors: list[str] = []

    prefs = json.loads((DATA / "taiping_huanyuji_prefectures.json").read_text(encoding="utf-8"))
    prefs_geo = json.loads((DATA / "taiping_huanyuji_prefectures_geo.json").read_text(encoding="utf-8"))
    cnts = json.loads((DATA / "taiping_huanyuji_counties.json").read_text(encoding="utf-8"))
    lms = json.loads((DATA / "taiping_huanyuji_landmarks.json").read_text(encoding="utf-8"))
    dists = json.loads((DATA / "taiping_huanyuji_distances.json").read_text(encoding="utf-8"))
    siyi = json.loads((DATA / "taiping_huanyuji_siyi.json").read_text(encoding="utf-8"))
    p_map = {p["id"]: p for p in prefs}
    pg_map = {p["id"]: p for p in prefs_geo}

    # 1. Required prefectures & vol_num ordering
    required = [
        "卷028_同州", "卷032_隴州", "卷034_邠州", "卷037_通遠軍", "卷050_寧化軍",
        "卷077_雅州", "卷084_龍州", "卷088_富順監", "卷103_宣州", "卷103_廣德軍",
        "卷146_荊州", "卷146_荊門軍", "卷157_廣州", "卷170_交州", "卷170_峯州",
    ]
    for r in required:
        if r not in p_map:
            errors.append(f"MISSING required prefecture: {r}")

    if [p["vol_num"] for p in prefs] != sorted(p["vol_num"] for p in prefs):
        errors.append("prefectures not sorted by vol_num")

    idx_chen = next((i for i, p in enumerate(prefs) if p["id"] == "卷119_辰州"), None)
    if idx_chen is None or not (prefs[idx_chen - 1]["vol_num"] == 118 and prefs[idx_chen + 1]["vol_num"] == 120):
        errors.append(f"辰州 placement invalid: idx={idx_chen}")

    # 2. County integrity
    seen_c = set()
    for c in cnts:
        key = (c["vol"], c["prefecture"], c["name"])
        if key in seen_c:
            errors.append(f"Duplicate county record: {key}")
        seen_c.add(key)

    if len(p_map["卷001_開封府"]["county_names"]) != 16:
        errors.append(f"開封府 county_names count={len(p_map['卷001_開封府']['county_names'])} (expected 16)")
    if len(p_map["卷097_婺州"]["county_names"]) != 7:
        errors.append(f"婺州 county_names count={len(p_map['卷097_婺州']['county_names'])} (expected 7)")

    bad_tokens = {
        "一縣割出", "富順為監", "二縣廢", "綿水經南", "思晏長寧州",
        "與府同置", "已", "風俗", "與魏州同", "即舊興古郡", "東陵無戶口",
        "元領縣四", "管戶主一",
    }
    for p in prefs:
        cns = p.get("county_names", [])
        if len(cns) != len(set(cns)):
            errors.append(f"Duplicate county_names in {p['id']}")
        for cn in cns:
            if cn in bad_tokens:
                errors.append(f"Bad county_name token in {p['id']}: {cn}")

    # 3. Distance integrity
    for d in dists:
        if d["source"] == d["target"]:
            errors.append(f"Self-loop distance: {d}")
        if "闕" in d.get("target", "") or "闕" in d.get("target_detail", ""):
            errors.append(f"（闕） contaminated distance: {d}")
        if d.get("edge_type") not in ("capital", "pref_center", "border_or_county"):
            errors.append(f"Invalid/missing edge_type: {d}")

    if len(p_map["卷088_瀘州"]["distances"]) > 10:
        errors.append(f"瀘州 still has too many distances: {len(p_map['卷088_瀘州']['distances'])}")

    # 4. Duplicate-name coordinate separation (營州 / 黎州 / 昌州)
    c_heb = {pid: tuple(pg_map[pid]["coord"]) for pid in ("卷071_營州", "卷071_黎州", "卷071_昌州")}
    if len(set(c_heb.values())) != 3:
        errors.append(f"Hebei duplicate coords remain: {c_heb}")

    # 5. Si-Yi checks
    siyi_names = {s["name"] for s in siyi}
    if "風俗物産" in siyi_names:
        errors.append("風俗物産 still in siyi")
    for req_s in ("百濟", "羅刹國", "且末國"):
        if req_s not in siyi_names:
            errors.append(f"Missing Si-Yi state: {req_s}")
    for s in siyi:
        if not s.get("history", "").strip() and not s.get("customs", "").strip():
            errors.append(f"Empty Si-Yi entry: {s['vol']} {s['name']}")

    # 6. Translations & notes
    if any(not p.get("history_ja") for p in prefs):
        errors.append(f"prefs missing history_ja: {[p['id'] for p in prefs if not p.get('history_ja')]}")
    if any(not c.get("intro_ja") for c in cnts):
        errors.append("counties missing intro_ja")
    if any(not l.get("desc_ja") for l in lms):
        errors.append("landmarks missing desc_ja")
    if any(not s.get("history_ja") for s in siyi):
        errors.append(f"siyi missing history_ja: {[s['name'] for s in siyi if not s.get('history_ja')]}")
    if "山河戸" not in (p_map["卷117_桂陽監"].get("household_note") or ""):
        errors.append("桂陽監 missing 山河戸 note")

    # 7. Cross-format count consistency
    csv_counts = {}
    for name in ("prefectures", "counties", "landmarks", "distances"):
        with open(DATA / f"taiping_huanyuji_{name}.csv", encoding="utf-8-sig") as f:
            csv_counts[name] = sum(1 for _ in csv.reader(f)) - 1
    gj_counts = {
        name: len(json.loads((GJ / f"{name}.geojson").read_text(encoding="utf-8"))["features"])
        for name in ("prefectures", "counties", "landmarks", "distance_network", "siyi_states", "dao_regions")
    }
    data_bundle = load_js_bundle(JS / "taiping_atlas_data.js", "window.TAIPING_ATLAS_DATA = ")
    texts_bundle = load_js_bundle(JS / "taiping_atlas_texts.js", "window.TAIPING_ATLAS_TEXTS = ")
    meta = data_bundle["meta"]

    checks = [
        ("prefectures", len(prefs), csv_counts["prefectures"], gj_counts["prefectures"], meta["prefecture_count"], len(texts_bundle["prefectures"])),
        ("counties", len(cnts), csv_counts["counties"], gj_counts["counties"], meta["county_count"], len(texts_bundle["counties"])),
        ("landmarks", len(lms), csv_counts["landmarks"], gj_counts["landmarks"], meta["landmark_count"], len(texts_bundle["landmarks"])),
        ("distances_total", len(dists), csv_counts["distances"], meta["total_distance_records"]),
        ("distance_edges", len(data_bundle["edges"]), gj_counts["distance_network"], meta["distance_edge_count"]),
        ("siyi", len(siyi), gj_counts["siyi_states"], meta["siyi_count"], len(texts_bundle["siyi"])),
    ]
    for row in checks:
        if len(set(row[1:])) != 1:
            errors.append(f"Count mismatch for {row[0]}: {row[1:]}")

    # 8. HTML / README / LICENSE / Notebook sanity
    if not (BASE / "LICENSE").exists():
        errors.append("LICENSE file missing")
    html = (BASE / "index.html").read_text(encoding="utf-8")
    if "<noscript>" not in html:
        errors.append("index.html missing <noscript>")
    if 'data-cat="古跡"' not in html:
        errors.append("index.html missing 古跡 filter pill")
    if "Wikisource" not in html:
        errors.append("index.html missing Wikisource attribution")

    stale_pat = re.compile(r"\b(387|389|1,150|1,196|6,934|7,227|7,309|2,513|3,356|3,223|203|193|403|1,241|7,432|189)\b|三京")
    for fpath in (BASE / "index.html", BASE / "js" / "app.js", BASE / "README.md", BASE / "notebooks" / "taiping_huanyuji_gis_pipeline.ipynb"):
        txt = fpath.read_text(encoding="utf-8")
        for i, line in enumerate(txt.splitlines(), 1):
            if stale_pat.search(line):
                errors.append(f"Stale number/term in {fpath.name}:L{i}: {line.strip()[:80]}")

    # 9. Balanced delimiter check on js/app.js
    js_txt = (JS / "app.js").read_text(encoding="utf-8")
    if js_txt.count("(") != js_txt.count(")") or js_txt.count("{") != js_txt.count("}"):
        errors.append("Unbalanced parens/braces in js/app.js")

    print("=== VERIFY ATLAS INTEGRITY REPORT ===")
    print("Meta:", json.dumps(meta, ensure_ascii=False))
    if errors:
        print(f"\nFAILED ({len(errors)} issues):")
        for e in errors:
            print("  -", e)
        return 1
    print("\nALL ACCEPTANCE CHECKS PASSED (0 errors)!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
