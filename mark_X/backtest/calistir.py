# backtest/calistir.py
"""
PORTFÖY BACKTEST'İ - canlı botun OrderManager'ı geçmiş mumlarla beslenir.
Aynı kod: sinyal, risk limitleri, korelasyon sınırı, rejim filtresi, bakiye, komisyon.

Neden 1m değil 1h (varsayılan)? Strateji GÜNLÜK mumla karar veriyor ve stop ~%15 uzakta.
1h mumla stop kontrolü yeterince hassas, 720 gün ~10 saniye sürer (1m ile saatler).
Uzun geçmiş (2019+) için VERI_ARALIGI = "1d" yap: her gün tek mum, stop o mumun
uçlarıyla kontrol edilir (kötü senaryo önce).

KULLANIM:  python backtest/calistir.py
"""
import asyncio
import os
import sys
import time

import pandas as pd

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

# =====================================================================
# AYARLAR
# =====================================================================
GUN_SAYISI = 730
VERI_ARALIGI = "1h"      # "1h" (varsayılan) | "1d" (uzun geçmiş için, GUN_SAYISI=2200 gibi) | "1m" (yavaş)
BOLUM = "TUM"            # "OGRENME" (ilk %70) | "SINAV" (son %30, bir kez bak) | "TUM"
OGRENME_ORANI = 0.70
VERI_INDIR = True        # False: sadece önbellekteki veriyle çalış (internet yoksa)
# =====================================================================

import config.settings as cs  # noqa: E402

SONUC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sonuclar")
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "veri_cache")
os.makedirs(SONUC_DIR, exist_ok=True)
# Backtest canlı botun dosyalarına ASLA yazmaz:
cs.HAFIZA_LOG_DOSYASI = os.path.join(SONUC_DIR, "islem_gecmisi_backtest.csv")
cs.BOT_DURUM_DOSYASI = os.path.join(SONUC_DIR, "durum_backtest.json")
cs.SINYAL_GUNLUGU_DOSYASI = os.path.join(SONUC_DIR, "sinyal_gunlugu_backtest.csv")

from execution import risk_manager as risk  # noqa: E402
from execution.order_manager import OrderManager  # noqa: E402
from core.interface_manager import InterfaceManager  # noqa: E402
from characters.trend_stratejisi import (TrendKirilimStratejisi, ZamanDilimiBirlestirici,  # noqa: E402
                                         aktif_profiller)

TABAN_DAKIKA = {"1m": 1, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}


def _oku_veya_indir(pariteler):
    if VERI_INDIR:
        from backtest import veri_indirici
        return asyncio.run(veri_indirici.tum_pariteler_icin_hazirla(
            pariteler, GUN_SAYISI, CACHE_DIR, 4, interval=VERI_ARALIGI))
    veri = {}
    sinir = (time.time() - GUN_SAYISI * 86400) * 1000
    for p in pariteler:
        yol = os.path.join(CACHE_DIR, f"{p}_{VERI_ARALIGI}.csv")
        veri[p] = pd.read_csv(yol).query("zaman >= @sinir") if os.path.exists(yol) else pd.DataFrame()
    return veri


