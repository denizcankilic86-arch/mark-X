# backtest/arastirma.py
"""
HIZLI ARAŞTIRMA SİMÜLATÖRÜ (vektörel sinyal + basit pozisyon döngüsü, saniyeler sürer).

calistir.py canlı botun sınıflarını mum mum koşturur (portföy, risk limitleri, bakiye).
Bu dosya ise her pariteyi TEK BAŞINA, sınırsız sermayeyle ölçer: "sinyalin kendisinin
kenarı var mı?" sorusu için. optimize_et.py ve uzun_donem_dogrulama.py bunu kullanır.

Kurallar botla aynı: sinyal mum kapanışında, giriş SONRAKİ mumun açılışında (ileriye bakma yok),
aynı mumda stop ve hedef ikisi de değerse STOP sayılır, maliyet iki bacakta.
"""
import os
import sys

import numpy as np
import pandas as pd

_KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _KOK not in sys.path:
    sys.path.insert(0, _KOK)

import config.settings as cs  # noqa: E402
from characters.trend_stratejisi import trend_sinyal_serisi, atr_serisi  # noqa: E402

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "veri_cache")
PARITELER = list(cs.POPULER_PARITELER)
TF_ADI = {15: "15min", 60: "1h", 240: "4h", 1440: "1D"}


def yukle(parite, tf="1D", kaynak="1h"):
    """Önbellekteki <parite>_<kaynak>.csv'yi okur, gerekirse tf'ye birleştirir (UTC)."""
    df = pd.read_csv(os.path.join(CACHE_DIR, f"{parite}_{kaynak}.csv"))
    df.index = pd.to_datetime(df["zaman"], unit="ms")
    df = df.rename(columns={"acilis": "o", "yuksek": "h", "dusuk": "l", "kapanis": "c", "hacim": "v"})
    df = df[["o", "h", "l", "c", "v"]]
    if tf.lower() not in (kaynak.lower(), "1min"):
        df = df.resample(tf, label="left", closed="left").agg(
            {"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()
    return df


def simule_et(df, sinyal, atr_s, sl_atr=2.5, trailing_atr=4.0, hedef_r=None, basabas_r=None,
              be_tampon=None, min_sl_yuzde=0.002, komisyon=None, slippage=None):
    """Tek parite, tek pozisyon. Dönüş: işlem tablosu (R = maliyet dahil net R)."""
    hedef_r = cs.TREND_MAX_HEDEF_R if hedef_r is None else hedef_r
    be_tampon = cs.BREAKEVEN_TAMPON_YUZDE if be_tampon is None else be_tampon
    komisyon = cs.TAKER_KOMISYON_ORANI if komisyon is None else komisyon
    slippage = cs.TAHMINI_SLIPPAGE_YUZDE if slippage is None else slippage
    o, h, l = df["o"].values, df["h"].values, df["l"].values
    sig, a, idx = sinyal.values, atr_s.values, df.index
    n = len(df)
    islemler = []
    i = 1
    while i < n - 1:
        s = sig[i]
        if s == 0 or np.isnan(a[i]):
            i += 1
            continue
        gb = i + 1
        giris = o[gb] * (1 + slippage * s)
        mesafe = max(a[i] * sl_atr, giris * min_sl_yuzde)
        sl = giris - s * mesafe
        tavan = giris + s * mesafe * hedef_r
        en_iyi, mfe, cikis, j = giris, 0.0, None, gb
        while j < n:
            if (l[j] <= sl) if s == 1 else (h[j] >= sl):
                dolum, cikis = (min(o[j], sl) if s == 1 else max(o[j], sl)), "STOP"
            elif (h[j] >= tavan) if s == 1 else (l[j] <= tavan):
                dolum, cikis = tavan, "TAVAN"
            if cikis:
                break
            en_iyi = max(en_iyi, h[j]) if s == 1 else min(en_iyi, l[j])
            mfe = max(mfe, s * (en_iyi - giris) / mesafe)
            yeni = en_iyi - s * a[j] * trailing_atr
            if basabas_r is not None and s * (en_iyi - giris) / mesafe >= basabas_r:
                be = giris * (1 + s * be_tampon)
                yeni = max(yeni, be) if s == 1 else min(yeni, be)
            if (s == 1 and yeni > sl) or (s == -1 and yeni < sl):
                sl = yeni
            j += 1
        if cikis is None:
            break  # veri sonunda hâlâ açık: sayılmaz
        dolum *= (1 - slippage * s)
        brut = s * (dolum - giris) / giris
        net = brut - 2 * komisyon
        islemler.append({"zaman": idx[gb], "cikis_zamani": idx[j], "yon": s, "cikis": cikis,
                         "R": net / (mesafe / giris), "R_brut": brut / (mesafe / giris),
                         "risk_yuzde": mesafe / giris, "bar": j - gb, "mfe": mfe})
        i = j + 1
    return pd.DataFrame(islemler)


def ozet(t, etiket=""):
    if t is None or t.empty:
        return {"strateji": etiket, "n": 0}
    kaz, kay = t.loc[t.R > 0, "R"].sum(), -t.loc[t.R < 0, "R"].sum()
    orta = t.zaman.min() + (t.zaman.max() - t.zaman.min()) / 2
    std = t.R.std(ddof=1) if len(t) > 1 else np.nan
    return {"strateji": etiket, "n": len(t), "win%": round((t.R > 0).mean() * 100, 1),
            "ortR": round(t.R.mean(), 3), "t": round(t.R.mean() / std * np.sqrt(len(t)), 2) if std else np.nan,
            "PF": round(kaz / kay, 2) if kay > 0 else np.inf, "toplamR": round(t.R.sum(), 1),
            "1.yariR": round(t[t.zaman < orta].R.mean(), 3), "2.yariR": round(t[t.zaman >= orta].R.mean(), 3),
            "ort_risk%": round(t.risk_yuzde.mean() * 100, 2), "ort_bar": round(t.bar.mean(), 1)}


def veri_hazirla(profil="UZUN_1D", kaynak="1h", pariteler=None):
    tf = TF_ADI.get(cs.STRATEJI_PROFILLERI[profil]["dakika"], "1D")
    return {p: yukle(p, tf, kaynak) for p in (pariteler or PARITELER)}


def trend_stratejisini_kos(veriler, profil="UZUN_1D", **degisiklik):
    """
    Profilin ayarlarıyla (istenirse bazılarını değiştirerek) tüm paritelerde koşturur.
    degisiklik: donchian, ema_periyodu, adx_esigi, btc_filtresi, sl_atr, trailing_atr, basabas_r
    """
    pa = cs.STRATEJI_PROFILLERI[profil]
    sinyal_arg = dict(donchian=pa["donchian"], ema_periyodu=pa["ema"], adx_esigi=pa["adx"],
                      btc_filtresi=cs.TREND_BTC_FILTRESI, min_mum=pa["min_mum"])
    sim_arg = dict(sl_atr=pa["sl_atr"], trailing_atr=pa["trailing_atr"], basabas_r=cs.BASABAS_R)
    for k, v in degisiklik.items():
        (sinyal_arg if k in sinyal_arg else sim_arg)[k] = v
    btc = veriler.get("btcusdt")
    tum = []
    for p, df in veriler.items():
        s = trend_sinyal_serisi(df, btc, **sinyal_arg)
        t = simule_et(df, s, atr_serisi(df, cs.TREND_ATR_PERIYODU), **sim_arg)
        if not t.empty:
            t["parite"] = p
            tum.append(t)
    return pd.concat(tum).sort_values("zaman").reset_index(drop=True) if tum else pd.DataFrame()
