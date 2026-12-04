# backtest/veri_indirici.py
"""
Offline backtest için Binance'ten geçmiş mum verisi indirir ve diske önbellekler:
backtest/veri_cache/<parite>_<aralık>.csv  (aralık: 1m / 15m / 1h / 4h / 1d)

Neden ayrı bir dosya (canlı botun network/socket_client.py'si yerine):
socket_client.py canlı akış + son 500 mumluk REST doldurma için tasarlandı,
tek seferde en fazla 1000 mum (Binance limiti) çekebiliyor. Backtest ise
aylarca veri istiyor (6 ay ~ 260.000 mum/parite) - bu, yüzlerce sayfalı bir
indirmeyi ve diske önbelleklemeyi (aynı aralığı tekrar tekrar indirmemeyi)
gerektiriyor. Mantığı farklı olduğu için ayrı bir modül.

Önbellek akıllı: bir aralık daha önce indirildiyse tekrar ağa gitmez; istenen
aralık önbellekten daha geniş/daha güncelse SADECE eksik parçayı indirip
önbelleğe ekler.
"""
import os
import time
import asyncio
import aiohttp
import pandas as pd

KLINES_URL = "https://api.binance.com/api/v3/klines"
MAX_LIMIT = 1000  # Binance'in tek istekte verdiği maksimum mum sayısı
BIR_DAKIKA_MS = 60_000
# [MARK V] 1m dışındaki aralıklar (uzun dönem doğrulama için 1h) - milisaniye adımları
ARALIK_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000,
             "1d": 86_400_000}
KOLONLAR = ["zaman", "acilis", "yuksek", "dusuk", "kapanis", "hacim"]


async def _sayfa_indir(session, parite, start_ms, end_ms, semaphore, interval="1m"):
    """Tek bir Binance klines isteği (en fazla MAX_LIMIT mum). Rate limit'te (429/418) bekleyip tekrar dener."""
    params = {"symbol": parite.upper(), "interval": interval, "startTime": start_ms,
              "endTime": end_ms, "limit": MAX_LIMIT}
    async with semaphore:
        for deneme in range(5):
            try:
                async with session.get(KLINES_URL, params=params, timeout=15) as resp:
                    if resp.status in (429, 418):
                        bekleme = 2 ** (deneme + 1)
                        print(f"  UYARI: {parite} için borsa rate limit uyguladı (HTTP {resp.status}), "
                              f"{bekleme}sn bekleniyor...")
                        await asyncio.sleep(bekleme)
                        continue
                    if resp.status != 200:
                        print(f"  UYARI: {parite} sayfası indirilemedi (HTTP {resp.status}).")
                        return []
                    data = await resp.json()
                    return [[int(m[0]), float(m[1]), float(m[2]), float(m[3]), float(m[4]), float(m[5])]
                            for m in data]
            except Exception as e:
                print(f"  UYARI: {parite} sayfası indirilirken hata: {e}, tekrar denenecek...")
                await asyncio.sleep(0)
        return []


async def _araligi_indir(session, parite, start_ms, end_ms, semaphore, interval="1m"):
    """start_ms - end_ms aralığını MAX_LIMIT'lik sayfalar halinde, sırayla indirir."""
    tum_mumlar = []
    cursor = start_ms
    adim = ARALIK_MS.get(interval, BIR_DAKIKA_MS)
    while cursor < end_ms:
        sayfa = await _sayfa_indir(session, parite, cursor, end_ms, semaphore, interval)
        if not sayfa:
            break
        tum_mumlar.extend(sayfa)
        son_zaman = sayfa[-1][0]
        if son_zaman <= cursor:
            break  # ilerleme yok, sonsuz döngüye girme
        cursor = son_zaman + adim
        if len(sayfa) < MAX_LIMIT:
            break  # eldeki verinin sonuna gelindi
    return tum_mumlar


def _cache_yolu(cache_dir, parite, interval="1m"):
    return os.path.join(cache_dir, f"{parite}_{interval}.csv")


def _cache_oku(cache_dir, parite, interval="1m"):
    yol = _cache_yolu(cache_dir, parite, interval)
    if not os.path.exists(yol):
        return None
    try:
        df = pd.read_csv(yol)
        return df if not df.empty else None
    except Exception:
        return None


