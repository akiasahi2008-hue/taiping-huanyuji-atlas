#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Step 7 (2026-12-28 レビュー対応):
既存の和訳・西暦注記・古逸叢書巻113〜118復元・四夷統合を保持しつつ、以下を一括修復する冪等パッチスクリプト:
  1. 欠落州府軍監の完全追加（原文から構造化抽出＋和訳＋西暦注記＋戸口抽出）:
     - 卷028_同州, 卷032_隴州, 卷034_邠州, 卷037_通遠軍, 卷050_寧化軍,
       卷077_雅州, 卷084_龍州, 卷103_宣州, 卷103_廣德軍,
       卷146_荊州, 卷146_荊門軍, 卷157_廣州, 卷170_交州, 卷170_峯州
     （乾州・慶州・夏州・懷安軍・劍州に混入していた後続州の県・古跡・四至を正確に分離移動）
  2. 果州（卷086）の所属県（南充・西充・相如・流溪）および山川古跡の抽出追加
  3. 四至八到0件州（昇州・明州・榮州・韶州・梅州・甘州・肅州・伊州・岷州・廓州・麟州等）の抽出修復
     および壽州（卷129）の興州錯簡四至除外注記
  4. 全州府の郡名（jun_name）誤字・抽出崩れ・欠落の一括監査修正
  5. 環州（卷168 vs 卷171）重複区別注記
  6. 辰州（卷119補）の巻順配置修正 & 原闕巻113〜119の補完フラグ統一
  7. 燕雲十六州・安南・河西西域等の北宋非実効支配地フラグ（non_song_control）付与
  8. 四夷（siyi.json）の巻175「風俗物産」2件を扶桑國・流求國へ統合削除、
     「榆□國」「突厥失國」に注記付与
  9. JSON & CSV (prefectures, distances, counties, landmarks) の一括再出力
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

# Load existing helper modules
def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

p_mod = _load_mod("parse_mod", BASE_DIR / "scripts" / "02_parse_and_ner.py")
t_mod = _load_mod("trans_mod", BASE_DIR / "scripts" / "04_translate_to_japanese.py")
e_mod = _load_mod("era_mod", BASE_DIR / "scripts" / "05_annotate_era_years.py")
h_mod = _load_mod("hh_mod", BASE_DIR / "scripts" / "06_fix_households_and_prefectures.py")

norm_name = p_mod.norm_name
clean_wiki_text = p_mod.clean_wiki_text
extract_distances = p_mod.extract_distances
extract_boundary_span = p_mod.extract_boundary_span
parse_cn_num = p_mod.parse_cn_num
get_dao_by_vol = p_mod.get_dao_by_vol
_parse_landmark_segment = p_mod._parse_landmark_segment
DIR_AZIMUTH = p_mod.DIR_AZIMUTH


def to_ja(text: str, is_landmark: bool = False) -> str:
    if not text:
        return ""
    try:
        if is_landmark:
            ja = t_mod.rule_translate_landmark({"desc": text, "name": "", "category": ""})
        else:
            ja = t_mod.translate_classical_clauses(text)
        if not ja:
            ja = text
        res = e_mod.annotate_text(ja)
        return str(res[0] if isinstance(res, tuple) else res)
    except Exception:
        res = e_mod.annotate_text(text)
        return str(res[0] if isinstance(res, tuple) else res)


def load_vol_lines(vol_num: int) -> list[str]:
    fpath = RAW_DIR / f"卷{vol_num:03d}.txt"
    raw_txt = fpath.read_text(encoding="utf-8")
    m_poem = re.search(r"<poem>(.*?)</poem>", raw_txt, flags=re.DOTALL)
    body = m_poem.group(1) if m_poem else raw_txt
    body = clean_wiki_text(body)
    out = []
    for l in body.splitlines():
        ls = l.strip()
        if not ls:
            continue
        if ls in ("欽定四庫全書", "宋　樂史　撰") or ls.startswith("<史部,"):
            continue
        if re.match(r"^(\{\{SK anchor\|)?太平寰宇記卷", ls):
            continue
        out.append(ls)
    return out


def clean_line_anchor(l: str) -> str:
    return re.sub(r"\{\{SK anchor\|([^}]+)\}\}", r"\1", l).strip()


def clean_for_match(l: str) -> str:
    s = clean_line_anchor(l)
    s = re.sub(r"\{\{[^}]+\}\}", "", s)
    return norm_name(s)


