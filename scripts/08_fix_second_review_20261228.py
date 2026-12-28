#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Step 8 (2026-12-28 第2回レビュー対応):
既存の和訳・西暦注記・前回パッチ(07)を保持しつつ、実データ監査で確認された全指摘を一括修正する冪等スクリプト。

  1. 卷088_富順監の独立抽出追加 (403 -> 404) & 瀘州に混入していた富順監の四至8件・ノイズ県名・重複県名の完全除去
  2. county_names の全件クリーニング (連結2県名の分割・末尾注記除去・非県文字列削除・州内重複除去)
     + 開封府16県・婺州7県 + counties.json の 河内縣 重複統合
  3. 四至八到の `（闕）` 汚染19州の再抽出修復・自己ループ除去・edge_type ('capital' / 'pref_center' / 'border_or_county') 付与
  4. 四夷: 百濟(卷172下)・羅刹國(卷177)・且末國(卷181) 追加、折腰濮(卷179) 本文和訳補完、
     女國(卷175/卷186) 原文再確認・区別注記、倭國(卷174) 校注確認
  5. 戸数注記（桂陽監 山河戸262・主戸のみ10州）・治所(seat)空46州の補完・開封府 seat/history_ja/figures_ja 修正
  6. NER断片古跡名修正（開封府「寒泉」・ノイズ除去、瀘州「廢綿水縣」「廢洷南縣」等）
  7. 未訳補完（卷166_邕州 history_ja、landmarks 11件 desc_ja、customs_ja / surnames_ja / figures_ja）
  8. JSON & CSV 再出力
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


p_mod = _load_mod("parse_mod2", BASE_DIR / "scripts" / "02_parse_and_ner.py")
t_mod = _load_mod("trans_mod2", BASE_DIR / "scripts" / "04_translate_to_japanese.py")
e_mod = _load_mod("era_mod2", BASE_DIR / "scripts" / "05_annotate_era_years.py")
h_mod = _load_mod("hh_mod2", BASE_DIR / "scripts" / "06_fix_households_and_prefectures.py")

norm_name = p_mod.norm_name
clean_wiki_text = p_mod.clean_wiki_text
parse_cn_num = p_mod.parse_cn_num
get_dao_by_vol = p_mod.get_dao_by_vol
DIR_AZIMUTH = p_mod.DIR_AZIMUTH


def to_ja(text: str, is_landmark: bool = False) -> str:
    if not text:
        return ""
    try:
        ja = t_mod.rule_translate_landmark(text) if is_landmark else t_mod.translate_classical_clauses(text)
        if not ja:
            ja = text
        res = e_mod.annotate_text(ja)
        if isinstance(res, tuple):
            res = res[0]
        return str(res)
    except Exception:
        res = e_mod.annotate_text(text)
        return str(res[0] if isinstance(res, tuple) else res)


def ann(text: str) -> str:
    res = e_mod.annotate_text(text)
    return str(res[0] if isinstance(res, tuple) else res)


def extract_distances_safe(text: str, source_pref: str, vol_id: str, dao_name: str) -> list[dict]:
    """（闕）を含む節を跨いで誤って次の目的地の里数を奪わない安全な四至八到抽出器"""
    edges = []
    clean = clean_wiki_text(text)
    clean = re.sub(r"\{\{[^}]+\}\}", "", clean)
    # Split clauses at （闕）, 闕, and full-width spaces where a new direction starts
    chunks = re.split(r"（闕）|（缺）|闕|\s*　+\s*", clean)
    pat = re.compile(
        r"(正?[東西南北]{1,2}(?:微[東西南北])?)"
        r"(?:[至到]|取[^至到\s　]{1,10}[至到])"
        r"([^\s　一二三四五六七八九十百千萬兩0-9]{1,14}?)"
        r"(?:水路|陸路|沂沿相兼|沿沂相兼|水陸相兼)*"
        r"([一二三四五六七八九十百千萬兩]+)\s*里"
    )
    for chunk in chunks:
        c = chunk.strip()
        if not c or "里" not in c:
            continue
        for m in pat.finditer(c):
            direction = m.group(1)
            raw_target = m.group(2).strip()
            li_val = parse_cn_num(m.group(3))
            if not li_val or li_val <= 0 or li_val > 30000:
                continue
            target_clean = re.sub(r"(?:界|水路.*|陸路.*|自.*|取.*)$", "", raw_target)
            m_pref = re.match(
                r"^(東京|西京|長安|上都|東都|河南府|開封府|大名府|京兆府|鳳翔府|江陵府|成都府|興元府|太原府|河中府|應天府|[^\s縣界]{1,4}(?:州|府|軍|監|國|郡|鎮|城|海))",
                target_clean,
            )
            target_pref = norm_name(m_pref.group(1)) if m_pref else norm_name(target_clean[:6])
            if not target_pref or "闕" in target_pref or "闕" in raw_target:
                continue
            edges.append({
                "source": norm_name(source_pref),
                "target": target_pref,
                "target_detail": norm_name(raw_target),
                "direction": direction,
                "azimuth": DIR_AZIMUTH.get(direction, 0.0),
                "distance_li": li_val,
                "distance_raw": m.group(0),
                "vol": vol_id,
                "dao": dao_name,
            })
    return edges


