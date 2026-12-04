# execution/risk_manager.py
"""Risk / maliyet hesapları. Durum tutmaz; girdi alır, sonuç döner."""
import config.settings as cs

# Marj tavanı riski kırptığında sessizce kaybetmeyelim: sayılır ve backtest raporunda gösterilir.
BOYUT_KIRPMA = {"kirpilan": 0, "toplam": 0, "kayip_risk_orani": 0.0}


def slippage_uygula(yon, fiyat, taraf):
    """Dolum fiyatı her zaman ALEYHE sapar."""
    if (yon == "LONG" and taraf == "GIRIS") or (yon == "SHORT" and taraf == "CIKIS"):
        return fiyat * (1.0 + cs.TAHMINI_SLIPPAGE_YUZDE)
    return fiyat * (1.0 - cs.TAHMINI_SLIPPAGE_YUZDE)


def komisyon_hesapla(notional):
    return notional * cs.TAKER_KOMISYON_ORANI


def risk_bazli_boyut_hesapla(bakiye, fiyat, stop_mesafesi, risk_orani):
    """
    Stop'a gelinirse bakiyenin tam `risk_orani` kadarı kaybedilecek şekilde notional:
        notional = bakiye x risk_orani / (stop_mesafesi / fiyat)
    Teminat = bakiye x MARJ_ORANI; gereken kaldıraç MAX_KALDIRAC'ı aşarsa notional küçültülür
    (risk azalır, asla artmaz). Dönüş: (notional, kaldirac, marjin)
    """
    if fiyat <= 0 or stop_mesafesi <= 0 or bakiye <= 0:
        return 0.0, 1, 0.0
    istenen = bakiye * risk_orani / (stop_mesafesi / fiyat)
    notional = istenen
    marjin = bakiye * cs.MARJ_ORANI
    kaldirac = max(1, int(-(-notional // marjin)))  # yukarı yuvarla
    BOYUT_KIRPMA["toplam"] += 1
    if kaldirac > cs.MAX_KALDIRAC:
        kaldirac = cs.MAX_KALDIRAC
        notional = marjin * kaldirac
        BOYUT_KIRPMA["kirpilan"] += 1
        BOYUT_KIRPMA["kayip_risk_orani"] += 1.0 - notional / istenen
    return notional, kaldirac, marjin


def yonlu_maruziyet_asiliyor_mu(bakiye, pozisyonlar, parite, yon, yeni_notional):
    """Aynı yöndeki toplam notional (yeni dahil) bakiye x TREND_MAX_NET_MARUZIYET_ORANI'yı aşar mı?"""
    net = 0.0
    for p, poz in pozisyonlar.items():
        if p == parite or poz is None:
            continue
        net += poz["notional"] if poz["yon"] == "LONG" else -poz["notional"]
    net += yeni_notional if yon == "LONG" else -yeni_notional
    return abs(net) > bakiye * cs.TREND_MAX_NET_MARUZIYET_ORANI
