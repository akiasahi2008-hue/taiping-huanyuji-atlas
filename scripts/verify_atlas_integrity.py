#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
『太平寰宇記』歴史GIS 受け入れ検証スクリプト（第3回レビュー R3-10 拡張版）
検査項目:
  1. 件数・形式整合（JSON / CSV / GeoJSON / JS バンドル / HTML / README / Notebook）
  2. テキスト型（全 _ja / figures_ja 要素が str か）と未訳・原文同一件数レポート
  3. 同名州府 ID 解決（全描画エッジに source_id/target_id があり 1,000km超取り違えがないこと）
  4. 三辺測量（trilaterated フラグ・誤差分布・100km超リスト）
  5. 里程（完全重複0・（闕）汚染0・自己ループ0・異常乖離件数レポート）
  6. 県・古跡（重複0・道別県配置率レポート）
  7. 四夷（初期範囲外件数・coord_note件数・"榆"検索ヒット・本文空0）
  8. 欠測フィールド内訳レポート・OGP/LICENSE/<noscript>/古跡フィルタ/フォールバック統一検査
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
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

    data_bundle = load_js_bundle(JS / "taiping_atlas_data.js", "window.TAIPING_ATLAS_DATA = ")
    texts_bundle = load_js_bundle(JS / "taiping_atlas_texts.js", "window.TAIPING_ATLAS_TEXTS = ")
    meta = data_bundle["meta"]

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

    # 2. Text types & translation coverage (R3-01)
    for pid, tp in texts_bundle["prefectures"].items():
        for k in ("history_ja", "customs_ja", "surnames_ja"):
            if not isinstance(tp.get(k, ""), str):
                errors.append(f"Non-str {k} in texts.prefectures[{pid}]")
        for fg in tp.get("figures_ja") or []:
            if not isinstance(fg, str):
                errors.append(f"Non-str figures_ja item in {pid}")
    for i, tc in enumerate(texts_bundle["counties"]):
        if not isinstance(tc[1], str):
            errors.append(f"Non-str intro_ja in texts.counties[{i}]")
    for i, tl in enumerate(texts_bundle["landmarks"]):
        if not isinstance(tl[1], str):
            errors.append(f"Non-str desc_ja in texts.landmarks[{i}]")
    for i, ts in enumerate(texts_bundle["siyi"]):
        for k in ("history_ja", "customs_ja", "sizhi_ja"):
            if not isinstance(ts.get(k, ""), str):
                errors.append(f"Non-str {k} in texts.siyi[{i}]")

    lm_same = sum(1 for l in lms if (l.get("desc_ja") or "").strip() == (l.get("desc") or "").strip())
    fig_same = sum(
        1 for p in prefs for f, fj in zip(p.get("figures") or [], p.get("figures_ja") or []) if f.strip() == fj.strip()
    )

    # 3. County & Landmark duplicates + placement rate by Dao (R3-05, R3-06)
    seen_c = set()
    for c in cnts:
        key = (c["vol"], c["prefecture"], c["name"])
        if key in seen_c:
            errors.append(f"Duplicate county record: {key}")
        seen_c.add(key)

    seen_l = set()
    for l in lms:
        key = (l["prefecture"], l["county"], l["name"])
        if key in seen_l:
            errors.append(f"Duplicate landmark record: {key}")
        seen_l.add(key)

    if len(p_map["卷001_開封府"]["county_names"]) != 16:
        errors.append("開封府 county_names != 16")
    if len(p_map["卷097_婺州"]["county_names"]) != 7:
        errors.append("婺州 county_names != 7")
    if (p_map["卷088_瀘州"]["east_west_li"], p_map["卷088_瀘州"]["north_south_li"]) != (478, 563):
        errors.append("瀘州 州境 mismatch")

    dao_listed = Counter()
    dao_mapped = Counter()
    for p in prefs:
        dao_listed[p["dao"]] += len(p.get("county_names", []))
    for c in cnts:
        dao_mapped[c["dao"]] += 1

    # 4. Distances & ID resolution (R3-02, R3-04)
    seen_d = set()
    for d in dists:
        if d["source"] == d["target"]:
            errors.append(f"Self-loop distance: {d}")
        if "闕" in d.get("target", "") or "闕" in d.get("target_detail", ""):
            errors.append(f"（闕） contaminated distance: {d}")
        if d.get("edge_type") not in ("capital", "pref_center", "border_or_county"):
            errors.append(f"Invalid/missing edge_type: {d}")
        key = (d["vol"], d["source"], d["target"], d.get("target_detail", ""), d["direction"], d["distance_li"])
        if key in seen_d:
            errors.append(f"Exact duplicate distance: {key}")
        seen_d.add(key)

    for e in data_bundle["edges"]:
        if not e.get("source_id") or not e.get("target_id"):
            errors.append(f"Edge missing source_id/target_id: {e}")
        # Check previously mis-resolved same-name edges
        if e["source"] in ("破鹵軍", "平塞軍", "雄州", "威鹵軍", "瀛州", "檀州") and e["target"] in ("霸州", "保州") and e["geodesic_km"] > 500:
            errors.append(f"Same-name edge mis-resolved: {e['source']} -> {e['target']} ({e['geodesic_km']} km)")
        if e["source"] == "梧州" and e["target"] == "儀州" and e["geodesic_km"] > 500:
            errors.append(f"梧州 -> 儀州 mis-resolved: {e['geodesic_km']} km")

    # 5. Trilateration stats & acceptance thresholds
    tri_true = [p for p in prefs_geo if p.get("trilaterated")]
    tri_false = [p for p in prefs_geo if not p.get("trilaterated")]
    tri_gt100 = sorted(
        [(p["id"], p["trilateration_error_km"]) for p in tri_true if (p.get("trilateration_error_km") or 0) > 100],
        key=lambda x: -x[1],
    )
    tri_gt300 = sorted(
        [(p["id"], p["trilateration_error_km"]) for p in tri_true if (p.get("trilateration_error_km") or 0) > 300],
        key=lambda x: -x[1],
    )
    if meta.get("trilateration_median_km", 999) > 31.3:
        errors.append(f"Trilateration median error {meta.get('trilateration_median_km')} km > 31.3 km")
    if meta.get("trilateration_mean_km", 999) > 44.9:
        errors.append(f"Trilateration mean error {meta.get('trilateration_mean_km')} km > 44.9 km")
    if meta.get("trilateration_max_km", 999) > 300.0 or tri_gt300:
        errors.append(f"Trilateration >300km prefectures found: max={meta.get('trilateration_max_km')}, list={tri_gt300}")
    if meta.get("calibration_capital_count", -1) != 0:
        errors.append(f"calibration_capital_count expected 0 (display-only), got {meta.get('calibration_capital_count')}")
    if meta.get("calibration_pref_center_count") != meta.get("calibration_edge_count"):
        errors.append(
            f"calibration_pref_center_count ({meta.get('calibration_pref_center_count')}) != calibration_edge_count ({meta.get('calibration_edge_count')})"
        )
    if not (DATA / "trilateration_anchors.json").exists():
        errors.append("data/trilateration_anchors.json missing")

    # Cross-volume embedded distances check
    xv_leaks = [
        (p["id"], d.get("vol"), d.get("target"))
        for p in prefs
        for d in p.get("distances", [])
        if d.get("vol") and d.get("vol") != p["vol"]
    ]
    if xv_leaks:
        errors.append(f"Cross-volume embedded distances found ({len(xv_leaks)}): {xv_leaks[:5]}")

    # 6. Duplicate-name coordinate separation
    c_heb = {pid: tuple(pg_map[pid]["coord"]) for pid in ("卷071_營州", "卷071_黎州", "卷071_昌州")}
    if len(set(c_heb.values())) != 3:
        errors.append(f"Hebei duplicate coords remain: {c_heb}")

    # 7. Si-Yi checks (R3-07)
    siyi_names = {s["name"] for s in siyi}
    if "風俗物産" in siyi_names:
        errors.append("風俗物産 still in siyi")
    for req_s in ("百濟", "羅刹國", "且末國"):
        if req_s not in siyi_names:
            errors.append(f"Missing Si-Yi state: {req_s}")
    for s in siyi:
        if not s.get("history", "").strip() and not s.get("customs", "").strip():
            errors.append(f"Empty Si-Yi entry: {s['vol']} {s['name']}")
    if not any("榆" in s["name"] for s in siyi):
        errors.append("Cannot search '榆' in siyi names")
    out_of_bounds_siyi = [
        s["name"] for s in data_bundle["siyi"]
        if not (66 <= s["coord"][0] <= 142 and 14 <= s["coord"][1] <= 55)
    ]
    noted_siyi = sum(1 for s in data_bundle["siyi"] if s.get("coord_note"))

    # 8. Cross-format count consistency
    csv_counts = {}
    for name in ("prefectures", "counties", "landmarks", "distances"):
        with open(DATA / f"taiping_huanyuji_{name}.csv", encoding="utf-8-sig") as f:
            csv_counts[name] = sum(1 for _ in csv.reader(f)) - 1
    gj_counts = {
        name: len(json.loads((GJ / f"{name}.geojson").read_text(encoding="utf-8"))["features"])
        for name in ("prefectures", "counties", "landmarks", "distance_network", "siyi_states", "dao_regions")
    }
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

    # 9. HTML / app.js / LICENSE / OGP / fallback consistency (R3-09)
    if not (BASE / "LICENSE").exists():
        errors.append("LICENSE missing")
    html = (BASE / "index.html").read_text(encoding="utf-8")
    for tok in ("<noscript>", 'data-cat="古跡"', "Wikisource", 'property="og:title"', 'name="twitter:card"'):
        if tok not in html:
            errors.append(f"index.html missing {tok}")
    js_txt = (JS / "app.js").read_text(encoding="utf-8")
    for stale in ("0.3713", "0.362"):
        if stale in js_txt:
            errors.append(f"app.js still contains stale fallback {stale}")
    if js_txt.count("(") != js_txt.count(")") or js_txt.count("{") != js_txt.count("}"):
        errors.append("Unbalanced parens/braces in js/app.js")
    readme_txt = (BASE / "README.md").read_text(encoding="utf-8")
    for doc_name, doc_txt in (("index.html", html), ("README.md", readme_txt)):
        for expected_tok in (f"{meta['calibrated_km_per_li']:.4f}", f"{meta['trilateration_median_km']}", f"{meta['trilateration_mean_km']}"):
            if expected_tok not in doc_txt:
                errors.append(f"{doc_name} missing synced stat {expected_tok}")
    if "桂陽監" in p_map and "山河戸" not in (p_map["卷117_桂陽監"].get("household_note") or ""):
        errors.append("桂陽監 missing 山河戸 note")

    # 10. guide.html & header link checks
    guide_path = BASE / "guide.html"
    guide_css_path = BASE / "css" / "guide.css"
    if not guide_path.exists():
        errors.append("guide.html missing")
    if not guide_css_path.exists():
        errors.append("css/guide.css missing")
    if 'id="act-guide-link"' not in html or 'href="guide.html"' not in html:
        errors.append("index.html missing header 'はじめに' link to guide.html")
    ns_match = re.search(r"<noscript>(.*?)</noscript>", html, flags=re.S)
    if not ns_match or 'href="guide.html"' not in ns_match.group(1):
        errors.append("index.html <noscript> missing link to guide.html")
    if "7,427" in html:
        errors.append("index.html still contains stale 7,427 count")
    if html.count('property="og:title"') != 1:
        errors.append(f"index.html duplicate og:title tags: {html.count('property=\"og:title\"')}")
    if guide_path.exists():
        ghtml = guide_path.read_text(encoding="utf-8")
        for tok in (
            'rel="canonical"',
            'https://aki-asahi.com/hobby/史書/太平寰宇記/guide.html',
            'property="og:title"',
            'name="twitter:card"',
            'href="index.html"',
            "404", "1,240", "1,768", "7,387", "192",
            "3,468", "2,773", "2,257", "516",
            "6,544,528", "0.3559", "297", "25.3", "32.7", "243.0", "107", "26",
        ):
            if tok not in ghtml:
                errors.append(f"guide.html missing expected content/stat: {tok}")
    ftp_txt = (BASE / "scripts" / "ftp_upload_taiping.py").read_text(encoding="utf-8")
    if "guide.html" not in ftp_txt:
        errors.append("scripts/ftp_upload_taiping.py missing guide.html")

    print("=== VERIFY ATLAS INTEGRITY REPORT ===")
    print("Meta:", json.dumps(meta, ensure_ascii=False))
    print(f"Calibration breakdown: pref_center={meta.get('calibration_pref_center_count')}, capital={meta.get('calibration_capital_count')} (display-only total={meta.get('capital_edge_count')})")
    print(f"Translations: lm_desc_ja==desc={lm_same}, figures_ja==figures={fig_same}")
    print(f"Trilateration: trilaterated={len(tri_true)}, excluded={len(tri_false)}, median={meta.get('trilateration_median_km')}km, mean={meta.get('trilateration_mean_km')}km, max={meta.get('trilateration_max_km')}km, >100km={len(tri_gt100)}, >300km={len(tri_gt300)}, top5={tri_gt100[:5]}")
    print(f"Cross-volume embedded distances: {len(xv_leaks)}")
    print(f"Anomalies flagged (excluded from trilateration): {sum(1 for e in data_bundle['edges'] if e.get('anomaly_note'))}")
    print(f"Si-Yi: total={len(siyi)}, out_of_initial_bounds={len(out_of_bounds_siyi)}, coord_note={noted_siyi}")
    print(f"Missing fields: seat={sum(1 for p in prefs if not p.get('seat'))}, products={sum(1 for p in prefs if not p.get('products'))}, ew={sum(1 for p in prefs if not p.get('east_west_li'))}, jun={sum(1 for p in prefs if not p.get('jun_name'))}, song_hh={sum(1 for p in prefs if p.get('song_total_households') is None)}, tang_hh={sum(1 for p in prefs if p.get('tang_households') is None)}")
    print("County placement by Dao:", {d: f"{dao_mapped[d]}/{dao_listed[d]}" for d in sorted(dao_listed)})

    if errors:
        print(f"\nFAILED ({len(errors)} issues):")
        for e in errors:
            print("  -", e)
        return 1
    print("\nALL ACCEPTANCE CHECKS PASSED (0 errors)!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