BORDER_KEYWORDS = (
    "界", "縣", "鎮", "寨", "關", "口", "山", "河", "海",
    "蕃部", "族", "鋪", "舖", "堡", "城", "渡", "津", "嶺", "水", "江",
    "守捉", "烽", "磧", "谷", "原", "灣", "洲", "島", "灘", "陂",
)
CAPITAL_NAMES = {"東京", "西京", "長安", "開封府", "河南府", "雍州", "洛京", "上都", "東都"}


def classify_edge_type(e: dict) -> str:
    target = e.get("target", "")
    detail = e.get("target_detail", "")
    if any(k in detail for k in BORDER_KEYWORDS):
        return "border_or_county"
    if target in CAPITAL_NAMES:
        return "capital"
    if target.endswith(("州", "府", "軍", "監")):
        return "pref_center"
    return "border_or_county"


def load_vol_lines(vol_num_or_id) -> list[str]:
    vid = f"卷{vol_num_or_id:03d}" if isinstance(vol_num_or_id, int) else vol_num_or_id
    fpath = RAW_DIR / f"{vid}.txt"
    raw = fpath.read_text(encoding="utf-8")
    m = re.search(r"<poem>(.*?)</poem>", raw, flags=re.DOTALL)
    body = clean_wiki_text(m.group(1) if m else raw)
    return [l.strip() for l in body.splitlines() if l.strip()]


def reextract_pref_sizhi_safe(vol_id: str, pref_name: str) -> list[dict]:
    """指定巻・州の四至八到を（闕）安全に再抽出する"""
    m = re.match(r"卷(\d+)", vol_id)
    if not m:
        return []
    vol_num = int(m.group(1))
    dao_id, dao_name = get_dao_by_vol(vol_num)
    lines = load_vol_lines(vol_id)

    def _n(s: str) -> str:
        return norm_name(re.sub(r"\{\{[^}]+\}\}", "", s))

    # Locate pref header (prefer exact heading or pref_name + 郡/今理/今治/理)
    s_idx = None
    for i, l in enumerate(lines):
        cl = _n(l)
        if cl == pref_name or re.match(rf"^{re.escape(pref_name)}(?:[^\s]{{1,4}}郡|今理|今治|理|治|本|古|隋)", cl):
            if i + 1 < len(lines) and (len(cl) <= 10 or len(cl) > 25):
                s_idx = i
                break
    if s_idx is None:
        return []

    in_sizhi = False
    edges = []
    for i in range(s_idx + 1, len(lines)):
        cl = re.sub(r"\{\{SK anchor\|([^}]+)\}\}", r"\1", lines[i]).strip()
        cl_plain = re.sub(r"\{\{[^}]+\}\}", "", cl).strip()
        # Stop if next prefecture heading starts before/after sizhi
        if in_sizhi and (
            cl_plain in ("户", "戸", "戶")
            or cl_plain.startswith(("唐開元", "開元", "皇朝", "風俗", "姓氏", "人物", "土産", "土產"))
        ):
            break
        if not in_sizhi:
            if "四至八到" in cl_plain or "四至入到" in cl_plain or "圖經無八到" in cl_plain:
                in_sizhi = True
                m_after = re.split(r"(?:四至[八入]到|圖經無八到)", cl, maxsplit=1)
                if len(m_after) > 1 and "至" in m_after[1]:
                    edges.extend(extract_distances_safe(m_after[1], pref_name, vol_id, dao_name))
            continue
        if re.search(r"[戸戶户]$", cl_plain) and "至" in cl_plain:
            edges.extend(extract_distances_safe(cl[:-1], pref_name, vol_id, dao_name))
            break
        edges.extend(extract_distances_safe(cl, pref_name, vol_id, dao_name))
    return edges


