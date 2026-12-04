# backtest/paper_rapor.py
"""
[MARK V.2] PAPER TEST RAPORU - "canlı sonuç, backtest beklentisine uyuyor mu?"

Paper testin amacı para kazanmak değil, ÖLÇMEK. Bu script botun paper modda
biriktirdiği iki dosyayı okuyup tek bir tabloya indirger:
    logs/transaction_history.csv  -> kapanan işlemler (net R, MFE/MAE dahil)
    logs/sinyal_gunlugu.csv       -> üretilen ve ELENEN sinyaller, sebepleriyle

Cevapladığı sorular:
  1) Canlı net R, backtest'in vaat ettiği aralıkta mı? (değilse: kayma/gecikme/
     filtre farkı var demektir - strateji değil, ALTYAPI sorunudur)
  2) Hangi profil, hangi parite, hangi yön kazanıyor?
  3) MFE/MAE: işlemler ortalama kaç R kâra gidip ne kadarını geri veriyor?
     -> iz süren stop çok gevşek mi, çok sıkı mı - TAHMİN DEĞİL, ÖLÇÜM
  4) Sinyaller nerede eleniyor (risk limiti mi, maruziyet mi, ısınma mı)?
  5) İstatistiksel yeterlilik: elindeki örnek sayısıyla "kazanıyor" demek
     mümkün mü? (t-benzeri basit bir güven aralığı ile)

KULLANIM:
    python backtest/paper_rapor.py            # canlı/paper kayıtları
    python backtest/paper_rapor.py backtest   # backtest sonuçları üzerinde
Bot çalışırken de güvenle çalıştırılabilir (sadece okur).
"""
import os
import sys
import math

import pandas as pd

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

import config.settings as cs  # noqa: E402

# Karşılaştırma referansı (örn. uzun_donem_dogrulama.py'nin netR'ı). Strateji/profil DEĞİŞTİĞİNDE bunu güncelle, yoksa
# rapor eski bir profilin beklentisiyle kıyaslar ve yanıltır. None = kıyaslama yapma.
BACKTEST_BEKLENTI_R = None
RISK_ORANI = cs.ISLEM_BASI_RISK_ORANI

# [MARK VI] PyCharm'da sağ tık > Run ile argüman verilemediği için kaynak burada seçilir:
#   "backtest" -> backtest/sonuclar/ (calistir.py'nin son koşusu)
#   "canli"    -> logs/ (paper modda çalışan botun kayıtları)
# Komut satırından argüman verilirse (python backtest/paper_rapor.py canli) o geçerlidir.
KAYNAK = "backtest"


def _oku(yol, ad):
    if not os.path.exists(yol):
        print(f"UYARI: {ad} bulunamadı ({yol}) - bot henüz bu dosyayı üretmemiş olabilir.")
        return pd.DataFrame()
    try:
        df = pd.read_csv(yol)
        return df
    except Exception as e:
        print(f"UYARI: {ad} okunamadı: {e}")
        return pd.DataFrame()


def _r_sutunu(df):
    """Net R (komisyon dahil) varsa onu, yoksa brüt R'ı kullanır. İkisi de yoksa (None, None)."""
    if "r_net" in df.columns and df["r_net"].notna().any():
        return pd.to_numeric(df["r_net"], errors="coerce"), "net R (komisyon dahil)"
    if "r_katsayisi" in df.columns and df["r_katsayisi"].notna().any():
        return pd.to_numeric(df["r_katsayisi"], errors="coerce"), "brüt R (komisyon HARİÇ)"
    return None, None


def _satir(r):
    if len(r) == 0:
        return "işlem yok"
    kaz, kay = r[r > 0].sum(), -r[r < 0].sum()
    pf = kaz / kay if kay > 0 else float("inf")
    return f"n={len(r):4d}  ortR={r.mean():+.3f}  win%={100 * (r > 0).mean():4.1f}  PF={pf:.2f}"


def _guven_araligi(r):
    """Ortalama R için kabaca %95 güven aralığı (normal yaklaşımı)."""
    n = len(r)
    if n < 2:
        return None, None
    hata = 1.96 * r.std(ddof=1) / math.sqrt(n)
    return r.mean() - hata, r.mean() + hata


def _gerekli_ornek(r, hedef=0.0):
    """Ortalamanın `hedef`ten farklı olduğunu %95 güvenle söylemek için gereken işlem sayısı."""
    if len(r) < 2 or abs(r.mean() - hedef) < 1e-9:
        return None
    return int(math.ceil((1.96 * r.std(ddof=1) / (r.mean() - hedef)) ** 2))


