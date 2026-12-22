# Açık Not Havuzu — Üniversite Ders Notu & Kaynak Dayanışma Platformu

**Topluma Hizmet Uygulamaları** dersi kapsamında geliştirilmiş; Selçuk Üniversitesi'nin tüm 24 fakültesi ve eklenen diğer üniversitelerin öğrencilerinin e-posta veya telefon numarası paylaşmadan hızlı hesap açıp `@kullaniciadi` anonimliğiyle ders notu paylaşabildiği, tam sayfa PDF olarak inceleyebildiği, indirebildiği, puanlayabildiği ve eksik notlar için istek açabildiği ücretsiz, reklamsız ve açık kaynaklı akademik dayanışma platformudur.

- **Canlı Web Adresi:** https://dersnotu.onrender.com/

---

## Temel Özellikler

- **E-posta / Telefon Gerektirmeyen Hesap, Gizli Soru Kurtarma ve `@kullaniciadi` Anonimliği:** Öğrenciler yalnızca temel bilgilerle hızlıca hesap açar ve şifre unutma durumunda e-posta gerektirmeyen **gizli soru ile şifre sıfırlama (`/sifre-sifirla`)** akışını kullanabilir. Ad-soyad yalnızca kullanıcının kendi profilinde (`/profil`) ve yetkili yönetim panelinde görünür; yorumlarda, not isteklerinde, liderlik tablosunda, rozet sayfasında ve API yanıtlarında yalnızca `@kullaniciadi` gösterilir.
- **Sayfa Yenilemesiz (AJAX) Canlı Filtreleme & Kart / Liste Görünümü:** Üniversite, fakülte, bölüm, sınıf, sınav türü, arama ve sıralama filtreleri sayfa yenilenmeden anlık çalışır. Kullanıcılar 4'lü kart görünümü ve kompakt liste görünümü arasında geçiş yapabilir, kart/liste üzerinden notları hızlıca kaydedip kaydetme sayısını görebilir.
- **Kredi Tabanlı Paylaş-İndir Dayanışma Ekonomisi:** İlk ders notunu yükleyen öğrenciye anında geçici **+5 indirme hakkı** açılır; onaylanan her not **+5 hak**, ilk 5 farklı not değerlendirmesi ise **1'er hak** kazandırır. Daha önce açılan ve kendi paylaşılan notlar ücretsizdir.
- **Yalnızca PDF Standardı + Çoklu PDF (20 Dosyaya Kadar, Maks. 25 MB) & Toplu ZIP İndirme:** Platformda yalnızca `.pdf` belgeleri kabul edilir ve depolanır. Öğrenciler tek seferde **en fazla 20 PDF** (toplam maks. **25 MB**) yükleyebilir; çoklu PDF paketleri tek tıkla **ZIP arşivi** veya tekil dosya olarak indirilebilir.
- **Sitede Tam PDF Okuyucu (PDF.js) & İlk Sayfa Küçük Resmi:** Kartlarda ilk sayfa önizlemesi ve sayfa sayısı görünür; detay sayfasında ve önizleme modalında tüm sayfalar kaydırılabilir PDF okuyucuyla incelenir.
- **Çoklu Üniversite / Fakülte / Bölüm Kataloğu & Topluluk Ders Önerileri:** Selçuk Üniversitesi'nin tüm **24 fakültesi** ve Teknoloji Fakültesi **Bologna müfredatı** yerleşik olarak gelir; yönetici panelinden yeni üniversite, fakülte ve bölümler eklenebilir, öğrenciler müfredata yeni ders önerebilir.
- **Ayrılmış Kullanıcı Sayfaları:**
  - **Profilim (`/profil`):** Öğrenci kartı, bilgi güncelleme, **Hesap Bilgileri** (mevcut şifre doğrulamalı kullanıcı adı & şifre değiştirme), paylaşılan notlar ve kredi geçmişi.
  - **Rozetlerim (`/rozetlerim`):** **15 zorluk seviyeli rozet**, toplam rozet puanı özeti, kazanılan rozetler ve tüm rozet hedefleri için ilerleme çubukları.
  - **Kaydedilen Notlarım (`/kaydedilen-notlar`):** Favori notların ayrı listesi ve anlık kaldırma.
  - **Sınav Takvimi & Bildirimler (`/takvim`):** Yaklaşan sınavlar, eşleşen not önerileri ve otomatik bildirimler.
  - **Liderlik Tablosu (`/liderlik`):** **Rozet puanı tabanlı** öğrenci, fakülte ve üniversite katkı sıralaması.
