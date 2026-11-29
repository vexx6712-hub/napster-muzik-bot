# 🎧 Napster Müzik Botu

Telegram üzerinden şarkı arayıp ilk 5 sonuçtan seçerek yüksek kalitede MP3 indirebilen, kuyruk yönetimli ve çoklu proxy havuzu destekli açık kaynak müzik botu.

## ✨ Özellikler
- 🔍 **İlk 5 Sonuç Seçimi (`/ara`):** Butonlu sonuç listesi ile doğru versiyonu tek tıkla seç
- ▶️ **Anında İndirme (`/play`, `/indir`):** `yt-dlp` + `ffmpeg` / `ffprobe` ile gerçek sanatçı, başlık, süre ve kapak görseli meta verisi
- 📋 **Kuyruk & Oynatma Kontrolleri:** `/kuyruk`, `/sonraki`, `/onceki`, `/durdur`, `/devam`, `/ses`, `/temizle`
- 🛡️ **Gelişmiş Proxy Havuzu (`ProxyManager`):** `HTTP`, `HTTPS`, `SOCKS4`, `SOCKS5`, `SOCKS5H` desteği, gecikme bazlı sağlık testi, circuit-breaker failover ve kimlik bilgisi maskeleme
- 👑 **Yönetici Paneli (`/panel`, `/durum`, `/temizlik`):** Canlı proxy havuzu testi ve otomatik önbellek temizleyici

## 🚀 Hızlı Kurulum
> Sistemde `ffmpeg` ve `ffprobe` kurulu olmalıdır.

```bash
git clone https://github.com/vexx6712-hub/napster-muzik-bot.git
cd napster-muzik-bot
pip install -r requirements.txt
cp .env.example .env
# .env içine BOT_TOKEN, OWNER_ID ve isteğe bağlı NAPSTER_PROXY_LIST girin
python main.py
```

## 📄 Lisans
MIT License — [LICENSE](./LICENSE)
