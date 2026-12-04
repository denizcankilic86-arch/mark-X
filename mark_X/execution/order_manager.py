# execution/order_manager.py
"""
Emir ve takip motoru: sanal bakiye, açık pozisyonlar, giriş/çıkış akışı.
Canlı bot (core/engine.py) ve backtest (backtest/calistir.py) AYNI sınıfı kullanır.

Akış:
  - Her fiyat güncellemesi / her backtest mumu : stop ve tavan kontrolü (ucuz)
  - Profil mumu KAPANINCA (htf_toplu_isle)     : iz süren stop güncellenir, yeni sinyaller aranır,
                                                 risk limitlerinden geçenler açılır
"""
import time
from collections import defaultdict

import config.settings as cs
from characters.performans_takipcisi import PerformansTakipcisi
from characters.trend_stratejisi import rejim_durumu
from execution import durum_kaydi
from execution import risk_manager as risk
from execution.exit_manager import Pozisyon


class OrderManager:
    def __init__(self, interface=None, performans_gecmisini_yukle=True):
        self.interface = interface
        self.sanal_bakiye = cs.SANAL_BASLANGIC_BAKIYESI
        self.pozisyonlar = {p: None for p in cs.POPULER_PARITELER}
        self.kazanan_sayisi = 0
        self.kaybeden_sayisi = 0
        self.toplam_odenen_komisyon = 0.0
        self.son_kapanis_zamani_ms = {p: None for p in cs.POPULER_PARITELER}
        self.eleme_sayaclari = defaultdict(int)
        self.rejim_mumlari = None
        self.son_rejim = None
        self._bar_giris = {}
        self.performans = PerformansTakipcisi()
        if performans_gecmisini_yukle:
            self.performans.csvden_yukle()

    # ------------------------------------------------------------------ durum
    def durumu_geri_yukle(self, veri):
        if not veri:
            return
        if veri.get("sanal_bakiye") is not None:
            self.sanal_bakiye = veri["sanal_bakiye"]
        self.kazanan_sayisi = veri.get("kazanan", 0)
        self.kaybeden_sayisi = veri.get("kaybeden", 0)
        self.toplam_odenen_komisyon = veri.get("toplam_odenen_komisyon", 0.0)
        if veri.get("tepe_bakiye"):
            self.performans.tepe_bakiye = veri["tepe_bakiye"]
        for parite, d in (veri.get("acik_pozisyonlar") or {}).items():
            if parite in self.pozisyonlar:
                self.pozisyonlar[parite] = Pozisyon(**d)
        acik = sum(1 for p in self.pozisyonlar.values() if p)
        print(f"[DURUM] Önceki oturumdan devam: bakiye={self.sanal_bakiye:.2f}$, {acik} açık pozisyon.")

    def acik_pariteler(self):
        return [p for p, poz in self.pozisyonlar.items() if poz]

    def acik_risk_hesapla(self, yon=None):
        return sum(poz.stop_riski_usd() for poz in self.pozisyonlar.values()
                   if poz and (yon is None or poz.yon == yon))

    def _bildir(self, tip, detay):
        if self.interface:
            self.interface.anlik_islem_bildirimi(tip, detay)

    def _tani(self, mesaj):
        if cs.DEBUG_SEVIYESI == "TAM":
            print(mesaj)

    # ------------------------------------------------------------------ çıkış kontrolü
    def fiyat_guncelle(self, parite, fiyat, simdi_s=None):
        """Canlı: her fiyat güncellemesinde stop/tavan kontrolü."""
        poz = self.pozisyonlar.get(parite)
        if not poz or fiyat <= 0:
            return
        poz.ekstrem_guncelle(fiyat)
        sebep = poz.fiyat_cikisi(fiyat)
        if sebep:
            self.pozisyonu_kapat(parite, fiyat, sebep, simdi_s)

    def bar_kontrol(self, parite, mum, simdi_s):
        """Backtest: bir mumun (o,h,l) içinde stop/tavan tetiklendi mi."""
        poz = self.pozisyonlar.get(parite)
        if not poz:
            return
        o, h, l = mum[1], mum[2], mum[3]
        sebep, dolum = poz.bar_cikisi(o, h, l)
        # MFE/MAE: stop olan mumda lehe uç sayılmaz (hangisi önce geldi bilinmiyor)
        if sebep == "STOP":
            poz.ekstrem_guncelle(dolum)
        else:
            poz.ekstrem_guncelle(h if poz.yon == "LONG" else l)
            poz.ekstrem_guncelle(l if poz.yon == "LONG" else h)
        if sebep:
            self.pozisyonu_kapat(parite, dolum, sebep, simdi_s)

    def pozisyonu_kapat(self, parite, fiyat, sebep, simdi_s=None):
        poz = self.pozisyonlar[parite]
        if not poz:
            return
        simdi_s = simdi_s if simdi_s is not None else time.time()
        cikis = risk.slippage_uygula(poz.yon, fiyat, "CIKIS")
        pnl = poz.notional * poz.s * (cikis - poz.giris) / poz.giris
        komisyon = risk.komisyon_hesapla(poz.notional)
        self.sanal_bakiye += pnl - komisyon
        self.toplam_odenen_komisyon += komisyon
        poz.komisyon += komisyon

        net_pnl = pnl - poz.komisyon
        r_brut = pnl / poz.ilk_risk_usd if poz.ilk_risk_usd else 0.0
        r_net = net_pnl / poz.ilk_risk_usd if poz.ilk_risk_usd else 0.0
        if net_pnl > 0:
            self.kazanan_sayisi += 1
        else:
            self.kaybeden_sayisi += 1

        self.performans.kaydet(poz.profil, r_net)
        self.son_kapanis_zamani_ms[parite] = int(simdi_s * 1000)
        durum_kaydi.islem_yaz({
            "parite": parite, "yon": poz.yon, "profil": poz.profil, "sebep": sebep,
            "giris": round(poz.giris, 8), "cikis": round(cikis, 8),
            "notional": round(poz.notional, 4), "pnl": round(pnl, 4), "net_pnl": round(net_pnl, 4),
            "r_brut": round(r_brut, 4), "r_net": round(r_net, 4),
            "mfe_r": round(poz.mfe_r, 3), "mae_r": round(poz.mae_r, 3),
            "risk_yuzde": round(poz.ilk_risk_mesafesi / poz.giris * 100, 3),
            "sure_saat": round((simdi_s - poz.acilis_s) / 3600.0, 1) if poz.acilis_s else None,
            "giris_zamani_ms": int((poz.acilis_s or simdi_s) * 1000),
            "kapanis_zamani_ms": int(simdi_s * 1000),
            "rejim": poz.rejim, "bakiye": round(self.sanal_bakiye, 4),
        })
        self._bildir("POZ_KAPANDI", {"parite": parite, "sonuc": "KAZANÇ" if net_pnl > 0 else "KAYIP",
                                     "pnl": net_pnl, "r": r_net, "fiyat": cikis, "bakiye": self.sanal_bakiye})
        self.pozisyonlar[parite] = None
        durum_kaydi.durumu_kaydet(self)

    # ------------------------------------------------------------------ profil mumu kapandı
    def rejim_mumlarini_guncelle(self, btc_rejim_mumlari):
        self.rejim_mumlari = btc_rejim_mumlari

    def htf_toplu_isle(self, kalemler, btc_htf_mumlar, strateji, profil, simdi_s=None):
        """
        kalemler: [(parite, fiyat, htf_mumlar), ...]  - bu profilin o an kapanan mumları (BTC önce)
          1) bu profile ait açık pozisyonlarda iz süren stop
          2) pozisyonu olmayan paritelerden sinyal adayları
          3) rejim (BTC 4h ADX) -> risk çarpanı
          4) korelasyon: adaylar güce göre sıralanır, aynı yönde bar başına en fazla N giriş
        """
        pa = cs.STRATEJI_PROFILLERI[profil]
        periyot_ms = pa["dakika"] * 60_000
        simdi_s = simdi_s if simdi_s is not None else time.time()

        adaylar = []
        for parite, fiyat, htf_mumlar in kalemler:
            if not htf_mumlar:
                continue
            son_mum = htf_mumlar[-1]
            poz = self.pozisyonlar[parite]
            if poz:
                if poz.profil == profil:
                    poz.trailing_guncelle(son_mum[2], son_mum[3], strateji.son_atr(htf_mumlar), pa["trailing_atr"])
                continue
            kz = self.son_kapanis_zamani_ms[parite]
            if kz is not None and int(son_mum[0]) < kz <= int(son_mum[0]) + periyot_ms:
                continue  # bu mumun içinde zaten bir pozisyon kapandı, aynı mumla yeniden girme
            sinyal, atr, sebep, guc = strateji.aday_degerlendir(htf_mumlar, btc_htf_mumlar, profil)
            if sinyal in ("LONG", "SHORT"):
                adaylar.append((guc, parite, fiyat, sinyal, atr, sebep))
        durum_kaydi.durumu_kaydet(self)
        if not adaylar:
            return

        rejim, rejim_carpani, rejim_adx = rejim_durumu(self.rejim_mumlari)
        self.son_rejim = (rejim, rejim_adx)
        dakika = int(simdi_s // 60)
        if self._bar_giris.get("dakika") != dakika:
            self._bar_giris = {"dakika": dakika, "LONG": 0, "SHORT": 0}

        for guc, parite, fiyat, sinyal, atr, sebep in sorted(adaylar, key=lambda a: a[0], reverse=True):
            self._tani(f"[TANI] {parite.upper()}: {profil} {sinyal} ({sebep}, güç {guc:.2f})")
            if rejim_carpani <= 0:
                self._elendi(simdi_s, parite, profil, sinyal, "REJIM", f"yatay adx={rejim_adx:.1f}")
                continue
            if self._bar_giris[sinyal] >= cs.KORELASYON_MAX_YENI_GIRIS_BAR:
                self._elendi(simdi_s, parite, profil, sinyal, "KORELASYON", "bar_giris_limiti")
                continue
            if self._pozisyon_ac(parite, fiyat, sinyal, atr, profil, rejim_carpani, simdi_s, rejim):
                self._bar_giris[sinyal] += 1

    def _elendi(self, simdi_s, parite, profil, sinyal, katman, detay):
        self.eleme_sayaclari[katman] += 1
        durum_kaydi.sinyal_yaz(simdi_s, parite, profil, sinyal, "ELENDI", detay)

    def _pozisyon_ac(self, parite, fiyat, sinyal, atr, profil, rejim_carpani, simdi_s, rejim):
        pa = cs.STRATEJI_PROFILLERI[profil]
        risk_orani = self.performans.risk_orani(profil, self.sanal_bakiye) * rejim_carpani
        giris = risk.slippage_uygula(sinyal, fiyat, "GIRIS")
        notional, kaldirac, _ = risk.risk_bazli_boyut_hesapla(self.sanal_bakiye, giris, atr * pa["sl_atr"],
                                                              risk_orani)
        if notional <= 0:
            return False
        poz = Pozisyon.ac(parite, sinyal, profil, giris, atr, pa["sl_atr"], notional, kaldirac, simdi_s, rejim)

        if self.acik_risk_hesapla() + poz.ilk_risk_usd > self.sanal_bakiye * cs.MAX_TOPLAM_ACIK_RISK_ORANI:
            self._elendi(simdi_s, parite, profil, sinyal, "TOPLAM_RISK", "toplam_acik_risk")
            return False
        if (self.acik_risk_hesapla(sinyal) + poz.ilk_risk_usd
                > self.sanal_bakiye * cs.MAX_AYNI_YON_ACIK_RISK_ORANI):
            self._elendi(simdi_s, parite, profil, sinyal, "KORELASYON", "ayni_yon_risk")
            return False
        yonlu = {p: ({"yon": q.yon, "notional": q.notional} if q else None) for p, q in self.pozisyonlar.items()}
        if risk.yonlu_maruziyet_asiliyor_mu(self.sanal_bakiye, yonlu, parite, sinyal, notional):
            self._elendi(simdi_s, parite, profil, sinyal, "MARUZIYET", "yon_maruziyeti")
            return False

        komisyon = risk.komisyon_hesapla(notional)
        self.sanal_bakiye -= komisyon
        self.toplam_odenen_komisyon += komisyon
        poz.komisyon = komisyon
        self.pozisyonlar[parite] = poz
        durum_kaydi.sinyal_yaz(simdi_s, parite, profil, sinyal, "ALINDI",
                               f"risk%={risk_orani * 100:.2f} kaldirac={kaldirac} rejim={rejim}")
        self._bildir("POZ_ACILDI", {"parite": f"{parite} [{profil}]", "yon": sinyal, "kaldirac": kaldirac,
                                    "fiyat": giris, "notional": notional, "bakiye": self.sanal_bakiye,
                                    "sl": poz.sl, "risk_usd": poz.ilk_risk_usd})
        durum_kaydi.durumu_kaydet(self)
        return True
