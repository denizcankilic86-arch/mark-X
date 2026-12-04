# characters/trend_stratejisi.py
"""
ÜST ZAMAN DİLİMİ TREND KIRILIMI - tek doğruluk kaynağı.

Canlı bot, event-driven backtest (calistir.py) ve araştırma/optimizasyon
(arastirma.py, optimize_et.py) AYNI trend_sinyal_serisi() fonksiyonunu çağırır.

LONG  : kapanış > önceki N mumun en yükseği  VE kapanış > EMA  VE ADX > eşik  VE BTC trendi yukarı
SHORT : simetriği.
Çıkış : ilk stop = giriş -/+ sl_atr x ATR, sonra mum kapanışlarında iz süren stop (trailing_atr x ATR).
"""
import numpy as np
import pandas as pd

import config.settings as cs

KOLONLAR = ["zaman", "o", "h", "l", "c", "v"]


# ------------------------------------------------------------------ vektörel indikatörler
def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def atr_serisi(df, n=14):
    pc = df["c"].shift(1)
    tr = pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def adx_serisi(df, n=14):
    up = df["h"].diff()
    dn = -df["l"].diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    a = atr_serisi(df, n)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / a
    ndi = 100 * ndm.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi + 1e-12)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


def btc_trend_serisi(btc_df, ema_periyodu):
    """+1 / -1 / 0: BTC'nin kısa EMA'sı (periyot/4) uzun EMA'nın üstünde mi altında mı."""
    return np.sign(ema(btc_df["c"], max(ema_periyodu // 4, 2)) - ema(btc_df["c"], ema_periyodu))


def listeden_df(mumlar):
    """[zaman,o,h,l,c,v] listesi -> DataFrame (zaman indeksli)."""
    df = pd.DataFrame(mumlar, columns=KOLONLAR).astype(float)
    df.index = df["zaman"].astype("int64")
    return df


# ------------------------------------------------------------------ SİNYAL
def trend_sinyal_serisi(df, btc_df=None, donchian=20, ema_periyodu=100, adx_esigi=20.0,
                        btc_filtresi=None, min_mum=110):
    """Her mum için +1 / -1 / 0. Sadece mum KAPANIŞINDA bilinen bilgi kullanılır."""
    btc_filtresi = cs.TREND_BTC_FILTRESI if btc_filtresi is None else btc_filtresi
    c = df["c"]
    ust = df["h"].rolling(donchian).max().shift(1)
    alt = df["l"].rolling(donchian).min().shift(1)
    e = ema(c, ema_periyodu)
    trend_var = adx_serisi(df) > adx_esigi

    long_ = (c > ust) & (c > e) & trend_var
    short_ = (c < alt) & (c < e) & trend_var

    if btc_filtresi and btc_df is not None and len(btc_df) > 0:
        b = btc_trend_serisi(btc_df, ema_periyodu).reindex(df.index).ffill()
        long_ &= b > 0
        short_ &= b < 0

    s = pd.Series(0, index=df.index)
    s[long_] = 1
    s[short_] = -1
    if min_mum:
        s.iloc[:min_mum] = 0  # EMA oturmadan sinyal yok
    return s


def profil_parametreleri(profil_adi):
    p = cs.STRATEJI_PROFILLERI[profil_adi]
    return dict(donchian=p["donchian"], ema_periyodu=p["ema"], adx_esigi=p["adx"], min_mum=p["min_mum"])


def aktif_profiller():
    return [ad for ad, p in cs.STRATEJI_PROFILLERI.items() if p.get("aktif")]


def rejim_durumu(btc_rejim_mumlari):
    """(durum, risk_carpani, adx): KAPALI / BILINMIYOR / TREND / YATAY."""
    if not cs.REJIM_FILTRESI_AKTIF:
        return "KAPALI", 1.0, None
    if not btc_rejim_mumlari or len(btc_rejim_mumlari) < cs.REJIM_MIN_MUM:
        return "BILINMIYOR", 1.0, None
    adx = float(adx_serisi(listeden_df(btc_rejim_mumlari)).iloc[-1])
    if adx >= cs.REJIM_ADX_ESIGI:
        return "TREND", 1.0, adx
    return "YATAY", cs.REJIM_YATAY_RISK_CARPANI, adx


class TrendKirilimStratejisi:
    """Canlı bot / backtest için: sadece SON kapanmış mumun kararını verir."""

    def aday_degerlendir(self, htf_mumlar, btc_htf_mumlar, profil_adi):
        """
        Dönüş: (sinyal "LONG"/"SHORT"/"BEKLE", atr, sebep, guc)
        guc = kırılımın kanalı kaç ATR geçtiği (aynı anda çok aday varsa güçlüler seçilir).
        """
        arg = profil_parametreleri(profil_adi)
        if len(htf_mumlar) < arg["min_mum"]:
            return "BEKLE", 0.0, f"ısınma ({len(htf_mumlar)}/{arg['min_mum']})", 0.0
        df = listeden_df(htf_mumlar)
        btc_df = listeden_df(btc_htf_mumlar) if btc_htf_mumlar else None
        son = int(trend_sinyal_serisi(df, btc_df, **arg).iloc[-1])
        atr = float(atr_serisi(df, cs.TREND_ATR_PERIYODU).iloc[-1])
        if son == 0 or atr <= 0:
            return "BEKLE", atr, "koşul yok", 0.0
        n = arg["donchian"]
        onceki = htf_mumlar[-(n + 1):-1]
        kapanis = htf_mumlar[-1][4]
        if son == 1:
            return "LONG", atr, "yukarı kırılım", (kapanis - max(m[2] for m in onceki)) / atr
        return "SHORT", atr, "aşağı kırılım", (min(m[3] for m in onceki) - kapanis) / atr

    @staticmethod
    def son_atr(htf_mumlar):
        if len(htf_mumlar) < cs.TREND_ATR_PERIYODU + 1:
            return 0.0
        return float(atr_serisi(listeden_df(htf_mumlar), cs.TREND_ATR_PERIYODU).iloc[-1])


class ZamanDilimiBirlestirici:
    """
    Küçük mumlardan (backtest'te 1m / 1h / 1d) KAPANMIŞ üst zaman dilimi mumları üretir.
    taban_dakika: beslenen mumların aralığı. Kova, son alt mumu gelince kapanır;
    veri boşluğunda bir sonraki kovanın ilk mumu gelince kapanır.
    """

    def __init__(self, dakika=1440, maks_mum=400, taban_dakika=1):
        self.periyot_ms = dakika * 60_000
        self.taban_ms = taban_dakika * 60_000
        self.maks_mum = maks_mum
        self.acik = {}
        self.kapali = {}

    def mumlar(self, parite):
        return self.kapali.get(parite, [])

    def _kapat(self, parite):
        m = self.acik.pop(parite, None)
        if m is None:
            return
        liste = self.kapali.setdefault(parite, [])
        liste.append(m)
        if len(liste) > self.maks_mum:
            del liste[0]

    def mum_ekle(self, parite, mum):
        """Dönüş: bu çağrıda bir üst zaman dilimi mumu kapandıysa True."""
        t = int(mum[0])
        bucket = t - (t % self.periyot_ms)
        kapandi = False
        acik = self.acik.get(parite)
        if acik is not None and acik[0] != bucket:
            self._kapat(parite)
            kapandi = True
            acik = None
        if acik is None:
            self.acik[parite] = [bucket, mum[1], mum[2], mum[3], mum[4], mum[5]]
        else:
            acik[2] = max(acik[2], mum[2])
            acik[3] = min(acik[3], mum[3])
            acik[4] = mum[4]
            acik[5] += mum[5]
        if (t + self.taban_ms) % self.periyot_ms == 0:
            self._kapat(parite)
            kapandi = True
        return kapandi
