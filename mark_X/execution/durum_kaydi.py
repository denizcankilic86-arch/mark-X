# execution/durum_kaydi.py
"""
Diske yazılan her şey burada:
  - logs/bot_durumu.json        : bakiye + açık pozisyonlar (restart'ta kaldığı yerden devam)
  - logs/transaction_history.csv: kapanan işlemler (net R, MFE/MAE dahil)
  - logs/sinyal_gunlugu.csv     : üretilen sinyaller, alınan/elenen + sebep
Yollar cs.* üzerinden ÇAĞRI ANINDA okunur; backtest bunları kendi klasörüne yönlendirir.
"""
import json
import os
import time

import pandas as pd

import config.settings as cs


def durumu_kaydet(om):
    veri = {
        "guncelleme_zamani": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sanal_bakiye": round(om.sanal_bakiye, 4),
        "kazanan": om.kazanan_sayisi,
        "kaybeden": om.kaybeden_sayisi,
        "toplam_odenen_komisyon": round(om.toplam_odenen_komisyon, 4),
        "tepe_bakiye": round(om.performans.tepe_bakiye or om.sanal_bakiye, 4),
        "acik_pozisyonlar": {p: poz.sozluk() for p, poz in om.pozisyonlar.items() if poz},
    }
    try:
        os.makedirs(os.path.dirname(cs.BOT_DURUM_DOSYASI), exist_ok=True)
        with open(cs.BOT_DURUM_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(veri, f, indent=2, ensure_ascii=False)
    except Exception:
        pass  # bilgi amaçlı; yazılamazsa bot durmasın


def durumu_yukle():
    if not os.path.exists(cs.BOT_DURUM_DOSYASI):
        return None
    try:
        with open(cs.BOT_DURUM_DOSYASI, "r", encoding="utf-8") as f:
            veri = json.load(f)
    except Exception:
        return None
    # Eski (Mark IX ve öncesi) format: bakiye korunur, açık pozisyonlar yeni formata uymaz.
    if "kazanan" not in veri:
        print("[DURUM] Eski formatta durum dosyası bulundu; sadece bakiye alınıyor, eski açık pozisyonlar atlandı.")
        return {"sanal_bakiye": veri.get("sanal_bakiye"), "tepe_bakiye": veri.get("tepe_bakiye")}
    return veri


def islem_yaz(kayit):
    """Kapanan işlemi CSV'ye ekler. Başlık değiştiyse dosya yeni düzende bir kez yeniden yazılır."""
    try:
        os.makedirs(os.path.dirname(cs.HAFIZA_LOG_DOSYASI), exist_ok=True)
        df = pd.DataFrame([kayit])
        yol = cs.HAFIZA_LOG_DOSYASI
        if os.path.exists(yol) and os.path.getsize(yol) > 0:
            with open(yol, encoding="utf-8") as f:
                baslik = f.readline().strip().split(",")
            if baslik != list(df.columns):
                eski = pd.read_csv(yol)
                pd.concat([eski, df], ignore_index=True).to_csv(yol, index=False, encoding="utf-8")
                return
            df.to_csv(yol, mode="a", index=False, header=False, encoding="utf-8")
        else:
            df.to_csv(yol, index=False, encoding="utf-8")
    except Exception as e:
        print(f"UYARI: işlem CSV'ye yazılamadı: {e}")


def sinyal_yaz(zaman_s, parite, profil, sinyal, karar, detay=""):
    if not cs.SINYAL_GUNLUGU_AKTIF:
        return
    try:
        yol = cs.SINYAL_GUNLUGU_DOSYASI
        yeni = not os.path.exists(yol)
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        with open(yol, "a", encoding="utf-8") as f:
            if yeni:
                f.write("zaman,parite,profil,sinyal,karar,detay\n")
            z = time.strftime("%Y-%m-%d %H:%M", time.gmtime(zaman_s))
            f.write(f"{z},{parite},{profil},{sinyal},{karar},{detay}\n")
    except Exception:
        pass