def parse_pref_block(
    vol_num: int,
    pref_name: str,
    jun_name: str,
    seat: str,
    start_marker: str,
    end_marker: str | None = None,
    forced_county_names: list[str] | None = None,
    county_line_markers: list[str] | None = None,
    override_history_ja: str | None = None,
) -> tuple[dict, list[dict], list[dict], list[dict]]:
    """原文巻の指定範囲から1つの州府軍監・所属県・山川古跡・四至八到を厳密に抽出する"""
    vol_id = f"卷{vol_num:03d}"
    dao_id, dao_name = get_dao_by_vol(vol_num)
    raw_lines = load_vol_lines(vol_num)

    # Locate slice
    s_idx = None
    for i, l in enumerate(raw_lines):
        if start_marker in clean_line_anchor(l) or start_marker in clean_for_match(l):
            s_idx = i
            break
    if s_idx is None:
        raise RuntimeError(f"start_marker {start_marker!r} not found in {vol_id}")

    e_idx = len(raw_lines)
    if end_marker:
        for i in range(s_idx + 1, len(raw_lines)):
            la = clean_line_anchor(raw_lines[i])
            lm = clean_for_match(raw_lines[i])
            if end_marker in la or end_marker in lm:
                e_idx = i
                break

    block = raw_lines[s_idx:e_idx]

    # Find history line (first long line with intro text)
    hist_idx = 0
    hist_text = ""
    for i, l in enumerate(block):
        cl = clean_for_match(l)
        if len(cl) > 22 and any(k in cl for k in ["今理", "今治", "理", "禹貢", "春秋", "秦", "漢", "唐", "置", "本"]):
            hist_idx = i
            hist_text = norm_name(re.sub(r"\{\{SK anchor\|([^}]+)\}\}", r"\1", l).strip())
            # Remove trailing section headers accidentally attached
            hist_text = re.sub(r"（[^）]*）$", "", hist_text)
            break

    pref = {
        "id": f"{vol_id}_{pref_name}",
        "name": pref_name,
        "jun_name": jun_name,
        "seat": seat,
        "vol": vol_id,
        "vol_num": vol_num,
        "dao_id": dao_id,
        "dao": dao_name,
        "history": hist_text[:600],
        "orig_counties_count": None,
        "curr_counties_count": None,
        "county_names": list(forced_county_names) if forced_county_names else [],
        "east_west_li": None,
        "north_south_li": None,
        "tang_households": None,
        "song_zhu_households": None,
        "song_ke_households": None,
        "song_total_households": None,
        "household_note": None,
        "customs": "",
        "surnames": "",
        "figures": [],
        "products": [],
        "distances": [],
    }

    p_dists: list[dict] = []
    p_counties: list[dict] = []
    p_landmarks: list[dict] = []
    hh_parts: list[str] = []

    mode = "meta"
    i = hist_idx + 1
    while i < len(block):
        raw_l = block[i]
        cl = clean_line_anchor(raw_l)
        cl_plain = re.sub(r"\{\{[^}]+\}\}", "", cl).strip()
        norm_l = norm_name(cl_plain)

        # Check inline 元領 / 領縣
        if re.search(r"(元領|今領|領縣|領[一二三四五六七八九十]+縣)", cl_plain) and len(cl_plain) < 40:
            m_orig = re.search(r"元領(?:場縣|縣)?([一二三四五六七八九十百]+)", cl_plain)
            m_curr = re.search(r"今(?:領縣|縣)?([一二三四五六七八九十百]+)", cl_plain)
            m_ling = re.search(r"領縣([一二三四五六七八九十百]+)", cl_plain)
            if m_orig:
                pref["orig_counties_count"] = parse_cn_num(m_orig.group(1))
            if m_curr:
                pref["curr_counties_count"] = parse_cn_num(m_curr.group(1))
            elif m_ling and pref["orig_counties_count"] is None:
                pref["orig_counties_count"] = parse_cn_num(m_ling.group(1))
                pref["curr_counties_count"] = parse_cn_num(m_ling.group(1))

            if i + 1 < len(block):
                nxt = clean_line_anchor(block[i + 1])
                # Handle attached 四至八到 at end of county list line (e.g., 交州)
                has_inline_sizhi = False
                if re.search(r"四至[八入]到$", nxt):
                    nxt = re.sub(r"四至[八入]到$", "", nxt)
                    has_inline_sizhi = True
                if not forced_county_names:
                    nxt_c = re.sub(r"（[^）]*）", "", nxt)
                    nxt_c = re.sub(r"(?:州境|府境|軍境|監境)$", "", nxt_c.strip())
                    nxt_c = re.sub(r"[\s　]*[^\s　]{1,4}入[^\s　]{1,4}(?:州|府|軍|監)", "", nxt_c)
                    if len(nxt_c) < 120 and "境" not in nxt_c and "四至" not in nxt_c and "至東京" not in nxt_c:
                        toks = [norm_name(t) for t in re.split(r"[\s　]+", nxt_c) if t.strip()]
                        for t in toks:
                            if 1 <= len(t) <= 5 and t not in pref["county_names"]:
                                pref["county_names"].append(t)
                        i += 1
                if has_inline_sizhi:
                    mode = "sizhi"
            i += 1
            continue

        # Check county detail paragraph
        matched_c = None
        if county_line_markers:
            for mk in county_line_markers:
                if norm_l.startswith(mk) and len(norm_l) >= 12:
                    matched_c = mk if mk.endswith("縣") else mk + "縣"
                    break
        else:
            for kc in pref["county_names"]:
                kc_base = kc[:-1] if kc.endswith("縣") and len(kc) >= 3 else kc
                if mode in ("tuchan", "fengsu", "xingshi", "renwu", "counties", "hu", "sizhi") and (
                    norm_l.startswith(kc_base + "縣")
                    or (
                        len(kc_base) >= 2
                        and norm_l.startswith(kc_base)
                        and any(k in norm_l[:30] for k in ("鄉", "本漢", "漢", "州所理", "西北", "東北", "西南", "東南"))
                    )
                ):
                    if len(norm_l) > 12 and not any(norm_l.startswith(x) for x in ("沙苑",)):
                        matched_c = kc_base + "縣"
                        break

        if matched_c and mode != "meta":
            mode = "counties"
            # Check if 沙苑監 line etc.
            head_part = norm_l[:30]
            dir_c = ""
            dist_c = None
            m_dc = re.search(r"(正?[東西南北]{1,2})([一二三四五六七八九十百千萬兩]+)里", head_part)
            if m_dc:
                dir_c = m_dc.group(1)
                dist_c = parse_cn_num(m_dc.group(2))
            m_old_x = re.search(r"(?:舊|元)([一二三四五六七八九十百]+)鄉", norm_l[:45])
            m_new_x = re.search(r"(?:今|見管|依舊)([一二三四五六七八九十百]+)鄉", norm_l[:45])
            segs = [s.strip() for s in cl_plain.split("　") if s.strip()]
            c_intro = norm_name((segs[0] if segs else cl_plain)[:350])
            c_obj = {
                "name": matched_c,
                "prefecture": pref_name,
                "vol": vol_id,
                "dao_id": dao_id,
                "dao": dao_name,
                "direction": dir_c,
                "azimuth": DIR_AZIMUTH.get(dir_c) if dir_c else None,
                "distance_li": dist_c,
                "old_xiang": parse_cn_num(m_old_x.group(1)) if m_old_x else None,
                "curr_xiang": parse_cn_num(m_new_x.group(1)) if m_new_x else None,
                "intro": c_intro,
                "intro_ja": to_ja(c_intro),
                "landmark_count": 0,
            }
            p_counties.append(c_obj)
            for seg in segs[1:]:
                lm = _parse_landmark_segment(seg, matched_c, pref_name, vol_id, dao_name)
                if lm:
                    lm["desc_ja"] = to_ja(lm["desc"], is_landmark=True)
                    p_landmarks.append(lm)
                    c_obj["landmark_count"] += 1
            i += 1
            continue

        # Section headers
        if cl_plain in ("州境", "府境", "軍境", "監境") or cl_plain.endswith(("州境", "府境", "軍境", "監境")):
            mode = "jing"
            i += 1
            continue
        if ("四至八到" in cl_plain or "四至入到" in cl_plain or "圖經無八到" in cl_plain) and len(cl_plain) <= 14:
            mode = "sizhi"
            i += 1
            continue
        if re.search(r"四至[八入]到$", cl_plain) and len(cl_plain) > 14:
            span = extract_boundary_span(cl_plain)
            if span["east_west_li"]:
                pref["east_west_li"] = span["east_west_li"]
            if span["north_south_li"]:
                pref["north_south_li"] = span["north_south_li"]
            mode = "sizhi"
            i += 1
            continue
        if cl_plain in ("户", "戸", "戶"):
            mode = "hu"
            i += 1
            continue
        if mode == "sizhi" and cl_plain.endswith(("户", "戸", "戶")) and "至" in cl_plain:
            # Handle trailing 户 on sizhi line (e.g., 寧化軍)
            edges = extract_distances(cl_plain[:-1], pref_name, vol_id, dao_name)
            p_dists.extend(edges)
            mode = "hu"
            i += 1
            continue
        if cl_plain.startswith("風俗") and len(cl_plain) <= 15:
            mode = "fengsu"
            if len(cl_plain) > 2:
                pref["customs"] = cl_plain[2:].strip()
            i += 1
            continue
        if cl_plain.startswith("姓氏") and len(cl_plain) <= 10:
            mode = "xingshi"
            i += 1
            continue
        if cl_plain.startswith("人物") and len(cl_plain) <= 10:
            mode = "renwu"
            i += 1
            continue
        if cl_plain.startswith(("土産", "土產")):
            mode = "tuchan"
            i += 1
            continue

        # Body handling
        if mode == "jing":
            span = extract_boundary_span(cl_plain)
            if span["east_west_li"]:
                pref["east_west_li"] = span["east_west_li"]
            if span["north_south_li"]:
                pref["north_south_li"] = span["north_south_li"]
        elif mode == "sizhi":
            if "風俗" in cl_plain and len(cl_plain) < 40 and "至" not in cl_plain:
                mode = "fengsu"
            else:
                # Handle inline trailing 風俗
                s_part = cl_plain
                if s_part.endswith("風俗"):
                    s_part = s_part[:-2]
                    mode = "fengsu"
                # Handle line starting with 皇朝管户...風俗
                if s_part.startswith(("皇朝", "唐開元")):
                    hh_parts.append(s_part)
                    if "風俗" in s_part:
                        mode = "fengsu"
                else:
                    edges = extract_distances(s_part, pref_name, vol_id, dao_name)
                    p_dists.extend(edges)
        elif mode == "hu":
            # Check trailing 風俗
            if cl_plain.endswith("風俗"):
                hh_parts.append(cl_plain[:-2])
                mode = "fengsu"
            else:
                hh_parts.append(cl_plain)
        elif mode == "fengsu":
            if "姓氏" in cl_plain and cl_plain.endswith("姓氏"):
                pref["customs"] += cl_plain[:-2].strip()
                mode = "xingshi"
            else:
                pref["customs"] += cl_plain + " "
        elif mode == "xingshi":
            pref["surnames"] += cl_plain + " / "
        elif mode == "renwu":
            for seg in cl_plain.split("　"):
                seg = seg.strip()
                if seg and seg not in ("闕", "人物無"):
                    pref["figures"].append(norm_name(seg[:80]))
        elif mode == "tuchan":
            for seg in cl_plain.split("　"):
                s = norm_name(re.sub(r"（[^）]*）", "", seg).strip())
                if 1 <= len(s) <= 12:
                    pref["products"].append(s)
        elif mode == "counties" and p_counties:
            last_c = p_counties[-1]
            for seg in cl_plain.split("　"):
                seg = seg.strip()
                lm = _parse_landmark_segment(seg, last_c["name"], pref_name, vol_id, dao_name)
                if lm:
                    lm["desc_ja"] = to_ja(lm["desc"], is_landmark=True)
                    p_landmarks.append(lm)
                    last_c["landmark_count"] += 1

        i += 1

    # Household extraction
    hh_str = " ".join(hh_parts)
    if hh_str:
        hh_res = h_mod.extract_households_fixed(hh_str)
        pref["tang_households"] = hh_res["tang_kaiyuan"]
        pref["song_zhu_households"] = hh_res["song_zhu"]
        pref["song_ke_households"] = hh_res["song_ke"]
        pref["song_total_households"] = hh_res["song_total"]
        if hh_res["song_total"] is None:
            pref["household_note"] = h_mod.classify_missing_song_note(pref, hh_res, hh_str)
        else:
            pref["household_note"] = hh_res.get("song_note")
    else:
        pref["household_note"] = h_mod.classify_missing_song_note(pref, {}, "")

    pref["distances"] = p_dists
    pref["customs"] = norm_name(pref["customs"].strip())
    pref["surnames"] = norm_name(pref["surnames"].strip(" /"))
    pref["history_ja"] = override_history_ja if override_history_ja else to_ja(pref["history"])
    pref["customs_ja"] = to_ja(pref["customs"]) if pref["customs"] else ""
    if pref["surnames"]:
        try:
            pref["surnames_ja"] = t_mod.translate_surnames_str(pref["surnames"])
        except Exception:
            pref["surnames_ja"] = pref["surnames"]
    if pref["figures"]:
        try:
            pref["figures_ja"] = [e_mod.annotate_text(t_mod.translate_figure_str(fg)) for fg in pref["figures"]]
        except Exception:
            pref["figures_ja"] = list(pref["figures"])

    # Ensure curr_counties_count populated
    if pref["curr_counties_count"] is None and pref["county_names"]:
        pref["curr_counties_count"] = len(pref["county_names"])

    return pref, p_dists, p_counties, p_landmarks


