# characters/performans_takipcisi.py
"""
Paper/canlı sonuçlardan GÜVENLİ öğrenme: parametrelere dokunmaz, sadece RİSK dağıtır.
  - Profil yeterince işlem biriktirdi ve ağırlıklı net R kötüyse -> risk x0.5
  - Seçici unutma: eski işlemlerin ağırlığı PERFORMANS_UNUTMA ile azalır.
  - Düşüş freni: bakiye tepeden düştükçe risk kademeli azalır.
"""
import os
from collections import defaultdict, deque

import pandas as pd

import config.settings as cs


class PerformansTakipcisi:
    def __init__(self):
        self.gecmis = defaultdict(lambda: deque(maxlen=cs.PERFORMANS_PENCERE))  # {profil: deque[r_net]}
        self.tepe_bakiye = None

    def csvden_yukle(self, yol=None):
        """Açılışta önceki oturumların net R geçmişini yükler."""
        yol = yol or cs.HAFIZA_LOG_DOSYASI
        if not os.path.exists(yol):
            return 0
        try:
            df = pd.read_csv(yol)
        except Exception:
            return 0
        if "r_net" not in df.columns or "profil" not in df.columns:
            return 0
        df = df[df["profil"].isin(cs.STRATEJI_PROFILLERI)].dropna(subset=["r_net"])
        for profil, r in zip(df["profil"], df["r_net"]):
            self.gecmis[profil].append(float(r))
        return len(df)

    def kaydet(self, profil, r_net):
        self.gecmis[profil].append(float(r_net))

    def agirlikli_r(self, profil):
        g = list(self.gecmis.get(profil, []))
        if not g:
            return None
        toplam, agirlik, w = 0.0, 0.0, 1.0
        for r in reversed(g):
            toplam += r * w
            agirlik += w
            w *= cs.PERFORMANS_UNUTMA
        return toplam / agirlik

    def performans_carpani(self, profil):
        if len(self.gecmis.get(profil, [])) < cs.PERFORMANS_MIN_ISLEM:
            return 1.0
        r = self.agirlikli_r(profil)
        if r < cs.PERFORMANS_KOTU_R:
            return 0.5
        if r > cs.PERFORMANS_IYI_R:
            return cs.PERFORMANS_IYI_CARPANI
        return 1.0

    def dusus_carpani(self, bakiye):
        if self.tepe_bakiye is None or bakiye > self.tepe_bakiye:
            self.tepe_bakiye = bakiye
        dusus = 1 - bakiye / self.tepe_bakiye if self.tepe_bakiye > 0 else 0.0
        for esik, carpan in cs.DUSUS_KADEMELERI:
            if dusus < esik:
                return carpan
        return cs.DUSUS_KADEMELERI[-1][1]

    def risk_orani(self, profil, bakiye):
        profil_carpani = cs.STRATEJI_PROFILLERI.get(profil, {}).get("risk_carpani", 1.0)
        return (cs.ISLEM_BASI_RISK_ORANI * profil_carpani
                * self.dusus_carpani(bakiye) * self.performans_carpani(profil))

    def ozet(self):
        satirlar = []
        for profil in cs.STRATEJI_PROFILLERI:
            g = self.gecmis.get(profil, [])
            r = self.agirlikli_r(profil)
            r_txt = f"{r:+.2f}R" if r is not None else "   -  "
            satirlar.append(f"{profil}: n={len(g):3d} ağırlıklı net R={r_txt} "
                            f"risk çarpanı x{self.performans_carpani(profil):.2f}")
        return satirlar
