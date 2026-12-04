# config/settings.py
"""
MARK X - sade sürüm. Tek strateji: günlük Donchian trend kırılımı (Mark VII'nin UZUN_1D'si).
Eski 1m/KLASIK, PORTFOY_MR ve ICT_SWEEP kodları kaldırıldı; ölçüm geçmişi aşağıda not olarak duruyor.

Geçmiş ölçümler (komisyon+kayma dahil net R):
  1m klasik (RSI/MACD/...)  : -0.22R  (maliyet, kenarı yiyor)
  15m / 1h / 4h kırılım      : ~0R
  PORTFOY_MR (Mark VIII)     : kazanç ~0.3R'de sıkışıyor, kayıp 1R -> negatif
  ICT süpürme 1h (Mark IX)   : 2636 işlem, -0.30R, bakiye -%86
  UZUN_1D (bu dosya)         : 2 yıl, ~73 işlem, ~+0.13R (istatistiksel olarak ZAYIF, uzun veriyle doğrula)
"""
import os

# --- ÇALIŞMA MODU ---
TEST_MODE = True   # True: gerçek veri + sanal bakiye (paper). Gerçek emir kodu YOK.

POPULER_PARITELER = [
    "btcusdt", "ethusdt", "solusdt", "bnbusdt", "adausdt",
    "xrpusdt", "dotusdt", "avaxusdt", "linkusdt", "dogeusdt",
]

# --- MALİYET MODELİ ---
TAKER_KOMISYON_ORANI = 0.0004     # %0.04 her bacakta
TAHMINI_SLIPPAGE_YUZDE = 0.0005   # %0.05 her bacakta, hep aleyhe

# --- STRATEJİ PROFİLLERİ ---
# Aynı paritede aynı anda TEK pozisyon. Listede önce gelen öncelikli.
# Yeni bir zaman dilimi denemek istersen buraya aktif=False bir profil ekle, önce
# backtest/optimize_et.py ile uzun veride ölç, sonra aç.
STRATEJI_PROFILLERI = {
    "UZUN_1D": dict(aktif=True, dakika=1440, donchian=20, ema=100, adx=20.0,
                    sl_atr=2.5, trailing_atr=4.0, risk_carpani=1.0, min_mum=110),
}
TREND_BTC_FILTRESI = True     # altcoin işlemi BTC trendine ters açılmaz
TREND_ATR_PERIYODU = 14
TREND_MAX_HEDEF_R = 10.0      # sadece emniyet tavanı, asıl çıkış iz süren stop
TREND_HTF_TAMPON = 400        # hafızada tutulan üst zaman dilimi mumu (EMA100 için bol)

# --- ÇIKIŞ KURALLARI ---
BASABAS_R = 1.5               # kâr +1.5R'ı görünce stop en az giriş+tampon'a çekilir (None = kapalı)
BREAKEVEN_TAMPON_YUZDE = 0.0012
LIKIDASYON_GUVENLIK_KATSAYISI = 0.8   # stop mesafesi <= (1/kaldıraç) x 0.8

# --- POZİSYON BÜYÜKLÜĞÜ / RİSK ---
# nihai risk = ISLEM_BASI_RISK_ORANI x profil.risk_carpani x düşüş freni x performans x rejim
#
# [MARK X] ELEME YERİNE PAYLAŞTIRMA. Eskiden işlem başı risk %0.5'ti ve aynı yön tavanı (%1.5)
# yüzünden 10 korele sinyalden sadece "en güçlü" 3'ü alınıyordu. 2 yıllık portföy testinde:
#   eski (3'ünü seç, %0.5)      : 57 işlem, -0.21R, bakiye -%4.4
#   yeni (hepsini al, %0.15)    : 73 işlem, +0.13R, bakiye +%1.6, maxDD %1.0
# "Kırılım gücü" ile seçmenin bir kanıtı yok; aynı toplam risk bütçesini tüm sinyallere
# bölmek tarafsız varsayılan. Aynı yön tavanı değişmedi: 10 x %0.15 = %1.5.
SANAL_BASLANGIC_BAKIYESI = 1000.0
ISLEM_BASI_RISK_ORANI = 0.0015         # stop olursa bakiyenin %0.15'i gider
MAX_TOPLAM_ACIK_RISK_ORANI = 0.03      # tüm açık stop riskleri toplamı <= %3
MAX_AYNI_YON_ACIK_RISK_ORANI = 0.015   # aynı yöndeki açık risk <= %1.5 (10 coin = tek BTC bahsi)
KORELASYON_MAX_YENI_GIRIS_BAR = 10     # bir mum kapanışında aynı yönde en fazla N yeni giriş (10 = sınır yok)
TREND_MAX_NET_MARUZIYET_ORANI = 1.5    # aynı yöndeki toplam notional <= bakiye x 1.5
MARJ_ORANI = 0.25                      # bir pozisyona ayrılan teminat = bakiye x 0.25
MAX_KALDIRAC = 5                       # notional / teminat bunu aşarsa pozisyon küçültülür

# Düşüş freni: (tepeden düşüş <, risk çarpanı)
DUSUS_KADEMELERI = [(0.15, 1.0), (1.00, 0.75)]

# Performans takipçisi (paper/canlı net R geçmişine göre risk ayarı, parametreye dokunmaz)
PERFORMANS_MIN_ISLEM = 50
PERFORMANS_PENCERE = 60
PERFORMANS_UNUTMA = 0.97
PERFORMANS_KOTU_R = -0.10    # ağırlıklı net R bunun altındaysa risk x0.5
PERFORMANS_IYI_R = 0.25
PERFORMANS_IYI_CARPANI = 1.0

# --- PİYASA REJİMİ (BTC 4h ADX) ---
REJIM_FILTRESI_AKTIF = True
REJIM_ZAMAN_DILIMI_DAKIKA = 240
REJIM_ADX_ESIGI = 20.0
REJIM_YATAY_RISK_CARPANI = 0.5    # yatayda risk yarıya (0 = hiç giriş yok)
REJIM_MIN_MUM = 60

# --- KAYIT / EKRAN ---
SINYAL_GUNLUGU_AKTIF = True
DEBUG_SEVIYESI = "SESSIZ"         # "TAM" -> her sinyal/eleme gerekçesi basılır
RAPOR_PERIYODU_SANIYE = 600

# --- DOSYA YOLLARI ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAFIZA_LOG_DOSYASI = os.path.join(BASE_DIR, "logs", "transaction_history.csv")
BOT_DURUM_DOSYASI = os.path.join(BASE_DIR, "logs", "bot_durumu.json")
SINYAL_GUNLUGU_DOSYASI = os.path.join(BASE_DIR, "logs", "sinyal_gunlugu.csv")