def extract_sizhi_only_from_vol(vol_num: int, pref_name: str, start_marker: str, end_marker: str | None = None) -> list[dict]:
    """特定の州の四至八到だけを原文から抽出する"""
    vol_id = f"卷{vol_num:03d}"
    dao_id, dao_name = get_dao_by_vol(vol_num)
    raw_lines = load_vol_lines(vol_num)
    s_idx = None
    for i, l in enumerate(raw_lines):
        if start_marker in clean_line_anchor(l) or start_marker in clean_for_match(l):
            s_idx = i
            break
    if s_idx is None:
        return []
    e_idx = len(raw_lines)
    if end_marker:
        for i in range(s_idx + 1, len(raw_lines)):
            la = clean_line_anchor(raw_lines[i])
            lm = clean_for_match(raw_lines[i])
            if end_marker in la or end_marker in lm:
                e_idx = i
                break
    block = raw_lines[s_idx:e_idx]
    in_sizhi = False
    edges = []
    for l in block:
        cl = re.sub(r"\{\{[^}]+\}\}", "", clean_line_anchor(l)).strip()
        if not in_sizhi:
            if "四至八到" in cl or "四至入到" in cl or "圖經無八到" in cl:
                in_sizhi = True
                m_after = re.split(r"(?:四至[八入]到|圖經無八到)", cl, maxsplit=1)
                if len(m_after) > 1 and "至" in m_after[1]:
                    edges.extend(extract_distances(m_after[1], pref_name, vol_id, dao_name))
            continue
        if cl in ("户", "戸", "戶") or cl.startswith(("唐開元", "開元", "皇朝", "風俗", "姓氏", "人物", "土産", "土產")):
            break
        s_part = cl
        if re.search(r"[戸戶户]$", s_part):
            s_part = s_part[:-1]
            edges.extend(extract_distances(s_part, pref_name, vol_id, dao_name))
            break
        edges.extend(extract_distances(s_part, pref_name, vol_id, dao_name))
    return edges


