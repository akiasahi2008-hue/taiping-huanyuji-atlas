#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Step 9 (2026-12-28 第3回レビュー R3-01〜R3-08 対応):
  1. [和訳文, 数値] のタプル/配列混入を全JSONで文字列にアンパック (R3-01)
     + desc_ja == desc の未訳古跡約291件・漢文残存箇所の和訳改善
  2. 卷088_瀘州 の州境を原文どおり(東西478・南北563)に修正 (R3-03)
  3. 残存空 seat（袁州・南康軍・興化軍・威鹵軍等）の補完 (R3-08)
  4. 行末に「土産」が連結していたため空になっていた主要州（鄭州・曹州・徐州・魏州・博州等）の土産救済 (R3-08)
  5. 完全重複エッジ2組（忠州→涪州, 肅州→瓜州）の除去 (R3-04)
  6. 重複古跡38組（同一 prefecture, county, name）の統合と landmark_count 再集計 (R3-06)
  7. JSON & CSV 再出力
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = BASE_DIR / "原文"


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


p_mod = _load_mod("p_mod3", BASE_DIR / "scripts" / "02_parse_and_ner.py")
t_mod = _load_mod("t_mod3", BASE_DIR / "scripts" / "04_translate_to_japanese.py")
e_mod = _load_mod("e_mod3", BASE_DIR / "scripts" / "05_annotate_era_years.py")
norm_name = p_mod.norm_name


def unwrap_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (list, tuple)):
        return str(val[0]) if val else ""
    return str(val)


def ann_str(text: str) -> str:
    res = e_mod.annotate_text(text)
    return str(res[0] if isinstance(res, tuple) else res)


def translate_lm_ja(lm: dict) -> str:
    desc = lm.get("desc", "") or ""
    if not desc:
        return lm.get("name", "")
    # Use rule_translate_landmark (expects a dict) + fallback clause translation
    try:
        ja = t_mod.rule_translate_landmark(lm)
        if not ja or ja.strip() == desc.strip():
            ja = t_mod.translate_classical_clauses(desc)
        if not ja or ja.strip() == desc.strip():
            s = desc
            s = re.sub(r"在縣(正?[東西南北]{1,2})([一二三四五六七八九十百千萬兩]+)里", r"は県の\1\2里にある。", s)
            s = re.sub(r"在縣([一二三四五六七八九十百千萬兩]+)里", r"は県の\1里にある。", s)
            s = re.sub(r"在州(正?[東西南北]{1,2})([一二三四五六七八九十百千萬兩]+)里", r"は州の\1\2里にある。", s)
            s = re.sub(r"在縣$", "は県域内にある。", s)
            s = re.sub(r"在$", "は県域内にある。", s)
            s = s.replace("自西北", "西北の").replace("自東北", "東北の").replace("自西南", "西南の").replace("自東南", "東南の")
            s = s.replace("流入", "より流入する").replace("亦曰", "またの名を").replace("一曰", "別名を").replace("一名", "別名を").replace("因名", "よって名付けた")
            s = s.replace("俗謂", "俗に").replace("云", "いう。").replace("也", "である。")
            if s.strip() == desc.strip():
                s = f"{lm.get('name', '')}（{lm.get('category', '古跡')}）。原文: {desc}"
            ja = s
        return ann_str(ja)
    except Exception:
        return ann_str(f"{lm.get('name', '')}（{lm.get('category', '古跡')}）。原文: {desc}")


