# backtest/uzun_donem_dogrulama.py
"""
UZUN DÖNEM DOĞRULAMA - "bu kenar gerçek mi, yoksa 2 yılın şansı mı?"

2 yıllık 1h veriyle günlük stratejide ~70 işlem çıkıyor ve bunların çoğu aynı günlerde
10 paritede birden açılan AYNI bahis (hepsi BTC ile birlikte hareket ediyor). Gerçek bağımsız
örnek sayısı bir avuç. Bu script Binance'in GÜNLÜK mumlarını mümkün olan en eskiye kadar
(2019-2020'den itibaren; boğa 2021, ayı 2022, yatay 2023, ...) indirir ve ölçer.

Raporlar:
  1) Tüm dönem net R (işlem bazlı) + AYLIK t-istatistiği (korelasyonu hesaba katan dürüst ölçü)
  2) Yıl bazlı, yön bazlı, parite bazlı kırılım
  3) Parametre komşuluğu: ayarlar biraz oynayınca sonuç çöküyor mu
  4) Karar özeti

KULLANIM:  python backtest/uzun_donem_dogrulama.py      (ilk sefer ~1 dk indirme, sonra önbellekten)
"""
import asyncio
import os
import sys

import numpy as np
import pandas as pd

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

GUN_SAYISI = 2600      # ~7 yıl; paritenin borsadaki ilk gününden öncesi zaten gelmez
KAYNAK = "1d"          # "1d" = uzun geçmiş (önerilen) | "1h" = eldeki 2 yıllık önbellek
VERI_INDIR = True      # internet yoksa False
PROFIL = "UZUN_1D"

import config.settings as cs  # noqa: E402
from backtest.arastirma import CACHE_DIR, PARITELER, ozet, trend_stratejisini_kos, veri_hazirla  # noqa: E402


def satir(t):
    if t.empty:
        return "işlem yok"
    kaz, kay = t.loc[t.R > 0, "R"].sum(), -t.loc[t.R < 0, "R"].sum()
    return (f"n={len(t):4d}  netR={t.R.mean():+.3f}  win%={100 * (t.R > 0).mean():4.1f}  "
            f"PF={kaz / kay if kay else float('inf'):.2f}  toplamR={t.R.sum():+.1f}")


def aylik_t(t):
    """Her ayın TOPLAM R'ı tek bir gözlem: aynı gün açılan 10 korele işlem 10 kanıt sayılmaz."""
    ay = t.groupby(t.cikis_zamani.dt.to_period("M")).R.sum()
    tum_aylar = pd.period_range(t.cikis_zamani.min(), t.cikis_zamani.max(), freq="M")
    ay = ay.reindex(tum_aylar, fill_value=0.0)
    if len(ay) < 6 or ay.std(ddof=1) == 0:
        return np.nan, len(ay)
    return ay.mean() / ay.std(ddof=1) * np.sqrt(len(ay)), len(ay)


def main():
    if VERI_INDIR:
        from backtest import veri_indirici
        print(f"[1/2] {GUN_SAYISI} günlük {KAYNAK} veri hazırlanıyor...")
        asyncio.run(veri_indirici.tum_pariteler_icin_hazirla(PARITELER, GUN_SAYISI, CACHE_DIR, 4, interval=KAYNAK))
    veriler = veri_hazirla(PROFIL, KAYNAK)
    print("\n[2/2] Ölçülüyor...\n")
    t = trend_stratejisini_kos(veriler, PROFIL)
    if t.empty:
        print("İşlem yok - veri inmemiş olabilir.")
        return
    tstat, ay_sayisi = aylik_t(t)
    print("=" * 76)
    print(f"{PROFIL} | {t.zaman.min():%Y-%m-%d} -> {t.cikis_zamani.max():%Y-%m-%d} | kaynak {KAYNAK}")
    print(f"  {satir(t)}")
    print(f"  aylık t-istatistiği: {tstat:.2f}  ({ay_sayisi} ay; |t| >= 2 olmadan 'kenar var' denemez)")

    print("\nYIL BAZLI:")
    pozitif_yil = 0
    yillar = t.groupby(t.cikis_zamani.dt.year)
    for yil, g in yillar:
        pozitif_yil += int(g.R.sum() > 0)
        print(f"  {yil}: {satir(g)}")
    print("\nYÖN BAZLI:")
    for yon, ad in ((1, "LONG "), (-1, "SHORT")):
        print(f"  {ad}: {satir(t[t.yon == yon])}")
    print("\nPARİTE BAZLI:")
    for p, g in t.groupby("parite"):
        print(f"  {p:9s}: {satir(g)}")

    pa = cs.STRATEJI_PROFILLERI[PROFIL]
    print("\nPARAMETRE KOMŞULUĞU (sağlam kenar küçük değişikliklerde çökmez):")
    komsu = []
    for don in sorted({max(5, pa["donchian"] // 2), pa["donchian"], pa["donchian"] * 2}):
        for tr in (pa["trailing_atr"] - 1.0, pa["trailing_atr"], pa["trailing_atr"] + 2.0):
            k = trend_stratejisini_kos(veriler, PROFIL, donchian=don, trailing_atr=tr)
            komsu.append(k.R.mean() if not k.empty else np.nan)
            print(f"  donchian={don:3d} trailing={tr:.1f}ATR : {satir(k)}")
    for ad, deg in (("ADX filtresi kapalı", dict(adx_esigi=0.0)), ("BTC filtresi kapalı", dict(btc_filtresi=False))):
        print(f"  {ad:30s}: {satir(trend_stratejisini_kos(veriler, PROFIL, **deg))}")

    komsu_pozitif = float(np.nanmean(np.array(komsu) > 0))
    print("\n" + "=" * 76)
    print("KARAR ÖZETİ")
    print(f"  aylık t >= 2          : {'EVET' if tstat >= 2 else 'HAYIR'} ({tstat:.2f})")
    print(f"  pozitif yıl           : {pozitif_yil}/{len(yillar)}")
    print(f"  pozitif komşu oranı   : %{komsu_pozitif * 100:.0f}")
    if len(yillar) < 4:
        print("  -> 4 yıldan kısa veri: karar için YETERSİZ. KAYNAK='1d', GUN_SAYISI=2600 ile tekrar koş.")
    elif tstat >= 2 and komsu_pozitif >= 0.75 and pozitif_yil >= len(yillar) * 0.6:
        print("  -> Kenar uzun dönemde ve komşu ayarlarda tutarlı. Sıradaki: aylarca paper.")
    else:
        print("  -> Kenar kanıtlanamadı. Paper'a devam edilebilir ama gerçek para için ERKEN.")
    print("=" * 76)
    print(ozet(t, PROFIL))


if __name__ == "__main__":
    main()
