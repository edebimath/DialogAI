# DialogAI

Çağrı merkezi sesli ajanlarını sürükle-bırak bir canvas üzerinde tasarlayıp tarayıcıdan test etmek için kurum içi bir platform. Bir akış çizersiniz, sağdan açılan panelde aynı akışla yazarak ya da konuşarak bir çağrı yaparsınız ve çağrı boyunca sistemin ne yaptığını adım adım görürsünüz.

Varsayılan kurulum API anahtarı gerektirmez: LLM, konuşma tanıma ve seslendirme kendi makinenizde çalışır ([Ollama](https://ollama.com), Whisper, Piper). İsterseniz LLM olarak Google Gemini kullanılabilir.

## Neler yapabilir?

**Akış editörü**
- Canvas üzerinde kartları sürükleyip birbirine bağlayarak diyalog akışı kurulur; akış her değişiklikte otomatik kaydedilir ve hatalar kart üzerinde gösterilir.
- Kartlar: **Söylem** (sabit metin), **LLM Görevi**, **Bilgi Toplama**, **Akıllı Yönlendirici** (niyete göre dallanma), **Koşul** (değişkene göre kural tabanlı dallanma), **Bilgi Tabanı**, **HTTP Aracı** (dış servis çağrısı), **Temsilciye Aktar** (devir özetiyle) ve **Bitiş**.
- Hazır şablonlar: Fatura / Arıza kaydı, Bilgi tabanlı SSS hattı, Kargo takip hattı, Randevu hattı.
- Akışı yayınlayınca değişmez bir sürüm (v1, v2…) oluşur; eski sürümler taslağa geri yüklenebilir.
- Konuşma tanıma, seslendirme ve sıra alma ayarları ajan bazında "Ses & Model" panelinden yapılır.

**Test paneli**
- **Yazılı**, **sesli** (tarayıcı mikrofonu, WebRTC) ve **simüle** çağrı modları.
- Çağrı sırasında canvas'ta aktif kart canlı vurgulanır; zaman çizelgesinde konuşmalar, geçilen kartlar, çağrılan fonksiyonlar, toplanan değişkenler, HTTP istekleri, bilgi tabanı aramaları ve gecikme ölçümleri görünür.
- Geçmiş çağrılar (sesli olanların kaydıyla birlikte) yeniden izlenebilir.

**Bilgi tabanı**
- Doküman (PDF, DOCX, TXT, MD) yükleme ve elle soru-cevap girme; dokümanın parçaları görüntülenip düzeltilebilir.
- Anlamsal arama (pgvector). Girdilere ekrandan tanımladığınız **etiketler** verilebilir; böylece bir girdi yalnızca belirli arayanlara (ör. mevcut müşteri) gösterilir.

**Senaryo testleri**
- Bir LLM, verdiğiniz kişilik ve amaçla arayan rolüne girip ajanla konuşur; bir LLM hakem sonucu başarı kriterine göre değerlendirir. Tüm senaryolar tek seferde koşulabilir.

**Yönetim**
- Kullanıcı yönetimi ve roller: yönetici, editör, izleyici.

## Mimari

```
Tarayıcı (React) ──► nginx / Vite ──► API (FastAPI) ──► PostgreSQL + pgvector
                                          │
                                          ├──► Ollama (LLM, gömme modeli)
                                          └──► Pipecat boru hattı: Whisper (STT) · Piper (TTS) · WebRTC
```

- Canvas'taki akış bir JSON şemasıdır; çalışma anında [Pipecat Flows](https://github.com/pipecat-ai/pipecat) düğümlerine derlenir.
- Çağrının her adımı bir "olay" olarak kaydedilir; test paneli bu olayları canlı gösterir.

Kullanılan başlıca teknolojiler: Python 3.12, FastAPI, SQLAlchemy, Alembic, Pipecat 1.12; React 19, TypeScript, Vite, Tailwind, React Flow.

## Gereksinimler

- Python 3.12
- Node.js 22 veya üzeri
- PostgreSQL 17 + [pgvector](https://github.com/pgvector/pgvector) eklentisi
- [Ollama](https://ollama.com) — `ollama pull qwen3:8b` ve `ollama pull bge-m3`
- Sesli çağrı için önerilen: 8 GB belleğe sahip bir NVIDIA ekran kartı (Whisper ve LLM birlikte ~7.6 GB kullanır). Kart yoksa `WHISPER_DEVICE=cpu` ile çalışır, ancak belirgin şekilde yavaştır.

## Kurulum

**1. Veritabanı.** Süper kullanıcıyla bir rol, iki veritabanı ve pgvector eklentisini oluşturun:

```sql
CREATE ROLE dialogai LOGIN PASSWORD 'SIFRENIZ';
CREATE DATABASE dialogai OWNER dialogai;
CREATE DATABASE dialogai_test OWNER dialogai;   -- yalnızca testler için
\c dialogai
CREATE EXTENSION vector;
\c dialogai_test
CREATE EXTENSION vector;
```

pgvector'u kolayca kurmanın yolu, yalnızca veritabanını Docker ile çalıştırmaktır: `docker run -d --name dialogai-db -p 5432:5432 -e POSTGRES_PASSWORD=SIFRENIZ pgvector/pgvector:pg17`. Linux'ta `postgresql-17-pgvector` paketi de vardır.

**2. Ayarlar.** `.env.example` dosyasını `.env` olarak kopyalayıp doldurun (veritabanı adresi, `JWT_SECRET`). Seçenekler aşağıda.

**3. Backend.**

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install uv
cd backend
uv pip install -r pyproject.toml --extra dev
```

**4. Arayüz.**

```bash
cd frontend
npm install
```

## Çalıştırma

İki ayrı terminalde:

```bash
# API — http://127.0.0.1:8000  (veritabanı migration'larını açılışta kendisi uygular)
cd backend
python -m uvicorn app.main:app --port 8000

# Arayüz — http://localhost:5173
cd frontend
npm run dev
```

Tarayıcıda `http://localhost:5173` adresini açın. İlk açılışta bir yönetici hesabı oluşturulur: `admin@dialogai.local` / `admin123`. Giriş yaptıktan sonra Kullanıcılar sayfasından şifreyi değiştirin.

Notlar:
- API'yi `--reload` ile çalıştırmayın: sesli çağrılardan sonra Windows'ta takılıyor. Backend'de değişiklik yapınca API'yi yeniden başlatın.
- Sesli test için tarayıcıya mikrofon izni verin. Çağrı kayıtları `data/recordings/` altına yazılır.
- Whisper ve Piper modelleri ilk sesli çağrıda (ya da API açılışında) indirilir.

## Yapılandırma

Ayarlar `.env` dosyasından (ya da ortam değişkenlerinden) okunur; tam liste [backend/app/core/config.py](backend/app/core/config.py) içindedir.

| Değişken | Açıklama |
|---|---|
| `DATABASE_URL` | PostgreSQL bağlantısı (`postgresql+asyncpg://…`) |
| `JWT_SECRET` | Oturum imzalama anahtarı; en az 32 karakter, rastgele |
| `OLLAMA_URL` | Ollama adresi (varsayılan `http://127.0.0.1:11434`) |
| `WHISPER_DEVICE` | `cuda` (varsayılan) ya da `cpu` |
| `GOOGLE_API_KEY` | Gemini'yi LLM olarak kullanmak için (isteğe bağlı) |
| `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` | İlk yönetici hesabı |
| `DATA_DIR` | Yüklenen dosyalar ve çağrı kayıtları klasörü |
| `HTTP_TOOL_ALLOWED_HOSTS` | HTTP Aracı'nın çağırabileceği sunucular (boşsa, engellenenler dışında hepsi) |
| `SECRET_<AD>` | HTTP Aracı gizli değerleri; kartta `{{ secret.ad }}` olarak kullanılır |
| `APP_ENV` | `production` iken güvenli olmayan ayarlarla başlamaz (aşağıya bakın) |

## Üretim ve güvenlik

`APP_ENV=production` olduğunda:
- API varsayılan ya da kısa `JWT_SECRET`, varsayılan yönetici şifresi veya varsayılan veritabanı şifresiyle **başlamaz**;
- API belgeleri (`/docs`) ve şablonların kullandığı demo servisleri kapalıdır (`DEMO_API=true` ile açılır).

Diğer önlemler:
- Hatalı girişlerde geçici kilit; şifre değişince eski oturumlar geçersiz olur.
- HTTP Aracı, bulut metadata adresi, link-local adresler ve sistemin kendi veritabanı/Ollama uç noktalarına istek atamaz; yönlendirmeleri izlemez, cevabı sınırlar. Sunucu listesi `HTTP_TOOL_ALLOWED_HOSTS` ile daraltılabilir.
- API anahtarları akışa yazılmaz: sunucuda `SECRET_CRM_TOKEN` gibi tanımlanır, kartta `{{ secret.crm_token }}` yazılır. Değer kayıtlarda maskelenir.
- Yüklemeler boyut ve tür açısından denetlenir; nginx güvenlik başlıklarını ve içerik güvenlik politikasını ekler.
- Oturum anahtarı tarayıcıda `localStorage`'da tutulur; güvenilmeyen bir alan adında çalıştırmayın.

## Docker ile kurulum

Altı servis: PostgreSQL + pgvector, Ollama (ilk açılışta modeller otomatik indirilir), API, nginx arkasında arayüz ve sesli çağrılar için bir TURN sunucusu (coturn). Linux'ta Docker Engine, Windows ve macOS'ta Docker Desktop ile çalışır; Docker Compose v2.24 veya üzeri gerekir.

```bash
cd deploy
cp .env.example .env                 # veritabanı şifresi, JWT anahtarı, yönetici şifresi, TURN anahtarı
cp secrets.env.example secrets.env   # isteğe bağlı: HTTP Aracı gizli değerleri
docker compose up -d --build                                                   # CPU
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build   # NVIDIA GPU
```

Arayüz `http://<sunucu>:8080` adresinde açılır. İlk açılış modelleri indirdiği için uzun sürer (qwen3:8b yaklaşık 5 GB, Whisper yaklaşık 1.6 GB); modeller volume'larda kalır ve sonraki açılışlar internetsiz de çalışır.

- **Windows:** Docker Desktop, WSL 2 üzerinde çalışır. Bunun için BIOS'ta sanallaştırma (AMD'de SVM, Intel'de VT-x) açık olmalı; ardından `wsl --install` ve Docker Desktop kurulur. GPU eklentisi WSL 2 üzerinden NVIDIA ekran kartını kullanır.
- **GPU:** Linux'ta NVIDIA sürücüsü ve NVIDIA Container Toolkit, Windows'ta güncel NVIDIA sürücüsü gerekir. GPU'suz kurulumda yanıtlar belirgin şekilde yavaştır. Varsayılanlar 8 GB ekran kartına göredir (`OLLAMA_CONTEXT_LENGTH=4096`); daha büyük kartlarda bu değeri artırabilirsiniz. Kurulumdan (ve ekran kartı sürücüsü güncellendikten) sonraki ilk açılışta GPU kodu bu karta göre derlenir: API açıldıktan sonra 1–2 dakika bekleyin, sonuç saklandığı için tekrarlanmaz.
- **Sesli çağrı:** ses, tarayıcıdan TURN sunucusu (`TURN_PORT`, varsayılan 3478, UDP ve TCP) üzerinden API'ye gider; bu port tarayıcının açtığı adreste erişilebilir olmalıdır (güvenlik duvarında açın). Arayüzü aynı makinede `localhost` ile açıyorsanız `TURN_HOST`'a makinenin yerel ağ IP'sini yazın. TURN yalnızca Docker ağındaki API'ye aktarır; giriş yapmış kullanıcılara kısa ömürlü şifre verilir.
- **Başka makinelerden sesli çağrı:** tarayıcılar mikrofona yalnızca https üzerinde (veya `localhost`'ta) izin verir. `docker-compose.https.yml` eklentisini kullanın ve `deploy/certs/` altına bir TLS sertifikası koyun ([deploy/certs/README.md](deploy/certs/README.md)); arayüz `https://<sunucu>:8443` olur. Yazılı test ve simülasyonlar bu eklenti olmadan da her yerden çalışır.
- **Demo servisleri** (Kargo, Randevu ve SSS şablonlarının çağırdığı sahte servisler) `DEMO_API=true` ile açılır; gerçek kullanımda kapatın.
- **Alt ağ:** Docker ağı `172.30.111.0/24` kullanır (TURN yalnızca bu ağa aktarır). Sunucudaki bir ağla çakışırsa `docker-compose.yml` içinde iki yerde birlikte değiştirin.
- **Yedekleme:** `db-data` (veritabanı) ve `app-data` (yüklenen dosyalar, kayıtlar) volume'ları.
- API tek süreç olarak çalışır (canlı çağrılar ve kuyruklar bellektedir); birden fazla API konteyneri çalıştırmayın.

## Testler

```bash
# Birim ve API testleri (TEST_DATABASE_URL gerekir; tablolar her çalıştırmada sıfırlanır)
cd backend
python -m pytest

# Tarayıcı testleri: API, arayüz ve Ollama açıkken
cd frontend
playwright install chromium     # bir kereye mahsus
python e2e/ui_smoke.py          # yazılı çağrı
python e2e/voice_ui_smoke.py    # sahte mikrofonla sesli çağrı
python e2e/kb_ui_smoke.py       # bilgi tabanı ve etiketler
python e2e/scenarios_ui_smoke.py
python e2e/tools_ui_smoke.py    # HTTP Aracı ve Temsilciye Aktar
```

`backend/scripts/` altında çalışan bir API'ye karşı uçtan uca denemeler (yazılı çağrı, WebRTC sesli çağrı, bilgi tabanı, senaryo koşusu) bulunur.

## Proje yapısı

```
backend/app/api/         REST uçları ve test oturumu WebSocket'i
backend/app/flows/       akış şeması, doğrulayıcı, derleyici, şablonlar, HTTP Aracı
backend/app/runtime/     çağrı oturumu (Pipecat boru hattı), sağlayıcılar, ses servisleri
backend/app/trace/       çağrı olayları ve gözlemci
backend/app/kb/          bilgi tabanı: ayrıştırma, gömme, indeksleme, arama, etiketler
backend/app/simulation/  simüle arayan, LLM hakem, senaryo koşuları
backend/app/db/          modeller ve veritabanı bağlantısı
backend/migrations/      Alembic migration'ları
frontend/src/editor/     canvas, kart kataloğu, düzenleme panelleri
frontend/src/test/       sağdan açılan test paneli
frontend/src/knowledge/  bilgi tabanı ekranları
deploy/                  Docker Compose dosyaları
```

Akış şeması iki yerde tanımlıdır ve birlikte değişmelidir: `backend/app/flows/schema.py` ve `frontend/src/lib/types.ts`.

## Kullanım amacı ve lisans notları

DialogAI ticari bir ürün değil; sesli ajan akışlarının nasıl tasarlanıp test edilebileceğini gösteren bir **açık kaynak örnek projedir**. Kişisel, eğitim ve araştırma amaçlı olarak serbestçe inceleyebilir, çalıştırabilir ve geliştirebilirsiniz.

Üçüncü taraf bileşenlerin kendi lisansları geçerlidir; bunlar depoda bulunmaz, kurulumda ayrıca indirilir:
- **Varsayılan Türkçe ses** (`tr_TR-dfki-medium`) CC BY-NC-SA lisanslıdır: yalnızca ticari olmayan kullanıma izin verir. Projeyi ticari bir ortamda kullanacaksanız bu sesi, kullanım hakkı uygun bir sesle değiştirmeniz gerekir.
- **Piper TTS** GPL-3.0 lisanslıdır.
- Whisper modelleri, Qwen3 ve bge-m3 kendi lisanslarıyla gelir; kullanmadan önce kendi koşullarına bakın.

Docker kurulumu her değişiklikte GitHub Actions'ta derlenip denenir (`.github/workflows/docker.yml`: yazılı çağrı, bilgi tabanı ve TURN üzerinden sesli çağrı). Farklı makinelerde sorun çıkarsa lütfen bildirin.