def rapor(islem_yolu, sinyal_yolu):
    df = _oku(islem_yolu, "işlem geçmişi")
    if df.empty:
        print("Hiç kapanmış işlem yok - rapor üretilemiyor.")
        return
    r, r_adi = _r_sutunu(df)
    if r is None:
        print(f"Bu dosyada R bilgisi (r_net / r_katsayisi) yok: {islem_yolu}")
        print("Dosya eski bir bot sürümünden kalmış olabilir. Paper testine temiz başlamak için")
        print("bu dosyayı yedekleyip silebilirsin; bot yeni işlemlerle doğru formatta yeniden oluşturur.")
        print("Backtest raporu için: KAYNAK = \"backtest\" (dosyanın başında).")
        return
    df = df.assign(R=r).dropna(subset=["R"])
    if df.empty:
        print("R bilgisi olan kapanmış işlem yok - rapor üretilemiyor.")
        return

    print("=" * 74)
    print(f"PAPER TEST RAPORU   ({len(df)} kapanmış işlem, ölçü: {r_adi})")
    print("=" * 74)
    print(f"GENEL   : {_satir(df.R)}")
    alt, ust = _guven_araligi(df.R)
    if alt is not None:
        print(f"          %95 güven aralığı: [{alt:+.3f} .. {ust:+.3f}]")
        if alt > 0:
            print("          -> Sıfırdan anlamlı şekilde İYİ. Kenar canlıda da görünüyor.")
        elif ust < 0:
            print("          -> Sıfırdan anlamlı şekilde KÖTÜ. Durdur, sebebini ara.")
        else:
            gerekli = _gerekli_ornek(df.R)
            ek = f" (kabaca {gerekli} işlem gerekir, şu an {len(df)})" if gerekli else ""
            print(f"          -> Henüz KARAR VERİLEMEZ: aralık sıfırı kapsıyor{ek}.")
    if BACKTEST_BEKLENTI_R is not None:
        print(f"          Backtest beklentisi {BACKTEST_BEKLENTI_R:+.2f}R | canlı {df.R.mean():+.3f}R "
              f"| fark {df.R.mean() - BACKTEST_BEKLENTI_R:+.3f}R")
    if BACKTEST_BEKLENTI_R is not None and df.R.mean() < BACKTEST_BEKLENTI_R - 0.25:
        print("          UYARI: canlı sonuç backtest'in belirgin altında. Önce ALTYAPIYI şüphelen:")
        print("                 gecikmeli giriş, websocket kopması, farklı fiyattan dolum, eksik mum.")

    if "net_pnl" in df.columns:
        egri = cs.SANAL_BASLANGIC_BAKIYESI + df["net_pnl"].fillna(0).cumsum()
        mdd = (1 - egri / egri.cummax()).max() * 100
        print(f"BAKİYE  : {egri.iloc[-1]:.2f}$  (başlangıç {cs.SANAL_BASLANGIC_BAKIYESI:.0f}$)  "
              f"max düşüş %{mdd:.1f}")

    if "yon" in df.columns and {"LONG", "SHORT"}.issubset(set(df["yon"].astype(str))):
        lo = df[df.yon == "LONG"].R
        sh = df[df.yon == "SHORT"].R
        if len(lo) >= 15 and len(sh) >= 15 and lo.mean() > 0.1 > sh.mean() + 0.1:
            print("\nNOT: LONG'lar kazanıyor, SHORT'lar kaybediyor. Bu, gerçek bir asimetri de")
            print("     olabilir (kripto uzun vadede yükseliş eğilimli), tek bir boğa dönemine")
            print("     ait bir yanılsama da. SADECE-LONG'a geçmeden önce optimize_et.py ile")
            print("     ayı dönemi de içeren uzun veride kontrol et - aksi halde bir sonraki")
            print("     ayı piyasasında tüm kenarını kaybedersin.")

    for kolon, baslik in (("profil", "PROFİL"), ("yon", "YÖN"), ("parite", "PARİTE")):
        if kolon in df.columns and df[kolon].notna().any():
            print(f"\n--- {baslik} BAZLI ---")
            for ad, g in df.groupby(df[kolon].astype(str)):
                print(f"  {ad:14s}: {_satir(g.R)}")

    # [MARK VI] AY BAZLI: kısa ve iç içe pencereler (45/60/120 gün) hep en son dönemi
    # ölçtüğü için yanıltıcıdır. Uzun tek bir koşuyu ay ay okumak, stratejinin hangi
    # piyasa koşulunda kazanıp kaybettiğini gösterir.
    zaman_kolonu = next((k for k in ("kapanis_zamani_ms", "giris_zamani_ms") if k in df.columns), None)
    if zaman_kolonu and df[zaman_kolonu].notna().any():
        zm = pd.to_datetime(df[zaman_kolonu], unit="ms", errors="coerce")
        print("\n--- AY BAZLI (kapanış ayı) ---")
        pozitif_ay = 0
        aylar = df.groupby(zm.dt.to_period("M"))
        for ay, g in aylar:
            pozitif_ay += int(g.R.mean() > 0)
            pnl_txt = f"  pnl={g['net_pnl'].sum():+8.2f}$" if "net_pnl" in g.columns else ""
            print(f"  {str(ay):8s}: {_satir(g.R)}{pnl_txt}")
        print(f"  Pozitif ay: {pozitif_ay}/{len(aylar)}")

    if "rejim" in df.columns and df["rejim"].notna().any():
        print("\n--- REJİM BAZLI (giriş anındaki BTC 4h rejimi) ---")
        for ad, g in df.groupby(df["rejim"].astype(str)):
            print(f"  {ad:14s}: {_satir(g.R)}")

    # ---------------------------------------------------------------- MFE / MAE
    if {"mfe_r", "mae_r"}.issubset(df.columns) and df["mfe_r"].notna().any():
        m = df.dropna(subset=["mfe_r"])
        kazanan = m[m.R > 0]
        kaybeden = m[m.R <= 0]
        print("\n--- MFE / MAE (iz süren stop ayarı için ÖLÇÜM) ---")
        print(f"  Ortalama en iyi nokta (MFE): {m.mfe_r.mean():+.2f}R   "
              f"kazananlarda {kazanan.mfe_r.mean() if len(kazanan) else float('nan'):+.2f}R")
        print(f"  Ortalama kapanış (R)       : {m.R.mean():+.2f}R")
        if len(m):
            geri_verilen = (m.mfe_r - m.R).mean()
            print(f"  Ortalama geri verilen kâr  : {geri_verilen:.2f}R "
                  f"(kârın %{100 * geri_verilen / m.mfe_r.mean() if m.mfe_r.mean() else 0:.0f}'i)")
        print(f"  Ortalama en kötü nokta (MAE): {m.mae_r.mean():+.2f}R   "
              f"kazananlarda {kazanan.mae_r.mean() if len(kazanan) else float('nan'):+.2f}R")
        # Yorum kuralları - ölçüme dayalı, otomatik ayar YOK (kararı sen verirsin)
        if len(m) >= 20:
            if (m.mfe_r - m.R).mean() > 1.0:
                print("  => İşlemler kârın 1R'dan fazlasını geri veriyor. Bu, iz süren stopun gevşek")
                print("     olduğunun İŞARETİ olabilir - ama trend takibinde kâr geri vermek NORMALDİR")
                print("     (90 günlük araştırmada daha GEVŞEK trailing daha iyi sonuç verdi).")
                print("     Bu yüzden karar verme: optimize_et.py ile uzun veride kıyasla.")
            if len(kaybeden) and kaybeden.mfe_r.mean() > 1.0:
                print("  => Kaybedenler ortalama 1R'dan fazla kâra gidip dönüyor: BASABAS_R'ı düşürmeyi dene.")
            if len(kazanan) and kazanan.mae_r.mean() < -0.8:
                print("  => Kazananlar stop'a çok yaklaşıyor: SL biraz DAR olabilir (önce uzun veride ölç).")
        else:
            print("  (en az 20 işlem birikince bu bölüm yorum da üretir)")

    # ---------------------------------------------------------------- sinyal günlüğü
    sg = _oku(sinyal_yolu, "sinyal günlüğü")
    if not sg.empty and "karar" in sg.columns:
        print("\n--- SİNYAL GÜNLÜĞÜ ---")
        toplam = len(sg)
        alinan = (sg.karar == "ALINDI").sum()
        print(f"  Üretilen sinyal: {toplam}  |  alınan: {alinan}  |  elenen: {toplam - alinan}")
        elenen = sg[sg.karar != "ALINDI"]
        if len(elenen) and "detay" in elenen.columns:
            for sebep, adet in elenen.detay.fillna("?").value_counts().items():
                print(f"    {sebep:24s}: {adet}")
            if (elenen.detay == "toplam_acik_risk").sum() > alinan:
                print("  => Sinyallerin çoğu TOPLAM RİSK limitine takılıyor. Fırsat kaçıyor olabilir:")
                print("     MAX_TOPLAM_ACIK_RISK_ORANI'nı yükseltmek yerine ISLEM_BASI_RISK_ORANI'nı")
                print("     düşürmek daha güvenlidir (aynı sayıda pozisyon, daha küçük her biri).")

    print("\n" + "=" * 74)
    print("SIRADAKİ ADIM")
    if len(df) < 30:
        print("  Örnek sayısı çok az. Bot çalışmaya devam etsin; 30-50 işlem birikmeden")
        print("  HİÇBİR parametreyi değiştirme - erken müdahale gürültüye uyum demektir.")
    elif alt is not None and alt > 0:
        print("  Kenar canlıda doğrulandı. Sıradaki: aynı ayarlarla daha uzun süre + çok küçük")
        print("  gerçek risk (bakiyenin %0.1'i) ile tek parite testi.")
    else:
        print("  Bekle ve ölç. Parametre değiştireceksen önce optimize_et.py ile uzun veride")
        print("  dene; canlı sonuca bakıp elle ayar yapmak aşırı uyumun en hızlı yoludur.")
    print("=" * 74)


if __name__ == "__main__":
    secim = sys.argv[1].lower() if len(sys.argv) > 1 else KAYNAK.lower()
    if secim.startswith("back"):
        kok = os.path.join(PROJE_KOKU, "backtest", "sonuclar")
        rapor(os.path.join(kok, "islem_gecmisi_backtest.csv"), os.path.join(kok, "sinyal_gunlugu_backtest.csv"))
    else:
        rapor(cs.HAFIZA_LOG_DOSYASI, os.path.join(PROJE_KOKU, "logs", "sinyal_gunlugu.csv"))