def calistir():
    pariteler = list(cs.POPULER_PARITELER)
    profiller = aktif_profiller()
    print("=" * 70)
    print(f"BACKTEST | {GUN_SAYISI} gün, {VERI_ARALIGI} veri, bölüm: {BOLUM} | profiller: {', '.join(profiller)}")
    print("=" * 70)
    for yol in (cs.HAFIZA_LOG_DOSYASI, cs.BOT_DURUM_DOSYASI, cs.SINYAL_GUNLUGU_DOSYASI):
        if os.path.exists(yol):
            os.remove(yol)

    veri = _oku_veya_indir(pariteler)
    pariteler = [p for p in pariteler if p in veri and not veri[p].empty]
    if not pariteler:
        print("HATA: veri yok.")
        return
    mumlar = {p: {int(r.zaman): [int(r.zaman), r.acilis, r.yuksek, r.dusuk, r.kapanis, r.hacim]
                  for r in veri[p].itertuples(index=False)} for p in pariteler}
    zamanlar = sorted(set().union(*[set(d) for d in mumlar.values()]))
    if BOLUM.upper() == "OGRENME":
        zamanlar = zamanlar[:int(len(zamanlar) * OGRENME_ORANI)]
    isinma_sonu = int(len(zamanlar) * OGRENME_ORANI) if BOLUM.upper() == "SINAV" else 0
    print(f"  {_tarih(zamanlar[0])} -> {_tarih(zamanlar[-1])}"
          + (f" | işlemler {_tarih(zamanlar[isinma_sonu])} sonrası" if isinma_sonu else ""))

    taban = TABAN_DAKIKA[VERI_ARALIGI]
    om = OrderManager(InterfaceManager(sessiz=True), performans_gecmisini_yukle=False)
    strateji = TrendKirilimStratejisi()
    birlestiriciler = {pr: ZamanDilimiBirlestirici(cs.STRATEJI_PROFILLERI[pr]["dakika"], cs.TREND_HTF_TAMPON, taban)
                       for pr in profiller}
    rejim_bir = ZamanDilimiBirlestirici(cs.REJIM_ZAMAN_DILIMI_DAKIKA, 300, taban) \
        if cs.REJIM_ZAMAN_DILIMI_DAKIKA >= taban else None
    sirali = sorted(pariteler, key=lambda p: p != "btcusdt")
    egri = []

    for i, t in enumerate(zamanlar):
        simdi = (t + taban * 60_000) / 1000.0   # mumun KAPANIŞ anı
        kapananlar = {pr: [] for pr in profiller}
        for parite in sirali:
            mum = mumlar[parite].get(t)
            if mum is None:
                continue
            om.bar_kontrol(parite, mum, simdi)
            if parite == "btcusdt" and rejim_bir and rejim_bir.mum_ekle(parite, mum):
                om.rejim_mumlarini_guncelle(rejim_bir.mumlar("btcusdt"))
            for pr in profiller:
                if birlestiriciler[pr].mum_ekle(parite, mum):
                    kapananlar[pr].append(parite)
        for pr in profiller:
            if kapananlar[pr] and i >= isinma_sonu:
                bir = birlestiriciler[pr]
                kalemler = [(p, bir.mumlar(p)[-1][4], bir.mumlar(p)) for p in kapananlar[pr]]
                om.htf_toplu_isle(kalemler, bir.mumlar("btcusdt"), strateji, pr, simdi)
        if i % max(1, 1440 // taban) == 0:
            egri.append((t, om.sanal_bakiye))

    son_fiyat = {p: mumlar[p][max(mumlar[p])][4] for p in pariteler}
    print("\nRAPOR")
    _rapor(om, egri, son_fiyat)


def _tarih(ms):
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def _rapor(om, egri, son_fiyat):
    satirlar = []

    def yaz(m=""):
        print(m)
        satirlar.append(m)

    bas = cs.SANAL_BASLANGIC_BAKIYESI
    yaz("=" * 70)
    yaz(f"Bakiye      : {bas:.2f}$ -> {om.sanal_bakiye:.2f}$ ({(om.sanal_bakiye / bas - 1) * 100:+.2f}%)")
    acik = [poz for poz in om.pozisyonlar.values() if poz]
    if acik:
        acik_pnl = sum(poz.notional * poz.s * (son_fiyat[poz.parite] - poz.giris) / poz.giris for poz in acik)
        yaz(f"Açık kalan  : {len(acik)} pozisyon, anlık {acik_pnl:+.2f}$ "
            f"(bakiyeye ve istatistiklere dahil DEĞİL): {', '.join(p.parite for p in acik)}")
    yaz(f"Komisyon    : {om.toplam_odenen_komisyon:.2f}$")
    if egri:
        e = pd.Series([b for _, b in egri])
        yaz(f"Max düşüş   : %{((1 - e / e.cummax()).max() * 100):.1f} (günlük bakiye eğrisi)")
    if om.eleme_sayaclari:
        yaz("Elemeler    : " + ", ".join(f"{k}={v}" for k, v in om.eleme_sayaclari.items()))
    k = risk.BOYUT_KIRPMA
    if k["kirpilan"]:
        yaz(f"Boyut kırpma: {k['kirpilan']}/{k['toplam']} işlemde marj tavanı riski küçülttü")

    if not os.path.exists(cs.HAFIZA_LOG_DOSYASI):
        yaz("Hiç işlem kapanmadı.")
        _dosyaya(satirlar)
        return
    df = pd.read_csv(cs.HAFIZA_LOG_DOSYASI)
    r = df["r_net"]
    std = r.std(ddof=1)
    kaz, kay = df.loc[df.net_pnl > 0, "net_pnl"].sum(), -df.loc[df.net_pnl < 0, "net_pnl"].sum()
    yaz(f"\nİşlem       : {len(df)} | kazanma %{(r > 0).mean() * 100:.1f} | "
        f"PF {kaz / kay if kay else float('inf'):.2f}")
    yaz(f"Ortalama R  : {r.mean():+.3f} net (brüt {df['r_brut'].mean():+.3f}) | "
        f"t={r.mean() / std * len(r) ** 0.5 if std else float('nan'):.2f}  (|t|<2 = şanstan ayırt edilemiyor)")
    if (r > 0).any() and (r < 0).any():
        yaz(f"Kazanç/kayıp: {r[r > 0].mean():+.2f}R / {r[r < 0].mean():+.2f}R | "
            f"ort. süre {df['sure_saat'].mean() / 24:.1f} gün | ort. stop mesafesi %{df['risk_yuzde'].mean():.1f}")

    zm = pd.to_datetime(df["kapanis_zamani_ms"], unit="ms")
    for baslik, grup in (("YÖN", df["yon"]), ("PARİTE", df["parite"]), ("ÇEYREK", zm.dt.to_period("Q")),
                         ("REJİM", df["rejim"].fillna("-"))):
        yaz(f"\n--- {baslik} ---")
        tablo = df.groupby(grup).agg(n=("r_net", "size"), ortR=("r_net", "mean"), pnl=("net_pnl", "sum"))
        yaz(tablo.round(3).to_string())
    yaz(f"\nİşlem listesi: {cs.HAFIZA_LOG_DOSYASI}")
    yaz("=" * 70)
    _dosyaya(satirlar)


def _dosyaya(satirlar):
    with open(os.path.join(SONUC_DIR, "rapor_ozeti.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar))


if __name__ == "__main__":
    calistir()