- **Not İstek Panosu (`/not-istekleri`):** Eksik notlar için istek açma, *"Ben de Arıyorum"* oylaması ve doğrudan isteğe bağlı not yükleme (onaylandığında istek otomatik karşılandı işaretlenir).
- **Uygunsuz İçerik & Rezerve Kullanıcı Adı Filtresi:** Türkçe karakter, leetspeak, harf tekrarı ve harf-harf ayırma atlatmalarını yakalayan otomatik filtre (`content_filter.py`) kayıt, profil güncelleme, kullanıcı adı değiştirme, yorum, not isteği, not yükleme ve ders önerme akışlarında çalışır; `admin`, `moderator`, `yonetici` gibi rezerve adlar engellenir.
- **Süper Yönetici & Alt Moderatör Paneli (`/admin`):**
  - Fakülte / bölüm kapsamlı gönüllü alt moderatör atama,
  - PDF içeriğinin tamamını indirmeden sitede inceleyip onaylama/reddetme (ilk onaylanmamış not reddedildiğinde geçici +5 hak geri alınır),
  - Not bilgilerini düzenleme, şikayetleri inceleyip temizleme, yorum/istek/ders/katalog ve üye kredi yönetimi,
  - CSRF ve brute-force giriş koruması.
- **SHA-256 Mükerrer Dosya Engeli:** Aynı PDF belgesinin veya paketin sisteme tekrar tekrar yüklenmesini önler.
- **Aydınlık & Karanlık Tema:** Tercihi tarayıcıda saklayan gece çalışma dostu karanlık mod.

---

## Yerel Kurulum ve Çalıştırma

```bash
# 1. Sanal ortam oluşturun ve paketleri yükleyin
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt

# 2. İsteğe bağlı çevre değişkenlerini ayarlayın (.env.example referans alınabilir)
# Varsayılan yerel admin şifresi: selfsite (ADMIN_PASSWORD ile değiştirilebilir)

# 3. Veritabanını ve mevcut PDF meta verilerini hazırlayın
python init_db.py

# 4. Uygulamayı başlatın
python app.py
```

Tarayıcıda `http://127.0.0.1:5000` adresini açabilirsiniz.

### Testleri Çalıştırma

```bash
pytest -v
```

---

## Ücretsiz ve Kalıcı Canlıya Alma Rehberi (Render + Supabase)

Render'ın ücretsiz web servisinde yerel disk geçici olduğu için canlı ortamda yüklenen PDF'lerin ve veritabanının silinmemesi adına **Supabase (Ücretsiz PostgreSQL + Storage)** kullanılması önerilir:

1. **Supabase Projesi Oluşturma (`supabase.com`):**
   - Yeni bir ücretsiz proje oluşturun.
   - **Project Settings → Database → Connection string (URI / Transaction Pooler)** bağlantısını kopyalayın (`DATABASE_URL`).
   - **Storage → New Bucket** ile `notes` adında **Private** bir kova (bucket) oluşturun.
   - **Project Settings → API** bölümünden `Project URL` (`SUPABASE_URL`) ve `service_role` anahtarını (`SUPABASE_SERVICE_KEY`) alın.
2. **Render Web Servisi (`render.com`):**
   - GitHub reposunu bağlayın (`render.yaml` ayarları otomatik tanınır).
   - **Environment Variables** altına şu değerleri ekleyin:
     - `SECRET_KEY`: Rastgele güçlü bir anahtar
     - `ADMIN_PASSWORD`: Güçlü yönetici şifreniz
     - `DATABASE_URL`: Supabase PostgreSQL bağlantı adresiniz
     - `SUPABASE_URL`: `https://<proje-id>.supabase.co`
     - `SUPABASE_SERVICE_KEY`: Supabase `service_role` anahtarı
     - `SUPABASE_BUCKET`: `notes`
   - Deploy tamamlandığında `init_db.py` tabloları otomatik oluşturur ve hem veritabanı hem de yüklenen tüm PDF'ler kalıcı olarak saklanır.
   - Sağlık kontrolü ve Render/cronjob uyandırma istekleri için hafif `/health` uç noktası kullanılabilir.

---

## Proje Ekibi

- **Mert Bönceoğlu** — `233311006`
- **Serdar Özen** — `233311026`
- **Ayşe Ennur Pekdemir** — `233311035`
- **Taha Kazım Gölbaşı** — `233311032`
- **Betül Avcı** — `233311044`