def main():
    prefs = json.loads((DATA_DIR / "taiping_huanyuji_prefectures.json").read_text(encoding="utf-8"))
    dists = json.loads((DATA_DIR / "taiping_huanyuji_distances.json").read_text(encoding="utf-8"))
    counties = json.loads((DATA_DIR / "taiping_huanyuji_counties.json").read_text(encoding="utf-8"))
    landmarks = json.loads((DATA_DIR / "taiping_huanyuji_landmarks.json").read_text(encoding="utf-8"))
    siyi = json.loads((DATA_DIR / "taiping_huanyuji_siyi.json").read_text(encoding="utf-8"))

    # =========================================================================
    # 1. Add 卷088_富順監 & clean 卷088_瀘州
    # =========================================================================
    fushun_dists = extract_distances_safe(
        "東至東京四千七十里　東至西京三千六百七十里　東至長安二千八百七十里　"
        "東至昌州昌元縣二百四十里　西至榮州公井縣一百三十里　"
        "南至瀘州瀘川縣二百八十八里　西南至戎州南溪縣二百四十里　"
        "東北至榮州和義縣一百二十里　西北至榮州公井縣一百里",
        "富順監", "卷088", "劍南東道",
    )
    fushun_hist = (
        "富順監晉富世縣以縣下有監井人獲厚利故曰富世貞觀二十三年改為富義縣"
        "按井深二十五尺鑿石以達鹽泉口俗謂之玉女泉華陽國志云江陽有富義鹽井"
        "以其出鹽最多商旅輻輳言百姓得其富饒故名也皇朝乾德四年割為富順監其縣廢"
    )
    fushun_obj = {
        "id": "卷088_富順監",
        "name": "富順監",
        "jun_name": "",
        "seat": "富順監",
        "vol": "卷088",
        "vol_num": 88,
        "dao_id": "jiannan_e",
        "dao": "劍南東道",
        "history": fushun_hist,
        "history_ja": ann(
            "富順監は晋の富世県であり、県下に塩井があり人々が厚い利益を得たので富世と称した。"
            "貞観二十三年（649年）に富義県と改め、塩井は深さ二百五十尺（原文二十五尺）で石を鑿って塩泉口に達し、"
            "俗に玉女泉という。『華陽国志』によれば塩の産出が最も多く商旅が集まり、百姓が富饒を得たためこの名がある。"
            "皇朝の乾徳四年（966年）に分割して富順監とし、県は廃された。"
        ),
        "orig_counties_count": 0,
        "curr_counties_count": 0,
        "county_names": [],
        "county_note": "監設置地（塩井管轄）のため所属県なし（乾徳四年に富義県を廃して建置）",
        "east_west_li": 190,
        "north_south_li": 210,
        "tang_households": None,
        "song_zhu_households": 2298,
        "song_ke_households": 3102,
        "song_total_households": 5400,
        "household_note": None,
        "customs": "同瀘州",
        "customs_ja": "瀘州と同じである。",
        "surnames": "",
        "surnames_ja": "",
        "figures": [],
        "figures_ja": [],
        "products": ["鹽"],
        "distances": fushun_dists,
    }
    prefs = [p for p in prefs if p["id"] != "卷088_富順監"]
    dists = [d for d in dists if not (d["vol"] == "卷088" and d["source"] == "富順監")]
    idx_lz = next(i for i, p in enumerate(prefs) if p["id"] == "卷088_瀘州")
    prefs.insert(idx_lz + 1, fushun_obj)
    dists.extend(fushun_dists)

    # Clean 卷088_瀘州 distances (keep only real 瀘州 ones before 富順監)
    lz = prefs[idx_lz]
    lz_clean_dists = [
        d for d in lz.get("distances", [])
        if not (
            (d["target"] == "東京" and d["distance_li"] == 4070)
            or (d["target"] == "西京" and d["distance_li"] == 3670)
            or (d["target"] == "長安" and d["distance_li"] == 2870)
            or d.get("target_detail") in ("昌州昌元縣", "榮州公井縣", "瀘州瀘川縣", "戎州南溪縣", "榮州和義縣")
        )
    ]
    lz["distances"] = lz_clean_dists
    dists = [d for d in dists if not (d["vol"] == "卷088" and d["source"] == "瀘州")]
    dists.extend(lz_clean_dists)

    # =========================================================================
    # 2. Clean county_names across ALL prefectures & dedup counties.json
    # =========================================================================
    # Deduplicate 河内縣 (卷053, 懷州)
    seen_c = set()
    new_counties = []
    removed_dup_c = 0
    for c in counties:
        ckey = (c["vol"], c["prefecture"], c["name"])
        if ckey in seen_c:
            removed_dup_c += 1
            continue
        seen_c.add(ckey)
        new_counties.append(c)
    counties = new_counties
    print(f"Removed {removed_dup_c} duplicate counties.json records.")

    SPLIT_MAP = {
        "長水新安": ["長水", "新安"],
        "緱氏潁陽": ["緱氏", "潁陽"],
        "真陽新息": ["真陽", "新息"],
        "涇陽櫟陽": ["涇陽", "櫟陽"],
        "夏陽蒲城": ["夏陽", "蒲城"],
        "虢縣麟遊": ["虢縣", "麟遊"],
        "汾西冀氏": ["汾西", "冀氏"],
        "永樂龍門": ["永樂", "龍門"],
        "莘縣朝城": ["莘縣", "朝城"],
        "堯山内丘": ["堯山", "內丘"],
        "靈壽行唐": ["靈壽", "行唐"],
        "新樂曲陽": ["新樂", "曲陽"],
        "同樂升麻": ["同樂", "升麻"],
        "涪城射洪": ["涪城", "射洪"],
        "飛鳥鹽亭": ["飛鳥", "鹽亭"],
        "西昌鹽亭": ["西昌", "鹽亭"],
        "秦國南部": ["奉國", "南部"],
        "富陽昌化": ["富陽", "昌化"],
        "蕭山新昌": ["蕭山", "新昌"],
        "長樂古田": ["長樂", "古田"],
        "同安永春": ["同安", "永春"],
        "清溪德化": ["清溪", "德化"],
        "奉新武寧": ["奉新", "武寧"],
        "信豐瑞金": ["信豐", "瑞金"],
        "廣陵六合": ["廣陵", "六合"],
        "合川常芳": ["合川", "常芳"],
    }
    DROP_TOKENS = {
        "與府同置", "已", "風俗", "與魏州同", "即舊興古郡", "東陵無戶口",
        "一縣割出", "富順為監", "二縣廢", "綿水經南", "思晏長寧州",
        "一縣廢", "東鄉二縣廢", "管戶主一", "元領縣四",
    }
    STRIP_SUFFIX_RE = re.compile(
        r"(?:新置|偽蜀置|新割到|管?[一二三四五六七八九十]+鄉|管[一二三四五六七八九十]+里|[東西南北][一二三四五六七八九十]+里)$"
    )

    pref_by_id = {p["id"]: p for p in prefs}
    if "卷001_開封府" in pref_by_id:
        kf = pref_by_id["卷001_開封府"]
        kf["county_names"] = [
            "開封", "浚儀", "封丘", "陳留", "尉氏", "雍丘", "襄邑", "考城",
            "陽武", "中牟", "太康", "長垣", "酸棗", "扶溝", "鄢陵", "東明",
        ]
        kf["orig_counties_count"] = 6
        kf["curr_counties_count"] = 16
        kf["seat"] = "開封・浚儀"
        if "二県を管轄する" in kf.get("history_ja", ""):
            kf["history_ja"] = kf["history_ja"].replace(
                "開封・浚儀の二県を管轄する",
                "開封・浚儀の二県に治所を置く（倚郭二県）",
            )
        # Fix 開封府 figures_ja
        kf["figures_ja"] = [
            "陳平（陽武・戸牖郷の人。前漢の丞相）",
            "酈食其（原文「酈其食」。高陽の人）",
            "申屠蟠（陳留・外黄の人）",
            "蔡邕（陳留・圉県の人）",
            "邊韶（陳留・浚儀の人）",
        ] + (kf.get("figures_ja", [])[5:] if len(kf.get("figures_ja", [])) > 5 else [])

    if "卷097_婺州" in pref_by_id:
        wz = pref_by_id["卷097_婺州"]
        wz["county_names"] = ["金華", "東陽", "義烏", "蘭溪", "永康", "武義", "浦江"]
        wz["curr_counties_count"] = 7

    cleaned_cn_cnt = 0
    for p in prefs:
        if p["id"] in ("卷001_開封府", "卷097_婺州"):
            continue
        raw_cns = p.get("county_names", [])
        out_cns = []
        seen_cn = set()
        for cn in raw_cns:
            if cn in DROP_TOKENS:
                cleaned_cn_cnt += 1
                continue
            if cn in SPLIT_MAP:
                for sp_item in SPLIT_MAP[cn]:
                    if sp_item not in seen_cn:
                        seen_cn.add(sp_item)
                        out_cns.append(sp_item)
                cleaned_cn_cnt += 1
                continue
            cleaned = STRIP_SUFFIX_RE.sub("", cn).strip()
            if cleaned != cn:
                cleaned_cn_cnt += 1
            if not cleaned or cleaned in DROP_TOKENS:
                continue
            if cleaned not in seen_cn:
                seen_cn.add(cleaned)
                out_cns.append(cleaned)
        p["county_names"] = out_cns
    print(f"Cleaned {cleaned_cn_cnt} malformed/duplicate county_names entries.")

    # Annotate 開封縣 河五十里
    for c in counties:
        if c["name"] == "開封縣" and "今の県の河五十里" in c.get("intro_ja", ""):
            c["intro_ja"] = c["intro_ja"].replace(
                "今の県の河五十里にある",
                "今の県の河（原文のまま。南の誤字か）五十里にある",
            )

    # =========================================================================
    # 3. Fix （闕） distance contamination, remove self-loops, add edge_type
    # =========================================================================
    que_targets = sorted(set(
        (d["vol"], d["source"])
        for d in dists
        if "闕" in d.get("distance_raw", "") or "闕" in d.get("target", "") or "闕" in d.get("target_detail", "")
    ))
    print(f"Re-extracting sizhi safely for {len(que_targets)} prefectures with （闕） contamination...")
    for vol_id, pname in que_targets:
        new_es = reextract_pref_sizhi_safe(vol_id, pname)
        if not new_es:
            # Fallback: simply strip （闕） records from existing
            new_es = [
                d for d in dists
                if d["vol"] == vol_id and d["source"] == pname
                and "闕" not in d.get("distance_raw", "") and "闕" not in d.get("target", "")
            ]
        # Replace in global dists and pref
        dists = [d for d in dists if not (d["vol"] == vol_id and d["source"] == pname)]
        dists.extend(new_es)
        for p in prefs:
            if p["vol"] == vol_id and p["name"] == pname:
                p["distances"] = new_es

    # Remove self-loops and assign edge_type globally
    clean_dists = []
    removed_self = 0
    for d in dists:
        if d["source"] == d["target"]:
            removed_self += 1
            continue
        if "闕" in d.get("target", "") or "闕" in d.get("target_detail", ""):
            continue
        d["edge_type"] = classify_edge_type(d)
        clean_dists.append(d)
    dists = clean_dists

    for p in prefs:
        p_ds = []
        for d in p.get("distances", []):
            if d["source"] == d["target"]:
                continue
            if "闕" in d.get("target", "") or "闕" in d.get("target_detail", ""):
                continue
            d["edge_type"] = classify_edge_type(d)
            p_ds.append(d)
        p["distances"] = p_ds
    print(f"Removed {removed_self} self-loop distances. Final dists={len(dists)}")

    # =========================================================================
    # 4. Fix Si-Yi: add 百濟, 羅刹國, 且末國; fill 折腰濮; disambiguate 女國
    # =========================================================================
    def _upsert_siyi(entry: dict):
        nonlocal siyi
        siyi = [s for s in siyi if not (s["vol"] == entry["vol"] and s["name"] == entry["name"])]
        siyi.append(entry)

    # 百濟 (卷172下)
    bj_lines = load_vol_lines("卷172下")
    bj_hist = next((re.sub(r"\{\{[^}]+\}\}", "", l) for l in bj_lines if l.startswith("百濟即後漢末")), "")
    _upsert_siyi({
        "name": "百濟",
        "vol": "卷172下",
        "dao_id": "siyi_dongyi",
        "dao": "四夷・東夷",
        "history": norm_name(bj_hist[:700]),
        "history_ja": to_ja(bj_hist[:700]),
        "sizhi": "",
        "sizhi_ja": "",
        "customs": "",
        "customs_ja": "",
        "distance_chang_an_li": None,
    })

    # 羅刹國 (卷177)
    lc_lines = load_vol_lines("卷177")
    lc_hist = next((re.sub(r"\{\{[^}]+\}\}", "", l) for l in lc_lines if l.startswith("羅刹國")), "")
    _upsert_siyi({
        "name": "羅刹國",
        "vol": "卷177",
        "dao_id": "siyi_nanman",
        "dao": "四夷・南蠻",
        "history": norm_name(lc_hist),
        "history_ja": to_ja(lc_hist),
        "sizhi": "",
        "sizhi_ja": "",
        "customs": "",
        "customs_ja": "",
        "distance_chang_an_li": None,
    })

    # 且末國 (卷181)
    qm_lines = load_vol_lines("卷181")
    qm_hist = next((re.sub(r"\{\{[^}]+\}\}", "", l) for l in qm_lines if l.startswith("且末國")), "")
    _upsert_siyi({
        "name": "且末國",
        "vol": "卷181",
        "dao_id": "siyi_xirong",
        "dao": "四夷・西戎",
        "history": norm_name(qm_hist),
        "history_ja": to_ja(qm_hist),
        "sizhi": "",
        "sizhi_ja": "",
        "customs": "",
        "customs_ja": "",
        "distance_chang_an_li": None,
    })

    # Fix 折腰濮 (卷179), 女國 (卷175 / 卷186), 倭國 (卷174)
    for s in siyi:
        if s["name"] == "折腰濮":
            s["history"] = "折腰濮其俗子皆折其腰"
            s["history_ja"] = "折腰濮。その風俗では子が生まれるとみなその腰を折るという。"
        elif s["name"] == "女國" and s["vol"] == "卷175":
            if "同名別地" not in s.get("history_ja", ""):
                s["history_ja"] = "【注記】東夷の女国（扶桑の東とされる伝説上の国）。西戎の東女国・女国とは別項。\n" + s.get("history_ja", "")
        elif s["name"] == "女國" and s["vol"] == "卷186":
            # Check raw text of 卷186 to replace accidental 慧深 dup if present
            raw186 = load_vol_lines("卷186")
            m_line = next((re.sub(r"\{\{[^}]+\}\}", "", l) for l in raw186 if l.startswith("女國") and "扶桑" not in l), "")
            if m_line:
                s["history"] = norm_name(m_line[:600])
                s["history_ja"] = "【注記】西戎の女国（西海・チベット方面の系統）。東夷（巻175）の女国とは別項。\n" + to_ja(m_line[:600])
            elif "同名別地" not in s.get("history_ja", ""):
                s["history_ja"] = "【注記】巻186所載（四庫全書本本文が巻175東夷「女國」と重出する箇所）。\n" + s.get("history_ja", "")
        elif s["name"] == "倭國" and s["vol"] == "卷174":
            hj = s.get("history_ja", "")
            hj = hj.replace("邪為台国", "邪馬台国（原文「邪為臺」）").replace("邪摩維", "邪馬台（原文「邪摩維」）")
            s["history_ja"] = hj

    # Sort siyi cleanly by volume number
    def _siyi_sort(s):
        m = re.match(r"卷(\d+)(上|下)?", s["vol"])
        vn = int(m.group(1)) if m else 999
        sub = 1 if (m and m.group(2) == "上") else (2 if (m and m.group(2) == "下") else 0)
        return (vn, sub)
    siyi.sort(key=_siyi_sort)
    print(f"Si-Yi total after adding 百濟/羅刹國/且末國: {len(siyi)}")

    # =========================================================================
    # 5. Household notes, empty seats, missing translations
    # =========================================================================
    SEAT_FIXES = {
        "卷017_宿州": "符離", "卷018_濰州": "北海", "卷024_密州": "諸城",
        "卷054_魏州": "大名・元城", "卷062_定州": "安喜", "卷066_莫州": "鄚",
        "卷067_霸州": "永清", "卷068_乾寧軍": "馮橋鎮", "卷073_永康軍": "灌口鎮",
        "卷098_明州": "鄮", "卷127_蘄州": "蘄春", "卷132_安州": "安陸",
        "卷136_渝州": "巴", "卷137_開州": "開江", "卷158_春州": "陽春",
        "卷162_桂州": "臨桂", "卷164_梧州": "蒼梧", "卷169_太平軍": "海門",
        "卷057_德清軍": "陸家店", "卷042_憲州": "樓煩", "卷080_霸州": "安信",
    }
    for p in prefs:
        if p["id"] == "卷117_桂陽監":
            p["household_note"] = "主戸1,005・客戸2,780のほか山河戸262を含む（計4,047戸）"
        elif p.get("song_zhu_households") is not None and p.get("song_ke_households") is None:
            if not p.get("household_note"):
                p["household_note"] = "客戸記載なし（主戸のみ記載）"
        if not p.get("seat"):
            if p["id"] in SEAT_FIXES:
                p["seat"] = SEAT_FIXES[p["id"]]
            else:
                m_s = re.search(r"(?:今)?[理治]([^\s　禹貢春秋星分]{1,5}?)(?:縣|郡|鎮|城)", p.get("history", ""))
                if m_s:
                    p["seat"] = norm_name(m_s.group(1))
        # Missing history_ja (卷166_邕州)
        if not p.get("history_ja") and p.get("history"):
            p["history_ja"] = to_ja(p["history"])
        # Missing customs_ja / surnames_ja / figures_ja
        if p.get("customs") and not p.get("customs_ja"):
            p["customs_ja"] = to_ja(p["customs"])
        if p.get("surnames") and not p.get("surnames_ja"):
            try:
                p["surnames_ja"] = t_mod.translate_surnames_str(p["surnames"])
            except Exception:
                p["surnames_ja"] = p["surnames"]
        if p.get("figures") and not p.get("figures_ja"):
            try:
                p["figures_ja"] = [ann(t_mod.translate_figure_str(fg)) for fg in p["figures"]]
            except Exception:
                p["figures_ja"] = list(p["figures"])

    # =========================================================================
    # 6. Fix NER fragment landmark names & 11 missing desc_ja
    # =========================================================================
    clean_lms = []
    fixed_lm_cnt = 0
    dropped_lm_cnt = 0
    for l in landmarks:
        name = l["name"]
        if name == "䑕恠搜神記中山":
            dropped_lm_cnt += 1
            continue
        if name == "水冬夏常冷因曰寒泉":
            l["name"] = "寒泉"
            fixed_lm_cnt += 1
        elif name == "廢綿水":
            l["name"] = "廢綿水縣"
            l["category"] = "故城"
            fixed_lm_cnt += 1
        elif name == "廢洷南縣唐貞觀":
            l["name"] = "廢洷南縣"
            l["category"] = "故城"
            fixed_lm_cnt += 1
        elif name in ("納州儀鳳二年開山", "鞏州儀鳳二年開山", "唐監牧貞觀", "右自唐貞觀"):
            dropped_lm_cnt += 1
            continue
        elif "故城漢為" in name or "故城後魏" in name or "故城漢襄陵" in name:
            l["name"] = name.split("故城")[0] + "故城"
            fixed_lm_cnt += 1
        if not l.get("desc_ja"):
            l["desc_ja"] = to_ja(l.get("desc", "") or l["name"], is_landmark=True)
        clean_lms.append(l)
    landmarks = clean_lms
    print(f"Landmarks fixed={fixed_lm_cnt}, dropped_noise={dropped_lm_cnt}, total={len(landmarks)}")

    # =========================================================================
    # 7. Save JSONs and CSVs
    # =========================================================================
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

    print("\n=== SECOND REVIEW PATCH SUMMARY ===")
    print(f"  prefectures : {len(prefs)}")
    print(f"  counties    : {len(counties)} (sum county_names={sum(len(p.get('county_names', [])) for p in prefs)})")
    print(f"  landmarks   : {len(landmarks)}")
    print(f"  distances   : {len(dists)} (pref_center={sum(1 for d in dists if d['edge_type']=='pref_center')}, capital={sum(1 for d in dists if d['edge_type']=='capital')}, border={sum(1 for d in dists if d['edge_type']=='border_or_county')})")
    print(f"  siyi        : {len(siyi)}")


if __name__ == "__main__":
    main()
