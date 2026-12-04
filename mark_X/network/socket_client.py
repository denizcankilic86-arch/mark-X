# network/socket_client.py
"""
Binance veri istasyonu:
  - websocket (tek combined stream): 10 paritenin anlık fiyatı -> stop kontrolü için
  - REST: kapanmış üst zaman dilimi mumları (1d, 4h) -> strateji kararı için
"""
import asyncio
import json
import time

import aiohttp

KLINES_URL = "https://api.binance.com/api/v3/klines"


class BinanceWebSocketClient:
    def __init__(self, pariteler):
        self.pariteler = list(pariteler)
        akislar = "/".join(f"{p}@miniTicker" for p in self.pariteler)
        self.socket_url = f"wss://stream.binance.com:9443/stream?streams={akislar}"
        self.is_running = False
        self.is_connected = False
        self.latest_prices = {p: 0.0 for p in self.pariteler}
        self.son_mesaj_zamani = 0.0
        self.reconnect_sayisi = 0

    def kopma_sayisini_al_ve_sifirla(self):
        n, self.reconnect_sayisi = self.reconnect_sayisi, 0
        return n

    async def ust_zaman_dilimi_mumlarini_indir(self, interval="1d", limit=400):
        """Sadece KAPANMIŞ mumları döner: {parite: [[zaman,o,h,l,c,v], ...]}"""
        sonuc = {}
        simdi_ms = int(time.time() * 1000)

        async def tek(session, parite):
            params = {"symbol": parite.upper(), "interval": interval, "limit": limit}
            try:
                async with session.get(KLINES_URL, params=params, timeout=10) as resp:
                    if resp.status != 200:
                        print(f"UYARI: {parite} {interval} mumları indirilemedi (HTTP {resp.status}).")
                        return
                    raw = await resp.json()
                    sonuc[parite] = [[int(m[0]), float(m[1]), float(m[2]), float(m[3]), float(m[4]), float(m[5])]
                                     for m in raw if int(m[6]) < simdi_ms]
                    if sonuc[parite] and not self.latest_prices.get(parite):
                        self.latest_prices[parite] = float(raw[-1][4])
            except Exception as e:
                print(f"UYARI: {parite} {interval} mumları indirilirken hata: {e}")

        try:
            async with aiohttp.ClientSession() as session:
                await asyncio.gather(*[tek(session, p) for p in self.pariteler])
        except Exception as e:
            print(f"UYARI: mumlar indirilemedi: {e}")
        return sonuc

    async def baglan_ve_dinle(self):
        """Kopunca kademeli beklemeyle (5-10-20-40-60sn) yeniden bağlanır."""
        import websockets
        self.is_running = True
        bekleme = 5
        while self.is_running:
            try:
                async with websockets.connect(self.socket_url, ping_interval=20, ping_timeout=20) as ws:
                    self.is_connected = True
                    bekleme = 5
                    while self.is_running:
                        paket = json.loads(await ws.recv())
                        data = paket.get("data", {})
                        parite = paket.get("stream", "").split("@")[0]
                        if parite in self.latest_prices and "c" in data:
                            self.latest_prices[parite] = float(data["c"])
                            self.son_mesaj_zamani = time.time()
            except Exception as e:
                self.is_connected = False
                self.reconnect_sayisi += 1
                print(f"UYARI: websocket koptu ({e}). {bekleme}sn sonra yeniden denenecek.")
                await asyncio.sleep(bekleme)
                bekleme = min(bekleme * 2, 60)

    def durdur(self):
        self.is_running = False
