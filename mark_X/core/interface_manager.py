# core/interface_manager.py
"""Terminal çıktıları: periyodik rapor + işlem açılış/kapanış bildirimleri."""
from datetime import datetime


def fiyat_yaz(deger):
    try:
        deger = float(deger)
    except (TypeError, ValueError):
        return str(deger)
    if deger >= 100:
        return f"{deger:.2f}"
    if deger >= 1:
        return f"{deger:.3f}"
    return f"{deger:.5f}"


class InterfaceManager:
    def __init__(self, sessiz=False):
        self.sessiz = sessiz  # backtest'te işlem bildirimleri basılmaz

    def dashboard_ciz(self, om, btc_fiyat, cpu=None, ram=None, ws_kopma=0, ek_satirlar=()):
        acik = om.acik_pariteler()
        print("\n" + "=" * 60)
        print(f"performans raporu | {datetime.now():%H:%M:%S} | bakiye: {om.sanal_bakiye:.2f}$ | BTC: {btc_fiyat:.0f}")
        print(f"açık pozisyon: {', '.join(p.upper() for p in acik) if acik else 'yok'}")
        print(f"skor: {om.kazanan_sayisi} kazanç / {om.kaybeden_sayisi} kayıp | "
              f"ödenen komisyon: {om.toplam_odenen_komisyon:.2f}$")
        if cpu is not None:
            print(f"cpu: %{cpu} | ram: %{ram}" + (f" | websocket kopma: {ws_kopma}" if ws_kopma else ""))
        if om.eleme_sayaclari:
            print("sinyal elemeleri: " + " | ".join(f"{k.lower()}:{v}" for k, v in om.eleme_sayaclari.items()))
            om.eleme_sayaclari.clear()
        for satir in ek_satirlar:
            print("  " + satir)
        print("=" * 60 + "\n")

    def anlik_islem_bildirimi(self, tip, d):
        if self.sessiz:
            return
        saat = datetime.now().strftime("%H:%M:%S")
        if tip == "POZ_ACILDI":
            print("\n" + "-" * 60)
            print(f"POZİSYON AÇILDI | {d['parite'].upper()} | {d['yon']} | {saat}")
            print(f"giriş: {fiyat_yaz(d['fiyat'])}$ | stop: {fiyat_yaz(d['sl'])}$ | "
                  f"notional: {d['notional']:.2f}$ | kaldıraç: {d['kaldirac']}x")
            print(f"stop olursa kayıp: {d['risk_usd']:.2f}$ | bakiye: {d['bakiye']:.2f}$")
            print("-" * 60 + "\n")
        elif tip == "POZ_KAPANDI":
            print("\n" + "=" * 60)
            print(f"POZİSYON KAPANDI | {d['parite'].upper()} | {d['sonuc']} | {saat}")
            print(f"net pnl: {d['pnl']:+.2f}$ ({d['r']:+.2f}R) | çıkış: {fiyat_yaz(d['fiyat'])}$ | "
                  f"bakiye: {d['bakiye']:.2f}$")
            print("=" * 60 + "\n")

    @staticmethod
    def kritik_hata_mesaji(hata):
        print(f"\nUYARI: {hata}\n")
