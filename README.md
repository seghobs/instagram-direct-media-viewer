# Instagram Direct Media Viewer - Node.js Version

Bu proje, Instagram Direct thread'lerindeki paylaşılan medyaları belirli tarihler için görüntülemek üzere tasarlanmış bir Node.js web uygulamasıdır.

## 🚀 Özellikler

- **Instagram Direct Media Fetching**: Belirli tarihlerdeki Direct paylaşımlarını getirme
- **Grup Yönetimi**: Birden fazla thread ID'si ile grup bazlı çalışma
- **Modern UI**: Tailwind CSS ile responsive ve modern arayüz
- **Admin Panel**: Token yönetimi için güvenli admin paneli
- **Rate Limiting**: Instagram API rate limit koruması
- **Error Handling**: Kapsamlı hata yönetimi ve kullanıcı bildirimleri

## 📋 Gereksinimler

- Node.js 16.0.0 veya üzeri
- npm veya yarn paket yöneticisi

## 🛠️ Kurulum

1. **Projeyi klonlayın:**
```bash
git clone <repository-url>
cd nodejsprojesi
```

2. **Bağımlılıkları yükleyin:**
```bash
npm install
```

3. **Gerekli dosyaları oluşturun:**
   - `token.json` - Instagram API headers (admin panel üzerinden oluşturulabilir)
   - `threads_id.json` - Thread ID'leri (zaten mevcut)

4. **Uygulamayı başlatın:**
```bash
# Development mode
npm run dev

# Production mode
npm start
```

5. **Tarayıcıda açın:**
   - Ana sayfa: http://localhost:3000
   - Admin panel: http://localhost:3000/admin

## 🔧 Konfigürasyon

### Environment Variables
- `PORT`: Uygulama portu (varsayılan: 3000)

### Token.json Format
```json
{
  "authorization": "Bearer IGT:2:...",
  "user-agent": "Instagram 361.0.0.46.88 Android (...)",
  "x-ig-app-id": "567067343352427",
  "x-ig-android-id": "android-xxxx",
  "x-ig-device-id": "xxxx",
  "x-ig-www-claim": "xxxx"
}
```

### Threads_id.json Format
```json
{
  "zirveyorum1": {
    "id": "340282366841710301281156982018321100464",
    "name": "Zirve Yorum 1 Grubu"
  },
  "begeni1": {
    "id": "340282366841710301281159538622628703126",
    "name": "Beğeni 1 Grubu"
  }
}
```

## 📱 Kullanım

1. **Ana Sayfa:**
   - Grup seçin
   - Tarih seçin
   - "Paylaşımları Getir" butonuna tıklayın

2. **Admin Panel:**
   - Şifre: `seho`
   - Curl komutundan header'ları çıkarın
   - Token.json dosyasını güncelleyin

3. **Sonuçlar:**
   - Paylaşılan medyaların listesi
   - Kullanıcı adlarını kopyalama
   - Instagram linklerine direkt erişim

## 🔒 Güvenlik

- Helmet.js ile güvenlik başlıkları
- Rate limiting koruması
- CORS yapılandırması
- Content Security Policy

## 🏗️ Proje Yapısı

```
nodejsprojesi/
├── app.js                 # Ana Express uygulaması
├── package.json           # Proje bağımlılıkları
├── views/                 # EJS template'leri
│   ├── index.ejs         # Ana sayfa
│   └── admin.ejs         # Admin panel
├── threads_id.json        # Thread ID'leri
├── token.json            # Instagram API headers (oluşturulacak)
└── README.md             # Bu dosya
```

## 📊 API Endpoints

- `GET /` - Ana sayfa
- `POST /api/fetch_media` - Instagram media fetch
- `GET /admin` - Admin panel
- `GET /api/admin/token-info` - Token bilgileri
- `POST /api/admin/update-token` - Token güncelleme
- `GET /api/health` - Health check
- `GET /api/test-instagram` - Instagram API test

## 🚨 Önemli Notlar

1. **Instagram API Limits**: Rate limiting'e dikkat edin
2. **Token Güvenliği**: token.json dosyasını güvenli tutun
3. **Headers**: Güncel Instagram mobile headers kullanın
4. **Timezone**: Varsayılan timezone Europe/Istanbul

## 🐛 Sorun Giderme

### Yaygın Hatalar:
- **HTTP 400**: Geçersiz headers, token.json'ı kontrol edin
- **HTTP 403**: Yetkilendirme hatası, Authorization header'ı kontrol edin
- **HTTP 429**: Rate limited, daha sonra tekrar deneyin

### Debug:
- Console loglarını kontrol edin
- `/api/health` endpoint'ini test edin
- `/api/test-instagram` ile API bağlantısını test edin

## 📈 Performans

- Compression middleware ile gzip sıkıştırma
- Axios ile HTTP request optimizasyonu
- Memory caching ile username resolution
- Async/await ile non-blocking I/O

## 🔄 Güncellemeler

- **v1.0.0**: İlk sürüm, temel özellikler
- Node.js 16+ desteği
- Modern ES6+ syntax
- Express.js 4.x

## 📞 Destek

Sorunlar için:
1. Console loglarını kontrol edin
2. README.md'yi okuyun
3. GitHub Issues'da arama yapın

## 📄 Lisans

MIT License - Detaylar için LICENSE dosyasına bakın.

---

**Not**: Bu uygulama Instagram'ın resmi API'si değildir ve Instagram'ın kullanım şartlarına uygun olarak kullanılmalıdır.
