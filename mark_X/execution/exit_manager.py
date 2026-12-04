# execution/exit_manager.py
"""
Tek bir açık pozisyonun seviyeleri ve çıkış kuralları.
  - İlk stop  : giriş -/+ sl_atr x ATR (likidasyon tavanı ve %0.2 taban ile)
  - Tavan     : giriş +/- TREND_MAX_HEDEF_R x risk (sadece emniyet)
  - İz süren  : profil mumu KAPANINCA stop = en iyi fiyat -/+ trailing_atr x ATR, asla gevşemez
  - Başabaş   : kâr BASABAS_R'ı görünce stop en az giriş + tampon
"""
import config.settings as cs


class Pozisyon:
    ALANLAR = ("parite", "yon", "profil", "giris", "sl", "tavan", "notional", "kaldirac",
               "ilk_risk_mesafesi", "ilk_risk_usd", "komisyon", "acilis_s", "en_iyi",
               "mfe_r", "mae_r", "rejim")

    def __init__(self, **kw):
        for a in self.ALANLAR:
            setattr(self, a, kw.get(a))
        self.mfe_r = self.mfe_r or 0.0
        self.mae_r = self.mae_r or 0.0
        self.komisyon = self.komisyon or 0.0

    @classmethod
    def ac(cls, parite, yon, profil, giris, atr, sl_carpani, notional, kaldirac, acilis_s, rejim):
        mesafe = atr * sl_carpani
        if kaldirac > 0:  # stop, likidasyonun güvenli tarafında kalsın
            mesafe = min(mesafe, giris / kaldirac * cs.LIKIDASYON_GUVENLIK_KATSAYISI)
        mesafe = max(mesafe, giris * 0.002)
        s = 1 if yon == "LONG" else -1
        return cls(parite=parite, yon=yon, profil=profil, giris=giris,
                   sl=giris - s * mesafe, tavan=giris + s * mesafe * cs.TREND_MAX_HEDEF_R,
                   notional=notional, kaldirac=kaldirac, ilk_risk_mesafesi=mesafe,
                   ilk_risk_usd=notional * mesafe / giris, acilis_s=acilis_s,
                   en_iyi=giris, rejim=rejim)

    @property
    def s(self):
        return 1 if self.yon == "LONG" else -1

    def kar_r(self, fiyat):
        return self.s * (fiyat - self.giris) / self.ilk_risk_mesafesi if self.ilk_risk_mesafesi else 0.0

    def ekstrem_guncelle(self, fiyat):
        r = self.kar_r(fiyat)
        self.mfe_r = max(self.mfe_r, r)
        self.mae_r = min(self.mae_r, r)

    def stop_riski_usd(self):
        """Stop'a gelinirse kaybedilecek tutar (stop kâr tarafına geçtiyse 0)."""
        kayip = self.s * (self.giris - self.sl) / self.giris
        return max(0.0, kayip) * self.notional

    def trailing_guncelle(self, bar_yuksek, bar_dusuk, atr, carpan):
        """Profil mumu kapandığında çağrılır. Stop sadece lehe hareket eder."""
        if atr <= 0:
            return
        if self.s == 1:
            self.en_iyi = max(self.en_iyi, bar_yuksek)
        else:
            self.en_iyi = min(self.en_iyi, bar_dusuk)
        yeni = self.en_iyi - self.s * atr * carpan
        if cs.BASABAS_R is not None and self.kar_r(self.en_iyi) >= cs.BASABAS_R:
            be = self.giris * (1 + self.s * cs.BREAKEVEN_TAMPON_YUZDE)
            yeni = max(yeni, be) if self.s == 1 else min(yeni, be)
        if (self.s == 1 and yeni > self.sl) or (self.s == -1 and yeni < self.sl):
            self.sl = yeni

    def bar_cikisi(self, o, h, l):
        """
        Bir mumun içinde stop/tavan tetiklendi mi? (backtest)
        Kötü senaryo önce: aynı mumda ikisi de değdiyse STOP sayılır.
        Mum stopun ötesinde açıldıysa (gap) açılıştan dolar.
        Dönüş: (sebep, dolum_fiyati) ya da (None, None)
        """
        if self.s == 1:
            if l <= self.sl:
                return "STOP", min(o, self.sl)
            if h >= self.tavan:
                return "TAVAN", self.tavan
        else:
            if h >= self.sl:
                return "STOP", max(o, self.sl)
            if l <= self.tavan:
                return "TAVAN", self.tavan
        return None, None

    def fiyat_cikisi(self, fiyat):
        """Canlı fiyatla stop/tavan kontrolü. Dönüş: sebep ya da None."""
        if self.s * (fiyat - self.sl) <= 0:
            return "STOP"
        if self.s * (fiyat - self.tavan) >= 0:
            return "TAVAN"
        return None

    def sozluk(self):
        return {a: getattr(self, a) for a in self.ALANLAR}