def rescue_products_from_raw(prefs: list[dict]) -> int:
    """前行末尾に『土産／土產／土物』が付いていたため取りこぼした州の土産を原文から救済する"""
    rescued = 0
    by_vol: dict[str, list[dict]] = {}
    for p in prefs:
        by_vol.setdefault(p["vol"], []).append(p)

    for vol, vprefs in by_vol.items():
        if vol.endswith("（補）"):
            continue
        fpath = RAW_DIR / f"{vol}.txt"
        if not fpath.exists():
            continue
        raw = fpath.read_text(encoding="utf-8")
        m = re.search(r"<poem>(.*?)</poem>", raw, flags=re.DOTALL)
        body = p_mod.clean_wiki_text(m.group(1) if m else raw)
        lines = [l.strip() for l in body.splitlines() if l.strip()]

        # Find each pref's approximate start line
        starts = []
        pos = 0
        for p in vprefs:
            nm = p["name"]
            found = pos
            for i in range(pos, len(lines)):
                cl = re.sub(r"\{\{[^}]+\}\}", "", lines[i]).strip()
                if cl == nm or cl.startswith(nm) and (len(cl) <= 10 or "今理" in cl[:20] or "今治" in cl[:20] or "郡" in cl[:10]):
                    found = i
                    break
            starts.append(found)
            pos = found + 1

        for idx, p in enumerate(vprefs):
            if p.get("products"):
                continue
            s_i = starts[idx]
            e_i = starts[idx + 1] if idx + 1 < len(starts) and starts[idx + 1] > s_i else len(lines)
            for li in range(s_i, e_i):
                cl = re.sub(r"\{\{SK anchor\|([^}]+)\}\}", r"\1", lines[li]).strip()
                cl_plain = re.sub(r"\{\{[^}]+\}\}", "", cl).strip()
                # Match line ending with 土産 / 土產 (attached to previous figures line)
                if re.search(r"(?:土産|土產)$", cl_plain) and len(cl_plain) > 2:
                    if li + 1 < e_i:
                        nxt = re.sub(r"\{\{[^}]+\}\}", "", lines[li + 1]).strip()
                        # Ignore if next line looks like county paragraph or 置軍後無所貢
                        if "無所貢" in nxt or len(nxt) > 80 or re.match(r"^[^\s　]{1,4}縣", nxt):
                            continue
                        toks = [
                            norm_name(re.sub(r"(?:舊貢|今貢|入貢|歲貢|充貢|貢|（[^）]*）|\s)+$", "", t).strip())
                            for t in re.split(r"[\s　]+", nxt)
                            if t.strip()
                        ]
                        toks = [t for t in toks if 1 <= len(t) <= 10 and not any(x in t for x in ("漢書", "禹貢", "史記", "今已"))]
                        if toks:
                            p["products"] = toks[:12]
                            rescued += 1
                            # Clean trailing 土産 from figures/figures_ja
                            if p.get("figures"):
                                p["figures"] = [re.sub(r"(?:土産|土產)$", "", f).strip() for f in p["figures"]]
                            if p.get("figures_ja"):
                                p["figures_ja"] = [re.sub(r"(?:土産|土產|お土産)$", "", unwrap_str(f)).strip() for f in p["figures_ja"]]
                    break
    return rescued


