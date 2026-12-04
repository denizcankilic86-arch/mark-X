# core/engine.py
"""
Canlı/paper bot ana döngüsü. Çalıştır:  python core/engine.py   (proje kökünden)

  - Her saniye   : açık pozisyonların stop/tavan kontrolü (sadece fiyat karşılaştırma, CPU yükü ~0)
  - Profil mumu kapanınca (+5sn): borsadan kapanmış mumlar çekilir, strateji çalışır
  - 10 dakikada bir: kısa rapor
"""
import asyncio
import os
import sys
import time

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

import config.settings as cs  # noqa: E402
from core.interface_manager import InterfaceManager  # noqa: E402
from characters.trend_stratejisi import TrendKirilimStratejisi, aktif_profiller  # noqa: E402
from execution import durum_kaydi  # noqa: E402
from execution.order_manager import OrderManager  # noqa: E402
from network.socket_client import BinanceWebSocketClient  # noqa: E402


def interval_adi(dakika):
    if dakika % 1440 == 0:
        return f"{dakika // 1440}d"
    if dakika % 60 == 0:
        return f"{dakika // 60}h"
    return f"{dakika}m"


class Engine:
    def __init__(self):
        self.ws = BinanceWebSocketClient(cs.POPULER_PARITELER)
        self.interface = InterfaceManager()
        self.orders = OrderManager(self.interface)
        self.orders.durumu_geri_yukle(durum_kaydi.durumu_yukle())
        self.strateji = TrendKirilimStratejisi()
        self.htf_mumlar = {}        # {profil: {parite: mumlar}}
        self.islenen = {}           # {profil: {parite: son işlenen mum zamanı}}
        self.son_kova = {}          # {profil: son kontrol edilen zaman kovası}
        self.son_rapor = 0.0
        self.son_rejim_cekimi = 0.0

    async def calistir(self):
        profiller = aktif_profiller()
        print("\n" + "=" * 60)
        print(f"MARK X başladı | {'PAPER' if cs.TEST_MODE else 'CANLI'} | profiller: {', '.join(profiller)}")
        print(f"bakiye: {self.orders.sanal_bakiye:.2f}$ | işlem başı risk: %{cs.ISLEM_BASI_RISK_ORANI * 100:.2f}")
        print("=" * 60 + "\n")
        if not cs.TEST_MODE:
            print("UYARI: TEST_MODE=False ama gerçek emir kodu yok. Bot yine sadece sanal işlem yapar.")

        await self._rejim_guncelle(zorla=True)
        for profil in profiller:
            await self._htf_guncelle(profil, ilk_yukleme=True)
        asyncio.create_task(self.ws.baglan_ve_dinle())
        self.son_rapor = time.time()

        while True:
            try:
                for parite, poz in list(self.orders.pozisyonlar.items()):
                    if poz:
                        self.orders.fiyat_guncelle(parite, self.ws.latest_prices.get(parite, 0.0))
                simdi = time.time()
                for profil in profiller:
                    periyot = cs.STRATEJI_PROFILLERI[profil]["dakika"] * 60
                    kova = int(simdi // periyot)
                    if kova != self.son_kova.get(profil) and simdi - kova * periyot >= 5:
                        self.son_kova[profil] = kova
                        await self._rejim_guncelle()
                        await self._htf_guncelle(profil)
                if simdi - self.son_rapor >= cs.RAPOR_PERIYODU_SANIYE:
                    self._rapor()
            except Exception as e:
                self.interface.kritik_hata_mesaji(e)
            await asyncio.sleep(1)

    async def _htf_guncelle(self, profil, ilk_yukleme=False):
        dakika = cs.STRATEJI_PROFILLERI[profil]["dakika"]
        yeni = await self.ws.ust_zaman_dilimi_mumlarini_indir(interval_adi(dakika), cs.TREND_HTF_TAMPON)
        depo = self.htf_mumlar.setdefault(profil, {})
        depo.update({p: m for p, m in yeni.items() if m})
        islenen = self.islenen.setdefault(profil, {})
        kalemler = []
        for parite in sorted(cs.POPULER_PARITELER, key=lambda p: p != "btcusdt"):  # BTC önce
            mumlar = depo.get(parite)
            if not mumlar:
                continue
            son = mumlar[-1][0]
            if ilk_yukleme or islenen.get(parite) == son:
                islenen[parite] = son   # açılışta eski sinyale girilmez
                continue
            islenen[parite] = son
            fiyat = self.ws.latest_prices.get(parite) or mumlar[-1][4]
            kalemler.append((parite, fiyat, mumlar))
        if kalemler:
            self.orders.htf_toplu_isle(kalemler, depo.get("btcusdt"), self.strateji, profil)

    async def _rejim_guncelle(self, zorla=False):
        if not cs.REJIM_FILTRESI_AKTIF or (not zorla and time.time() - self.son_rejim_cekimi < 600):
            return
        self.son_rejim_cekimi = time.time()
        btc = BinanceWebSocketClient(["btcusdt"])
        yeni = await btc.ust_zaman_dilimi_mumlarini_indir(interval_adi(cs.REJIM_ZAMAN_DILIMI_DAKIKA), 300)
        if yeni.get("btcusdt"):
            self.orders.rejim_mumlarini_guncelle(yeni["btcusdt"])

    def _rapor(self):
        cpu = ram = None
        try:
            import psutil
            cpu, ram = psutil.cpu_percent(interval=None), psutil.virtual_memory().percent
        except ImportError:
            pass
        ek = list(self.orders.performans.ozet())
        if self.orders.son_rejim:
            durum, adx = self.orders.son_rejim
            ek.append(f"rejim: {durum} (BTC 4h ADX {adx:.1f})" if adx is not None else f"rejim: {durum}")
        ek.append(f"açık toplam risk: {self.orders.acik_risk_hesapla():.2f}$ "
                  f"(limit {self.orders.sanal_bakiye * cs.MAX_TOPLAM_ACIK_RISK_ORANI:.2f}$)")
        for p, poz in self.orders.pozisyonlar.items():
            if poz:
                f = self.ws.latest_prices.get(p, 0.0)
                ek.append(f"{p.upper()} {poz.yon}: anlık {poz.kar_r(f):+.2f}R, stop {poz.sl:.6g}")
        self.interface.dashboard_ciz(self.orders, self.ws.latest_prices.get("btcusdt", 0.0), cpu, ram,
                                     self.ws.kopma_sayisini_al_ve_sifirla(), ek)
        self.son_rapor = time.time()


if __name__ == "__main__":
    asyncio.run(Engine().calistir())
