# backtest/optimize_et.py
"""
WALK-FORWARD OPTİMİZASYON - parametreyi dürüstçe seçmek için.

Tuzak: aynı veride 18 kombinasyon denersen biri şans eseri parlar. Bu yüzden:
  1) WALK-FORWARD: her adımda ayar SADECE geçmiş EGITIM_GUN'de seçilir, hiç görülmemiş sonraki
     TEST_GUN'de ölçülür. Görülmemiş dönemlerin toplamı = "ayar seçme yönteminin" gerçek beklentisi.
  2) PLATO: önerilen ayarın KOMŞULARI da iyi olmalı (tek başına parlayan nokta şanstır).
  3) Öneri ancak walk-forward sonucu mevcut ayarı anlamlı geçerse yapılır. Ayarları ASLA kendisi
     değiştirmez: sonuç ekrana ve sonuclar/onerilen_ayarlar.json'a yazılır, kararı sen verirsin.

Önce uzun_donem_dogrulama.py'yi çalıştır (1d veriyi indirir). KULLANIM: python backtest/optimize_et.py
"""
import asyncio
import itertools
import json
import os
import sys

import numpy as np
import pandas as pd

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

GUN_SAYISI = 2600
KAYNAK = "1d"            # "1h" = eldeki 2 yıl (walk-forward için çok kısa, sadece deneme)
VERI_INDIR = True
PROFIL = "UZUN_1D"
EGITIM_GUN = 540         # ~1.5 yıl geçmişe bakıp seç
TEST_GUN = 180           # sonraki 6 ayda ölç
MIN_EGITIM_ISLEM = 20
IZGARA = dict(donchian=[10, 20, 40], adx_esigi=[0.0, 20.0], trailing_atr=[3.0, 4.0, 6.0])

import config.settings as cs  # noqa: E402
from backtest.arastirma import CACHE_DIR, PARITELER, trend_stratejisini_kos, veri_hazirla  # noqa: E402

EKSENLER = list(IZGARA)


def _skor(t):
    """Eğitim skoru ~ t-istatistiği (az işlemli şans eserlerini cezalandırır)."""
    if len(t) < MIN_EGITIM_ISLEM or t.R.std(ddof=1) == 0:
        return -np.inf
    return t.R.mean() / t.R.std(ddof=1) * np.sqrt(len(t))


def _komsular(k):
    idx = [IZGARA[e].index(v) for e, v in zip(EKSENLER, k)]
    for b in range(len(EKSENLER)):
        for d in (-1, 1):
            j = list(idx)
            j[b] += d
            if 0 <= j[b] < len(IZGARA[EKSENLER[b]]):
                yield tuple(IZGARA[e][i] for e, i in zip(EKSENLER, j))


def main():
    if VERI_INDIR:
        from backtest import veri_indirici
        asyncio.run(veri_indirici.tum_pariteler_icin_hazirla(PARITELER, GUN_SAYISI, CACHE_DIR, 4, interval=KAYNAK))
    veriler = veri_hazirla(PROFIL, KAYNAK)
    pa = cs.STRATEJI_PROFILLERI[PROFIL]
    mevcut = (pa["donchian"], pa["adx"], pa["trailing_atr"])

    print("Kombinasyonlar hesaplanıyor...")
    islemler = {}
    izgara_seti = set(itertools.product(*IZGARA.values()))
    for k in izgara_seti | {mevcut}:
        islemler[k] = trend_stratejisini_kos(veriler, PROFIL, **dict(zip(EKSENLER, k)))

    tum = pd.concat([t for t in islemler.values() if not t.empty])
    bas, son = tum.zaman.min(), tum.cikis_zamani.max()
    pencereler, t0 = [], bas + pd.Timedelta(days=EGITIM_GUN)
    while t0 + pd.Timedelta(days=TEST_GUN) <= son + pd.Timedelta(days=1):
        pencereler.append((t0 - pd.Timedelta(days=EGITIM_GUN), t0, t0 + pd.Timedelta(days=TEST_GUN)))
        t0 += pd.Timedelta(days=TEST_GUN)
    if not pencereler:
        print(f"Veri walk-forward için çok kısa (en az ~{EGITIM_GUN + TEST_GUN} gün işlem verisi gerekir). "
              f"KAYNAK='1d' ile uzun geçmiş kullan.")
        return

    def kes(t, a, b):  # girişi [a, b) aralığında olan işlemler
        return t[(t.zaman >= a) & (t.zaman < b)] if not t.empty else t

    print(f"\nWALK-FORWARD ({len(pencereler)} pencere: {EGITIM_GUN}g seç -> {TEST_GUN}g görülmemiş test)")
    wf, mv = [], []
    for e0, e1, t1 in pencereler:
        skorlar = {k: _skor(kes(islemler[k], e0, e1)) for k in izgara_seti}
        secilen = max(skorlar, key=skorlar.get)
        a, b = kes(islemler[secilen], e1, t1), kes(islemler[mevcut], e1, t1)
        wf.append(a.R)
        mv.append(b.R)
        print(f"  {e1:%Y-%m-%d}->{t1:%Y-%m-%d} seçilen {secilen}: n={len(a):3d} R={a.R.mean() if len(a) else 0:+.3f}"
              f"  | mevcut: n={len(b):3d} R={b.R.mean() if len(b) else 0:+.3f}")
    wf, mv = pd.concat(wf), pd.concat(mv)
    print(f"\n  Görülmemiş dönem toplamı -> walk-forward: n={len(wf)} R={wf.mean():+.3f} | "
          f"mevcut ayar: n={len(mv)} R={mv.mean():+.3f}")

    tablo = []
    for k in itertools.product(*IZGARA.values()):
        kom = [islemler[n].R.mean() for n in _komsular(k) if not islemler[n].empty]
        t = islemler[k]
        tablo.append(dict(ayar=k, n=len(t), R=t.R.mean() if len(t) else np.nan,
                          komsu_R=np.mean(kom) if kom else np.nan, komsu_min=np.min(kom) if kom else np.nan))
    tablo = pd.DataFrame(tablo)
    tablo["plato"] = tablo[["R", "komsu_R"]].mean(axis=1)
    tablo = tablo.sort_values("plato", ascending=False)
    print(f"\n  EN SAĞLAM 8 BÖLGE (tüm dönem; ayar = {tuple(EKSENLER)}):")
    print("  " + tablo.head(8).round(3).to_string(index=False).replace("\n", "\n  "))

    en_iyi = tablo.iloc[0]
    oneri = None
    if wf.mean() > mv.mean() + 0.05 and en_iyi.komsu_min > 0 and en_iyi.ayar != mevcut:
        oneri = dict(zip(EKSENLER, en_iyi.ayar))
        print(f"\n  ÖNERİ: {oneri}  (settings.py > STRATEJI_PROFILLERI'nde ELLE değiştir, sonra calistir.py)")
    else:
        print("\n  ÖNERİ: mevcut ayarları KORU (fark anlamlı değil ya da en iyi bölge sağlam değil).")

    yol = os.path.join(PROJE_KOKU, "backtest", "sonuclar", "onerilen_ayarlar.json")
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(dict(profil=PROFIL, kaynak=KAYNAK, wf_R=float(wf.mean()), wf_n=int(len(wf)),
                       mevcut_R=float(mv.mean()), oneri=oneri), f, indent=2, ensure_ascii=False, default=str)
    print(f"\nÖzet: {yol}")


if __name__ == "__main__":
    main()