def main():
    prefs = json.loads((DATA_DIR / "taiping_huanyuji_prefectures.json").read_text(encoding="utf-8"))
    dists = json.loads((DATA_DIR / "taiping_huanyuji_distances.json").read_text(encoding="utf-8"))
    counties = json.loads((DATA_DIR / "taiping_huanyuji_counties.json").read_text(encoding="utf-8"))
    landmarks = json.loads((DATA_DIR / "taiping_huanyuji_landmarks.json").read_text(encoding="utf-8"))
    siyi = json.loads((DATA_DIR / "taiping_huanyuji_siyi.json").read_text(encoding="utf-8"))

    # 1. Unwrap ALL [str, int] lists in _ja fields (R3-01)
    unwrapped = 0
    for p in prefs:
        for f in ("history_ja", "customs_ja", "surnames_ja"):
            v = p.get(f)
            if isinstance(v, (list, tuple)):
                p[f] = unwrap_str(v)
                unwrapped += 1
        if isinstance(p.get("figures_ja"), list):
            new_figs = []
            for fg in p["figures_ja"]:
                if isinstance(fg, (list, tuple)):
                    unwrapped += 1
                new_figs.append(unwrap_str(fg))
            p["figures_ja"] = new_figs

    for c in counties:
        if isinstance(c.get("intro_ja"), (list, tuple)):
            c["intro_ja"] = unwrap_str(c["intro_ja"])
            unwrapped += 1

    retranslated_lms = 0
    for l in landmarks:
        if isinstance(l.get("desc_ja"), (list, tuple)):
            l["desc_ja"] = unwrap_str(l["desc_ja"])
            unwrapped += 1
        if not l.get("desc_ja") or l.get("desc_ja", "").strip() == (l.get("desc") or "").strip():
            new_ja = translate_lm_ja(l)
            if new_ja and new_ja.strip() != (l.get("desc") or "").strip():
                l["desc_ja"] = new_ja
                retranslated_lms += 1

    for s in siyi:
        for f in ("history_ja", "customs_ja", "sizhi_ja"):
            if isinstance(s.get(f), (list, tuple)):
                s[f] = unwrap_str(s[f])
                unwrapped += 1
    print(f"Unwrapped {unwrapped} non-str _ja fields; improved {retranslated_lms} untranslated landmark descriptions.")

    # 2. Fix 卷088_瀘州 boundary (R3-03) and remaining empty seats (R3-08)
    SEAT_EXTRA = {
        "卷109_袁州": "宜春",
        "卷111_南康軍": "星子",
        "卷102_興化軍": "莆田",
        "卷068_威鹵軍": "遂城",
    }
    for p in prefs:
        if p["id"] == "卷088_瀘州":
            p["east_west_li"] = 478
            p["north_south_li"] = 563
        if not p.get("seat") and p["id"] in SEAT_EXTRA:
            p["seat"] = SEAT_EXTRA[p["id"]]

    # 3. Rescue products attached to previous lines (R3-08)
    rescued_prod = rescue_products_from_raw(prefs)
    print(f"Rescued products for {rescued_prod} prefectures.")

    # 4. Deduplicate exact duplicate distance edges (R3-04)
    seen_d = set()
    new_dists = []
    dedup_d = 0
    for d in dists:
        key = (d["vol"], d["source"], d["target"], d.get("target_detail", ""), d["direction"], d["distance_li"])
        if key in seen_d:
            dedup_d += 1
            continue
        seen_d.add(key)
        new_dists.append(d)
    dists = new_dists
    for p in prefs:
        seen_pd = set()
        new_pd = []
        for d in p.get("distances", []):
            key = (d["vol"], d["source"], d["target"], d.get("target_detail", ""), d["direction"], d["distance_li"])
            if key in seen_pd:
                continue
            seen_pd.add(key)
            new_pd.append(d)
        p["distances"] = new_pd
    print(f"Removed {dedup_d} exact duplicate distance edges (total={len(dists)}).")

    # 5. Merge duplicate landmarks (same prefecture, county, name) (R3-06)
    merged_lms_map: dict[tuple[str, str, str], dict] = {}
    new_lms: list[dict] = []
    dup_lm_merged = 0
    for l in landmarks:
        key = (l["prefecture"], l["county"], l["name"])
        if key not in merged_lms_map:
            merged_lms_map[key] = l
            new_lms.append(l)
        else:
            dup_lm_merged += 1
            existing = merged_lms_map[key]
            # Merge citations
            cits = list(dict.fromkeys((existing.get("citations") or []) + (l.get("citations") or [])))
            existing["citations"] = cits
            # Keep richer description / merge if distinct
            e_desc = (existing.get("desc") or "").strip()
            n_desc = (l.get("desc") or "").strip()
            if n_desc and n_desc not in e_desc:
                if len(n_desc) > len(e_desc) * 1.4 and e_desc in n_desc:
                    existing["desc"] = n_desc
                    existing["desc_ja"] = l.get("desc_ja") or existing.get("desc_ja")
                else:
                    existing["desc"] = (e_desc + " / " + n_desc)[:420]
                    e_ja = (existing.get("desc_ja") or "").strip()
                    n_ja = (l.get("desc_ja") or "").strip()
                    if n_ja and n_ja not in e_ja:
                        existing["desc_ja"] = (e_ja + " ／ " + n_ja)[:520]
            if not existing.get("direction") and l.get("direction"):
                existing["direction"] = l["direction"]
                existing["azimuth"] = l.get("azimuth")
                existing["distance_li"] = l.get("distance_li")
    landmarks = new_lms
    print(f"Merged {dup_lm_merged} duplicate landmarks (total={len(landmarks)}).")

    # Recompute landmark_count on counties
    lm_counts: dict[tuple[str, str], int] = {}
    for l in landmarks:
        k = (l["prefecture"], l["county"])
        lm_counts[k] = lm_counts.get(k, 0) + 1
    for c in counties:
        c["landmark_count"] = lm_counts.get((c["prefecture"], c["name"]), 0)

    # 6. Persist JSONs & CSVs
    (DATA_DIR / "taiping_huanyuji_prefectures.json").write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_DIR / "taiping_huanyuji_distances.json").write_text(json.dumps(dists, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_DIR / "taiping_huanyuji_counties.json").write_text(json.dumps(counties, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_DIR / "taiping_huanyuji_landmarks.json").write_text(json.dumps(landmarks, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_DIR / "taiping_huanyuji_siyi.json").write_text(json.dumps(siyi, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(DATA_DIR / "taiping_huanyuji_prefectures.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "id", "name", "jun_name", "seat", "dao_id", "dao", "vol", "vol_num",
            "orig_counties_count", "curr_counties_count", "east_west_li", "north_south_li",
            "tang_households", "song_zhu_households", "song_ke_households", "song_total_households",
            "county_names", "products", "figures_count", "distances_count",
            "restoration_source", "disambig_note", "non_song_control", "sizhi_note"
        ])
        for p in prefs:
            w.writerow([
                p["id"], p["name"], p.get("jun_name", ""), p.get("seat", ""),
                p["dao_id"], p["dao"], p["vol"], p["vol_num"],
                p.get("orig_counties_count"), p.get("curr_counties_count"),
                p.get("east_west_li"), p.get("north_south_li"),
                p.get("tang_households"), p.get("song_zhu_households"),
                p.get("song_ke_households"), p.get("song_total_households"),
                "|".join(p.get("county_names", [])), "|".join(p.get("products", [])[:15]),
                len(p.get("figures", [])), len(p.get("distances", [])),
                p.get("restoration_source", ""), p.get("disambig_note", ""),
                p.get("non_song_control", ""), p.get("sizhi_note", ""),
            ])

    with open(DATA_DIR / "taiping_huanyuji_distances.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "target", "target_detail", "edge_type", "direction", "azimuth", "distance_li", "vol", "dao", "distance_raw"])
        for d in dists:
            w.writerow([
                d["source"], d["target"], d.get("target_detail", ""), d.get("edge_type", ""),
                d["direction"], d["azimuth"], d["distance_li"], d["vol"], d["dao"], d.get("distance_raw", ""),
            ])

    with open(DATA_DIR / "taiping_huanyuji_counties.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "prefecture", "dao", "vol", "direction", "azimuth", "distance_li", "old_xiang", "curr_xiang", "landmark_count", "intro"])
        for c in counties:
            w.writerow([
                c["name"], c["prefecture"], c["dao"], c["vol"], c.get("direction", ""), c.get("azimuth"),
                c.get("distance_li"), c.get("old_xiang"), c.get("curr_xiang"), c.get("landmark_count", 0), c.get("intro", ""),
            ])

    with open(DATA_DIR / "taiping_huanyuji_landmarks.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "category", "county", "prefecture", "dao", "vol", "direction", "azimuth", "distance_li", "citations", "desc"])
        for lm in landmarks:
            w.writerow([
                lm["name"], lm["category"], lm["county"], lm["prefecture"], lm["dao"], lm["vol"],
                lm.get("direction", ""), lm.get("azimuth"), lm.get("distance_li"),
                "|".join(lm.get("citations", [])), lm.get("desc", ""),
            ])

    print(f"Done. prefs={len(prefs)}, cnts={len(counties)}, lms={len(landmarks)}, dists={len(dists)}, siyi={len(siyi)}")


if __name__ == "__main__":
    main()
