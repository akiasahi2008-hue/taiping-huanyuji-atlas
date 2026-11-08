#!/usr/bin/env python3
"""
scripts/merge_siyi_chapters.py

四夷伝における「匈奴（上・中・下）」「突厥（上・中・下）」を、
同一民族・国家の分冊記述として「匈奴」「突厥」に正式統合し、
誤抽出ゴミデータ（撰者名・風俗参照見出し等）を除去・クリーンアップするスクリプト。
"""

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

def merge_siyi():
    siyi_path = DATA_DIR / "taiping_huanyuji_siyi.json"
    siyi = json.loads(siyi_path.read_text(encoding="utf-8"))
    print(f"Original Si-Yi count: {len(siyi)}")

    by_name = {s["name"]: s for s in siyi}

    # 1. 匈奴の統合 (卷189〜191)
    xiongnu_shang = by_name.get("匈奴上", {})
    xiongnu_zhong = by_name.get("匈奴中", {})
    xiongnu_xia = by_name.get("匈奴下", {})

    hist_zh_xiongnu = (
        "【上巻（卷189：夏后氏の裔・冒頓単于と漢初の攻防）】\n" + xiongnu_shang.get("history", "").strip() +
        "\n\n【中巻（卷190：漢武帝〜宣帝期・辺境備塞と晁錯の議）】\n" + xiongnu_zhong.get("history", "").strip() +
        "\n\n【下巻（卷191：呼韓邪単于・南北分裂と五胡前趙・夏国）】\n" + xiongnu_xia.get("history", "").strip()
    )

    hist_ja_xiongnu = (
        "【上巻・卷189（起源・冒頓単于と前漢の攻防）】\n" + xiongnu_shang.get("history_ja", "").strip() +
        "\n\n【中巻・卷190（武帝〜宣帝期・匈奴備塞と晁錯の議）】\n" + xiongnu_zhong.get("history_ja", "").strip() +
        "\n\n【下巻・卷191（呼韓邪単于・南北分裂と五胡前趙・夏国）】\n" + xiongnu_xia.get("history_ja", "").strip()
    )

    xiongnu_unified = {
        "name": "匈奴",
        "vol": "卷189〜191",
        "dao_id": "siyi_beidi",
        "dao": "四夷・北狄",
        "distance_chang_an_li": xiongnu_xia.get("distance_chang_an_li"),
        "sizhi": xiongnu_xia.get("sizhi", ""),
        "sizhi_ja": xiongnu_xia.get("sizhi_ja", ""),
        "customs": xiongnu_xia.get("customs", ""),
        "customs_ja": xiongnu_xia.get("customs_ja", ""),
        "history": hist_zh_xiongnu,
        "history_ja": hist_ja_xiongnu,
    }

    # 2. 突厥の統合 (卷194〜196)
    tujue_shang = by_name.get("突厥上", {})
    tujue_zhong = by_name.get("突厥中", {})
    tujue_xia = by_name.get("突厥下", {})

    hist_zh_tujue = (
        "【上巻（卷194：阿史那氏の興起・金山と木杆・沙鉢略可汗）】\n" + tujue_shang.get("history", "").strip() +
        "\n\n【中巻（卷195：隋唐期の東突厥・頡利可汗と唐軍の征服）】\n" + tujue_zhong.get("history", "").strip() +
        "\n\n【下巻（卷196：車鼻可汗・第二突厥可汗国の興亡と滅亡）】\n" + tujue_xia.get("history", "").strip()
    )

    hist_ja_tujue = (
        "【上巻・卷194（阿史那氏の興起・金山と木杆・沙鉢略可汗）】\n" + tujue_shang.get("history_ja", "").strip() +
        "\n\n【中巻・卷195（隋唐期の東突厥・頡利可汗と唐軍の討伐）】\n" + tujue_zhong.get("history_ja", "").strip() +
        "\n\n【下巻・卷196（車鼻可汗・第二突厥可汗国の興亡と滅亡）】\n" + tujue_xia.get("history_ja", "").strip()
    )

    tujue_unified = {
        "name": "突厥",
        "vol": "卷194〜196",
        "dao_id": "siyi_beidi",
        "dao": "四夷・北狄",
        "distance_chang_an_li": tujue_xia.get("distance_chang_an_li"),
        "sizhi": tujue_xia.get("sizhi", ""),
        "sizhi_ja": tujue_xia.get("sizhi_ja", ""),
        "customs": tujue_xia.get("customs", ""),
        "customs_ja": tujue_xia.get("customs_ja", ""),
        "history": hist_zh_tujue,
        "history_ja": hist_ja_tujue,
    }

    # 除外する対象
    EXCLUDE_NAMES = {
        "匈奴上", "匈奴中", "匈奴下",
        "突厥上", "突厥中", "突厥下",
        "宋　樂史　𢰅", "宋 樂史 𢰅", "宋　樂史　撰",
        "與鮮卑同", "物産土俗", "與東謝同",
        "折腰濮其俗子皆折其腰"
    }

    cleaned_siyi = []
    xiongnu_inserted = False
    tujue_inserted = False

    for s in siyi:
        name = s["name"]
        if name in EXCLUDE_NAMES or "樂史" in name:
            if name.startswith("匈奴") and not xiongnu_inserted:
                cleaned_siyi.append(xiongnu_unified)
                xiongnu_inserted = True
            elif name.startswith("突厥") and not tujue_inserted:
                cleaned_siyi.append(tujue_unified)
                tujue_inserted = True
            continue

        cleaned_siyi.append(s)

    if not xiongnu_inserted:
        cleaned_siyi.append(xiongnu_unified)
    if not tujue_inserted:
        cleaned_siyi.append(tujue_unified)

    siyi_path.write_text(json.dumps(cleaned_siyi, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Cleaned and Unified Si-Yi count: {len(cleaned_siyi)}")

if __name__ == "__main__":
    merge_siyi()