def _cache_yaz(cache_dir, parite, df, interval="1m"):
    os.makedirs(cache_dir, exist_ok=True)
    df = df.drop_duplicates(subset=["zaman"]).sort_values("zaman").reset_index(drop=True)
    df.to_csv(_cache_yolu(cache_dir, parite, interval), index=False)
    return df


async def parite_verisini_hazirla(session, parite, gun_sayisi, cache_dir, semaphore, interval="1m"):
    """
    `parite` için son `gun_sayisi` günlük 1 dakikalık mumu garanti eder.
    Önbellekte tamamı varsa ağa hiç gitmez. Kısmen varsa sadece eksik kısmı
    (baştan ve/veya sondan) indirip önbelleği günceller.
    Dönüş: zaman artan sırada pandas DataFrame (KOLONLAR).
    """
    simdi_ms = int(time.time() * 1000)
    hedef_baslangic = simdi_ms - gun_sayisi * 24 * 60 * 60 * 1000

    adim = ARALIK_MS.get(interval, BIR_DAKIKA_MS)
    mevcut = _cache_oku(cache_dir, parite, interval)

    if mevcut is None:
        print(f"  {parite}: önbellek yok, {gun_sayisi} günlük veri sıfırdan indiriliyor...")
        yeni_mumlar = await _araligi_indir(session, parite, hedef_baslangic, simdi_ms, semaphore, interval)
        df = pd.DataFrame(yeni_mumlar, columns=KOLONLAR)
        if df.empty:
            print(f"  UYARI: {parite} için hiç veri inmedi, backtest bu pariteyi atlayacak.")
            return df
        df = _cache_yaz(cache_dir, parite, df, interval)
        print(f"  {parite}: {len(df)} mum indirildi.")
        return df[df["zaman"] >= hedef_baslangic].reset_index(drop=True)

    cache_baslangic = int(mevcut["zaman"].min())
    cache_bitis = int(mevcut["zaman"].max())
    parcalar = [mevcut]
    eksik_var = False

    if hedef_baslangic < cache_baslangic - adim:
        eksik_var = True
        print(f"  {parite}: önbellek istenen başlangıcı kapsamıyor, eksik geçmiş indiriliyor...")
        eski = await _araligi_indir(session, parite, hedef_baslangic, cache_baslangic, semaphore, interval)
        eski = [m for m in eski if m[0] < cache_baslangic]
        if eski:
            parcalar.append(pd.DataFrame(eski, columns=KOLONLAR))
        else:
            eksik_var = False  # parite bu tarihten önce borsada yokmuş, önbellek zaten en baştan başlıyor

    if simdi_ms - cache_bitis > adim * 5:
        eksik_var = True
        print(f"  {parite}: önbellek güncel değil, yeni mumlar indiriliyor...")
        yeni = await _araligi_indir(session, parite, cache_bitis + adim, simdi_ms, semaphore, interval)
        if yeni:
            parcalar.append(pd.DataFrame(yeni, columns=KOLONLAR))

    df = pd.concat(parcalar, ignore_index=True) if len(parcalar) > 1 else mevcut
    if eksik_var:
        df = _cache_yaz(cache_dir, parite, df, interval)
        print(f"  {parite}: önbellek güncellendi ({len(df)} mum).")
    else:
        print(f"  {parite}: önbellekten okundu ({len(df)} mum), ağa gidilmedi.")

    return df[df["zaman"] >= hedef_baslangic].reset_index(drop=True)


async def tum_pariteler_icin_hazirla(pariteler, gun_sayisi, cache_dir, max_es_zamanli=4, interval="1m"):
    """Tüm pariteler için veriyi paralel (ama sınırlı eş zamanlılıkla, borsaya nazik) hazırlar."""
    semaphore = asyncio.Semaphore(max_es_zamanli)
    async with aiohttp.ClientSession() as session:
        gorevler = [parite_verisini_hazirla(session, p, gun_sayisi, cache_dir, semaphore, interval) for p in pariteler]
        sonuclar = await asyncio.gather(*gorevler)
    return dict(zip(pariteler, sonuclar))