def main():
    prefs = json.loads((DATA_DIR / "taiping_huanyuji_prefectures.json").read_text(encoding="utf-8"))
    dists = json.loads((DATA_DIR / "taiping_huanyuji_distances.json").read_text(encoding="utf-8"))
    counties = json.loads((DATA_DIR / "taiping_huanyuji_counties.json").read_text(encoding="utf-8"))
    landmarks = json.loads((DATA_DIR / "taiping_huanyuji_landmarks.json").read_text(encoding="utf-8"))
    siyi = json.loads((DATA_DIR / "taiping_huanyuji_siyi.json").read_text(encoding="utf-8"))

    pref_by_id = {p["id"]: p for p in prefs}
    added_or_replaced_ids: set[str] = set()

    # =========================================================================
    # 1. Remove wrongly merged cross-volume / subsequent-prefecture data
    # =========================================================================
    # 乾州 (卷031) <- separate 隴州 (卷032)
    if "卷031_乾州" in pref_by_id:
        p = pref_by_id["卷031_乾州"]
        p["county_names"] = [c for c in p["county_names"] if c in ("奉天", "好畤", "永壽", "奉天縣", "好畤縣", "永壽縣")]
        p["curr_counties_count"] = 3
        p["distances"] = [d for d in p["distances"] if d.get("vol") == "卷031"]
    dists = [d for d in dists if not (d["source"] == "乾州" and d["vol"] == "卷032")]
    counties = [c for c in counties if not (c["prefecture"] == "乾州" and c["vol"] == "卷032")]
    landmarks = [l for l in landmarks if not (l["prefecture"] == "乾州" and l["vol"] == "卷032")]

    # 慶州 (卷033) <- separate 邠州 (卷034)
    if "卷033_慶州" in pref_by_id:
        p = pref_by_id["卷033_慶州"]
        p["county_names"] = [c for c in p["county_names"] if c in ("安化", "華池", "樂蟠", "安化縣", "華池縣", "樂蟠縣")]
        p["curr_counties_count"] = 3
        p["distances"] = [d for d in p["distances"] if d.get("vol") == "卷033"]
    dists = [d for d in dists if not (d["source"] == "慶州" and d["vol"] == "卷034")]
    counties = [c for c in counties if not (c["prefecture"] == "慶州" and c["vol"] == "卷034")]
    landmarks = [l for l in landmarks if not (l["prefecture"] == "慶州" and l["vol"] == "卷034")]

    # 夏州 (卷037) <- separate 通遠軍 (卷037)
    if "卷037_夏州" in pref_by_id:
        p = pref_by_id["卷037_夏州"]
        p["county_names"] = [c for c in p["county_names"] if c not in ("通遠", "通遠縣")]
        p["curr_counties_count"] = 3
        # Keep only the first 11 distances (before 通遠軍's 東南至東京約三千里)
        new_ds = []
        for d in p["distances"]:
            if d.get("target") == "東京" and d.get("distance_li") == 3000:
                break
            if d.get("target_detail", "").startswith("東原稜蕃部"):
                break
            new_ds.append(d)
        p["distances"] = new_ds
    # Remove 夏州's 通遠軍 distances from global dists
    new_dists = []
    skip_xiazhou_rest = False
    for d in dists:
        if d["source"] == "夏州" and d["vol"] == "卷037":
            if (d["target"] == "東京" and d["distance_li"] == 3000) or d.get("target_detail", "").startswith("東原稜蕃部"):
                skip_xiazhou_rest = True
            if skip_xiazhou_rest:
                if d["target"] == "長安" and d["distance_li"] == 600:
                    skip_xiazhou_rest = False
                continue
        else:
            skip_xiazhou_rest = False
        new_dists.append(d)
    dists = new_dists
    counties = [c for c in counties if not (c["prefecture"] == "夏州" and c["name"] == "通遠縣")]
    landmarks = [l for l in landmarks if not (l["prefecture"] == "夏州" and l["county"] == "通遠縣")]

    # 懷安軍 (卷076) <- separate 雅州 (卷077)
    if "卷076_懷安軍" in pref_by_id:
        p = pref_by_id["卷076_懷安軍"]
        p["county_names"] = ["金水", "金堂"]
        p["orig_counties_count"] = 2
        p["curr_counties_count"] = 2
        p["distances"] = [d for d in p["distances"] if d.get("vol") == "卷076"]
    dists = [d for d in dists if not (d["source"] == "懷安軍" and d["vol"] == "卷077")]
    counties = [c for c in counties if not (c["prefecture"] == "懷安軍" and c["vol"] == "卷077")]
    landmarks = [l for l in landmarks if not (l["prefecture"] == "懷安軍" and l["vol"] == "卷077")]

    # 劍州 (卷084) <- separate 龍州 (卷084)
    if "卷084_劍州" in pref_by_id:
        p = pref_by_id["卷084_劍州"]
        p["county_names"] = [c for c in p["county_names"] if c not in ("江油", "清川", "江油縣", "清川縣")]
        p["curr_counties_count"] = len(p["county_names"])
        # Keep only the first 11 distances (before 龍州's 東北至東京二千九百三十里)
        new_ds = []
        for d in p["distances"]:
            if d.get("target") == "東京" and d.get("distance_li") == 2930:
                break
            new_ds.append(d)
        p["distances"] = new_ds
    new_dists = []
    seen_jianzhou_long = False
    for d in dists:
        if d["source"] == "劍州" and d["vol"] == "卷084":
            if d["target"] == "東京" and d["distance_li"] == 2930:
                seen_jianzhou_long = True
            if seen_jianzhou_long:
                continue
        new_dists.append(d)
    dists = new_dists
    counties = [c for c in counties if not (c["prefecture"] == "劍州" and c["name"] in ("江油縣", "清川縣"))]
    landmarks = [l for l in landmarks if not (l["prefecture"] == "劍州" and l["county"] in ("江油縣", "清川縣"))]

    # =========================================================================
    # 2. Extract and insert all 14 missing prefectures (idempotent)
    # =========================================================================
    specs = [
        dict(
            vol_num=28, pref_name="同州", jun_name="馮翊郡", seat="馮翊",
            start_marker="同州馮翊郡", end_marker="沙苑監在同州",
            forced_county_names=["馮翊", "郃陽", "澄城", "白水", "韓城", "朝邑", "夏陽", "蒲城"],
            county_line_markers=["馮翊縣", "郃陽縣", "澄城縣", "白水縣", "韓城縣", "朝邑縣", "蒲城縣"],
        ),
        dict(
            vol_num=32, pref_name="隴州", jun_name="汧陽郡", seat="汧源",
            start_marker="隴州渭陽郡", end_marker="涇州安定郡",
            forced_county_names=["汧源", "汧陽", "吳山", "隴安"],
            county_line_markers=["汧源縣", "汧陽縣", "吳山縣", "隴安縣"],
        ),
        dict(
            vol_num=34, pref_name="邠州", jun_name="新平郡", seat="新平",
            start_marker="邠州新平", end_marker="寧州彭原",
            forced_county_names=["新平", "三水", "宜祿", "定平"],
            county_line_markers=["新平縣", "三水縣", "定平縣", "宜祿縣"],
        ),
        dict(
            vol_num=37, pref_name="通遠軍", jun_name="", seat="通遠",
            start_marker="通遠軍本西蕃界", end_marker="保安軍",
            forced_county_names=["通遠"],
            county_line_markers=["通遠縣"],
        ),
        dict(
            vol_num=50, pref_name="寧化軍", jun_name="", seat="寧化軍",
            start_marker="寧化軍本嵐州", end_marker=None,
            forced_county_names=[],
            county_line_markers=[],
        ),
        dict(
            vol_num=77, pref_name="雅州", jun_name="盧山郡", seat="嚴道",
            start_marker="雅州盧山", end_marker="黎州漢源",
            forced_county_names=["嚴道", "盧山", "名山", "百丈", "榮經"],
            county_line_markers=["嚴道縣", "盧山縣", "名山縣", "百丈縣", "榮經縣"],
        ),
        dict(
            vol_num=84, pref_name="龍州", jun_name="江油郡", seat="江油",
            start_marker="龍州江西郡", end_marker=None,
            forced_county_names=["江油", "清川"],
            county_line_markers=["江油縣", "清川縣"],
        ),
        dict(
            vol_num=103, pref_name="宣州", jun_name="宣城郡", seat="宣城",
            start_marker="宣州宣城郡", end_marker="廣德軍今理",
            forced_county_names=["宣城", "涇縣", "南陵", "寧國", "旌德", "太平"],
            county_line_markers=["宣城縣", "涇縣", "南陵縣", "寧國縣", "旌德縣", "太平縣"],
        ),
        dict(
            vol_num=103, pref_name="廣德軍", jun_name="", seat="廣德",
            start_marker="廣德軍今理", end_marker=None,
            forced_county_names=["廣德"],
            county_line_markers=["廣德縣"],
        ),
        dict(
            vol_num=146, pref_name="荊州", jun_name="江陵郡", seat="江陵",
            start_marker="荊州江陵郡", end_marker="荊門軍本漢舊縣",
            forced_county_names=["江陵", "枝江", "公安", "石首", "松滋", "建寧", "潛江", "玉沙", "監利"],
            county_line_markers=["江陵縣", "枝江縣", "公安縣", "石首縣", "松滋縣", "建寧縣", "潛江縣", "玉沙縣", "監利縣"],
        ),
        dict(
            vol_num=146, pref_name="荊門軍", jun_name="", seat="長林",
            start_marker="荊門軍本漢舊縣", end_marker=None,
            forced_county_names=["長林", "當陽"],
            county_line_markers=["長林縣", "當陽縣"],
        ),
        dict(
            vol_num=157, pref_name="廣州", jun_name="南海郡", seat="南海",
            start_marker="廣州南海郡", end_marker=None,
            forced_county_names=["南海", "增城", "懷集", "清遠", "東莞", "四會", "新會", "信安"],
            county_line_markers=["南海縣", "增城縣", "懷集縣", "清遠縣", "東莞縣", "四會縣", "新會縣", "信安縣"],
        ),
        dict(
            vol_num=170, pref_name="交州", jun_name="交趾郡", seat="宋平",
            start_marker="交州今理宋平縣", end_marker="峯州承化郡",
            forced_county_names=["宋平", "朱鳶", "龍編", "交趾", "武平", "平道", "南定"],
            county_line_markers=["宋平縣", "朱鳶縣", "龍編縣", "交趾縣", "武平縣", "平道縣", "南定縣"],
        ),
        dict(
            vol_num=170, pref_name="峯州", jun_name="承化郡", seat="嘉寧",
            start_marker="峯州承化郡", end_marker=None,
            forced_county_names=["嘉寧", "新昌", "承化", "嵩山", "珠綠"],
            county_line_markers=["嘉寧縣", "新昌縣", "承化縣", "嵩山縣", "珠綠縣"],
        ),
    ]

    # Wait: normalize start/end markers in check using norm_name!
    # Also fix 荆州 -> 荊州 variant in VARIANT_NORM check
    def _vnorm(s: str) -> str:
        return norm_name(s).replace("荆", "荊").replace("増", "增").replace("逺", "遠").replace("峰", "峯").replace("緑", "綠").replace("徳", "德")

    # Patch clean_for_match temporarily for 荆->荊 etc.
    global clean_for_match
    _orig_cfm = clean_for_match
    clean_for_match = lambda l: _vnorm(_orig_cfm(l))

    for sp in specs:
        pid = f"卷{sp['vol_num']:03d}_{sp['pref_name']}"
        # Remove previous copy if re-running script
        prefs = [p for p in prefs if p["id"] != pid]
        dists = [d for d in dists if not (d["vol"] == f"卷{sp['vol_num']:03d}" and d["source"] == sp["pref_name"])]
        counties = [c for c in counties if not (c["vol"] == f"卷{sp['vol_num']:03d}" and c["prefecture"] == sp["pref_name"])]
        landmarks = [l for l in landmarks if not (l["vol"] == f"卷{sp['vol_num']:03d}" and l["prefecture"] == sp["pref_name"])]

        sp_norm = dict(sp)
        sp_norm["start_marker"] = _vnorm(sp["start_marker"])
        if sp["end_marker"]:
            sp_norm["end_marker"] = _vnorm(sp["end_marker"])
        p_obj, p_d, p_c, p_l = parse_pref_block(**sp_norm)
        prefs.append(p_obj)
        dists.extend(p_d)
        counties.extend(p_c)
        landmarks.extend(p_l)
        added_or_replaced_ids.add(pid)
        print(f"Extracted {pid}: jun={p_obj['jun_name']!r}, cnty={len(p_obj['county_names'])} (items={len(p_c)}), dist={len(p_d)}, lms={len(p_l)}, tang={p_obj['tang_households']}, song={p_obj['song_total_households']}")

    # Rebuild map
    pref_by_id = {p["id"]: p for p in prefs}

    # Ensure 懷安軍 orig/curr/county_names are accurate
    if "卷076_懷安軍" in pref_by_id:
        p = pref_by_id["卷076_懷安軍"]
        p["orig_counties_count"] = 2
        p["curr_counties_count"] = 2
        p["county_names"] = ["金水", "金堂"]

    # Ensure 劍州 has proper county_names and distances (already trimmed)
    if "卷084_劍州" in pref_by_id:
        p = pref_by_id["卷084_劍州"]
        p["orig_counties_count"] = 5
        p["curr_counties_count"] = 5
        p["county_names"] = ["普安", "武連", "陰平", "劍門", "臨清"]

    # Ensure 乾州 has accurate counts
    if "卷031_乾州" in pref_by_id:
        p = pref_by_id["卷031_乾州"]
        p["county_names"] = ["奉天", "好畤", "永壽"]
        p["curr_counties_count"] = 3

    # =========================================================================
    # 3. Fix 果州 (卷086) missing counties & landmarks
    # =========================================================================
    if "卷086_果州" in pref_by_id:
        gp = pref_by_id["卷086_果州"]
        gp["county_names"] = ["南充", "西充", "相如", "流溪"]
        gp["orig_counties_count"] = 5
        gp["curr_counties_count"] = 4
        # Remove old果州 counties/landmarks if re-running
        counties = [c for c in counties if not (c["vol"] == "卷086" and c["prefecture"] == "果州")]
        landmarks = [l for l in landmarks if not (l["vol"] == "卷086" and l["prefecture"] == "果州")]
        _, _, g_c, g_l = parse_pref_block(
            vol_num=86, pref_name="果州", jun_name="南充郡", seat="南充",
            start_marker="果州南充郡", end_marker="閬州閬中郡",
            forced_county_names=["南充", "西充", "相如", "流溪"],
            county_line_markers=["南充縣", "西充縣", "相如縣", "流溪縣"],
        )
        counties.extend(g_c)
        landmarks.extend(g_l)
        print(f"Fixed 卷086_果州: added {len(g_c)} counties, {len(g_l)} landmarks")

    # =========================================================================
    # 4. Fix 0-distance prefectures where source actually has 四至八到
    # =========================================================================
    sizhi_fixes = [
        ("卷085_榮州", 85, "榮州", "榮州和", None),
        ("卷090_昇州", 90, "昇州", "昇州今理", None),
        ("卷098_明州", 98, "明州", "明州餘姚", "台州臨海"),
        ("卷152_甘州", 152, "甘州", "甘州張掖", "肅州酒泉"),
        ("卷152_肅州", 152, "肅州", "肅州酒泉", None),
        ("卷153_伊州", 153, "伊州", "伊州伊吾", None),
        ("卷155_岷州", 155, "岷州", "岷州温樂", "廓州海索"),
        ("卷155_廓州", 155, "廓州", "廓州海索", "疊州合川"),
        ("卷159_韶州", 159, "韶州", "韶州始興", "端州"),
        ("卷160_梅州", 160, "梅州", "梅州理程鄉", "英州"),
    ]
    for pid, vnum, pname, smk, emk in sizhi_fixes:
        p = pref_by_id.get(pid)
        if not p:
            continue
        if len(p.get("distances", [])) == 0:
            new_es = extract_sizhi_only_from_vol(vnum, pname, _vnorm(smk), _vnorm(emk) if emk else None)
            if new_es:
                p["distances"] = new_es
                dists = [d for d in dists if not (d["vol"] == f"卷{vnum:03d}" and d["source"] == pname)]
                dists.extend(new_es)
                print(f"Fixed 0-distance {pid}: extracted {len(new_es)} edges")
            else:
                print(f"  WARN: could not extract sizhi for {pid}")

    # 麟州 (卷038) 原書四至八到見出し欠落注記
    if "卷038_麟州" in pref_by_id:
        pref_by_id["卷038_麟州"]["sizhi_note"] = "原書巻38に四至八到見出し欠落（戸数・領県は収録）"

    # 壽州 (卷129) 興州錯簡注記
    if "卷129_壽州" in pref_by_id:
        p = pref_by_id["卷129_壽州"]
        p["sizhi_note"] = "四庫全書本巻129の四至八到は山南西道・興州の記述が錯簡混入しているため距離網から除外"

    # 監・軍・廃州の0県/0四至注記
    for p in prefs:
        if len(p.get("county_names", [])) == 0 and p["name"].endswith(("監", "軍", "府", "長州")):
            p["county_note"] = "原書に所属県記載なし（軍・監・都護府等は県を置かない場合がある）"
        if len(p.get("distances", [])) == 0 and not p.get("sizhi_note"):
            if p["id"] in ("卷122_沅州", "卷122_獎州", "卷122_業州"):
                p["sizhi_note"] = "原書巻122該当箇所に四至八到の個別記載なし"
            elif p["id"] == "卷085_陵井監":
                p["sizhi_note"] = "監設置地（塩井管轄）のため四至八到記載なし"
            elif p["vol_num"] == 119:
                p["sizhi_note"] = "原闕巻119残巻補完のため四至八到未収録"
            else:
                p["sizhi_note"] = "原書に四至八到の記載なし"

    # =========================================================================
    # 5. Comprehensive jun_name audit & correction (指摘#6)
    # =========================================================================
    JUN_FIXES = {
        # 指摘の明らかな誤字・崩れ
        "卷009_滑州": "靈昌郡",
        "卷038_麟州": "新秦郡",
        "卷053_懷州": "河內郡",
        "卷076_資州": "資陽郡",
        "卷081_松州": "交川郡",
        "卷097_衢州": "信安郡",
        "卷125_舒州": "同安郡",
        "卷131_黄州": "齊安郡",
        "卷131_黃州": "齊安郡",
        "卷135_利州": "益昌郡",
        "卷147_峽州": "夷陵郡",
        "卷122_南州": "南川郡",
        "卷122_牂州": "牂柯郡",
        "卷155_岷州": "和政郡",
        "卷155_廓州": "寧塞郡",
        "卷161_高州": "高涼郡",
        # 「州○○郡」「○○州郡」「隋為〜」型の崩れ
        "卷071_媯州": "媯川郡",
        "卷071_思順州": "順義郡",
        "卷138_洋州": "洋川郡",
        "卷158_龔州": "臨江郡",
        "卷163_南儀州": "連城郡",
        "卷165_鬱林州": "鬱林郡",
        "卷171_福禄州": "福禄郡",
        "卷171_武峩州": "武峩郡",
        "卷171_林州": "林邑郡",
        "卷085_榮州": "和義郡",
        # 欠落郡名の補完
        "卷006_陝州": "陝郡",
        "卷034_寧州": "彭原郡",
        "卷038_綏州": "上郡",
        "卷038_銀州": "銀川郡",
        "卷041_嵐州": "樓煩郡",
        "卷043_晉州": "平陽郡",
        "卷046_解州": "解郡",
        "卷047_絳州": "絳郡",
        "卷054_魏州": "魏郡",
        "卷054_博州": "博平郡",
        "卷055_相州": "鄴郡",
        "卷056_衛州": "汲郡",
        "卷060_趙州": "趙郡",
        "卷070_涿州": "涿郡",
        "卷071_檀州": "密雲郡",
        "卷077_黎州": "漢源郡",
        "卷078_維州": "維川郡",
        "卷090_昇州": "江寧郡",
        "卷091_蘇州": "吳郡",
        "卷098_明州": "奉化郡",
        "卷099_溫州": "永嘉郡",
        "卷099_處州": "縉雲郡",
        "卷107_饒州": "鄱陽郡",
        "卷109_袁州": "宜春郡",
        "卷127_蘄州": "蘄春郡",
        "卷129_壽州": "壽春郡",
        "卷132_安州": "安陸郡",
        "卷144_隨州": "漢東郡",
        "卷164_梧州": "蒼梧郡",
        "卷165_象州": "象郡",
        # 追加・関連州念のため
        "卷032_隴州": "汧陽郡",
        "卷084_龍州": "江油郡",
    }
    jun_fixed_cnt = 0
    for pid, correct_jun in JUN_FIXES.items():
        if pid in pref_by_id:
            if pref_by_id[pid].get("jun_name") != correct_jun:
                pref_by_id[pid]["jun_name"] = correct_jun
                jun_fixed_cnt += 1
        else:
            # Fuzzy fallback by vol+name
            v_str, n_str = pid.split("_", 1)
            for p in prefs:
                if p["vol"].startswith(v_str) and p["name"] == n_str:
                    if p.get("jun_name") != correct_jun:
                        p["jun_name"] = correct_jun
                        jun_fixed_cnt += 1
    print(f"Updated jun_name for {jun_fixed_cnt} prefectures.")

    # =========================================================================
    # 6. 環州重複区別注記 (指摘#5)
    # =========================================================================
    if "卷168_環州" in pref_by_id:
        pref_by_id["卷168_環州"]["disambig_note"] = "宜州管下羈縻州（治思恩縣・現広西環江付近）"
    if "卷171_環州" in pref_by_id:
        pref_by_id["卷171_環州"]["disambig_note"] = "正平郡（安南都護府管下旧制・巻168環州と別地重出）"

    # =========================================================================
    # 7. 原闕巻113〜119の補完フラグ統一 (指摘#12) & 北宋非実効支配地フラグ (指摘#9)
    # =========================================================================
    for p in prefs:
        vn = p["vol_num"]
        if 113 <= vn <= 118:
            p["restoration_source"] = "古逸叢書宋刊本補"
            p["is_supplemented"] = True
        elif vn == 119:
            p["restoration_source"] = "宋刊本残巻・隣州四至補"
            p["is_supplemented"] = True

        # Non-Song-control annotations (太平興国年間時点)
        if p["dao_id"] == "hebei" and vn in (69, 70, 71):
            p["non_song_control"] = "唐旧制収録（北宋太平興国期は遼領・燕雲十六州または東北羈縻州）"
        elif p["dao_id"] == "hedong" and p["name"] in ("雲州", "蔚州", "朔州"):
            p["non_song_control"] = "唐旧制収録（北宋太平興国期は遼領・燕雲十六州）"
        elif p["dao_id"] == "lingnan" and vn in (170, 171):
            p["non_song_control"] = "唐旧制収録（北宋太平興国期は大瞿越・安南旧州／羈縻州）"
        elif p["dao_id"] == "longyou" and p["name"] in (
            "涼州", "甘州", "肅州", "瓜州", "沙州", "伊州", "西州", "庭州",
            "瀚海軍", "天山軍", "伊吾軍", "安西大都護府", "河州", "鄯州", "廓州", "疊州", "宕州", "岷州",
        ):
            p["non_song_control"] = "唐旧制収録（北宋太平興国期は吐蕃・回鶻・帰義軍等の域外）"

    # =========================================================================
    # 8. Sort prefectures cleanly by (vol_num, original order within vol)
    #    This places 卷119_辰州 right between 卷118_朗州 and 卷120_黔州!
    # =========================================================================
    for idx, p in enumerate(prefs):
        p["_orig_order"] = idx
    prefs.sort(key=lambda p: (p["vol_num"], p["_orig_order"]))
    for p in prefs:
        p.pop("_orig_order", None)

    # =========================================================================
    # 9. Fix Si-Yi anomalies (指摘#7)
    # =========================================================================
    new_siyi = []
    merged_fengsu = 0
    for s in siyi:
        if s["name"] == "風俗物産" and s["vol"] == "卷175":
            if new_siyi:
                prev = new_siyi[-1]
                prev["customs"] = (prev.get("customs", "") + " " + s.get("history", "")).strip()
                prev["customs_ja"] = (prev.get("customs_ja", "") + " " + s.get("history_ja", "")).strip()
                merged_fengsu += 1
            continue
        if s["name"] in ("榆□國", "俞折國（原文「榆□國」）"):
            s["name"] = "俞折國（原文「榆□國」）"
            note = "【校注】四庫全書本は二字目が欠字（「榆□國」）。『通典』等では「俞折國」に作る。"
            if "校注" not in s.get("history_ja", ""):
                s["history_ja"] = note + "\n" + s.get("history_ja", "")
        if s["name"] in ("突厥失國", "突厥失國（高車後裔）"):
            s["name"] = "突厥失國（高車後裔）"
            note = "【校注】四庫全書本巻200原文の見出し表記のまま収録。内容は後魏の高車国（赤狄の餘種）の沿革を述べる。"
            if "校注" not in s.get("history_ja", ""):
                s["history_ja"] = note + "\n" + s.get("history_ja", "")
        new_siyi.append(s)
    siyi = new_siyi
    print(f"Si-Yi fixed: merged {merged_fengsu} '風俗物産' headings; remaining={len(siyi)}")

    # =========================================================================
    # 10. Persist all updated JSONs & CSVs
    # =========================================================================
    (DATA_DIR / "taiping_huanyuji_prefectures.json").write_text(
        json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "taiping_huanyuji_distances.json").write_text(
        json.dumps(dists, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "taiping_huanyuji_counties.json").write_text(
        json.dumps(counties, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "taiping_huanyuji_landmarks.json").write_text(
        json.dumps(landmarks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "taiping_huanyuji_siyi.json").write_text(
        json.dumps(siyi, ensure_ascii=False, indent=2), encoding="utf-8"
    )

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
        w.writerow(["source", "target", "target_detail", "direction", "azimuth", "distance_li", "vol", "dao", "distance_raw"])
        for d in dists:
            w.writerow([
                d["source"], d["target"], d.get("target_detail", ""), d["direction"], d["azimuth"],
                d["distance_li"], d["vol"], d["dao"], d.get("distance_raw", ""),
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

    print("\n=== SUMMARY AFTER PATCH ===")
    print(f"  prefectures : {len(prefs)}")
    print(f"  counties    : {len(counties)} (sum county_names={sum(len(p.get('county_names', [])) for p in prefs)})")
    print(f"  landmarks   : {len(landmarks)}")
    print(f"  distances   : {len(dists)}")
    print(f"  siyi        : {len(siyi)}")


if __name__ == "__main__":
    main()
