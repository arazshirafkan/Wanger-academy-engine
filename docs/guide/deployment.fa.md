# نصب، استقرار و بازیابی

[English](deployment.md)

## رایانهٔ شخصی

فایل‌های `start-windows.bat` و `start.sh` پوشهٔ `.venv` را می‌سازند، برنامهٔ وب را نصب و اجرا می‌کنند. سرور فقط روی `127.0.0.1` گوش می‌دهد و دستگاه‌های دیگر به آن دسترسی ندارند. داده‌ها در پوشهٔ `data/` داخل پوشهٔ پروژه می‌مانند: پایگاه دادهٔ `wanger_academy.db`، پایگاه‌های همراه با پسوند `.sqlite3` و پوشهٔ رسانهٔ `wanger_academy.db.files`.

## سرور خصوصی

~~~bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[web,security]"
export WANGER_SECRETS_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
export WANGER_ALLOW_REMOTE=1
export WANGER_SETUP_CODE='choose-a-long-code'
export WANGER_PUBLIC_ORIGIN=https://studio.example.com
wanger-academy --database /srv/wanger/wanger.db web --host 0.0.0.0 --port 8765
~~~

صفحهٔ اول پیش از ساخت حساب مالک، `WANGER_SETUP_CODE` را می‌پرسد تا فرد غریبه نتواند مالک سرور تازه شود. اگر این متغیر تنظیم نشده باشد، یک کد تصادفی در خروجی سرور چاپ می‌شود.

`WANGER_SECRETS_KEY` را فقط یک بار بسازید و در محل امن نگه دارید. اگر آن را گم کنید، کلیدهای API و توکن‌های اتصال حساب‌های ذخیره‌شده خوانده نمی‌شوند. برنامه را پشت reverse proxy با TLS قرار دهید، سقف بارگذاری را متناسب با اندازهٔ رسانه تنظیم کنید و دسترسی مستقیم به درگاه ۸۷۶۵ را ببندید. فقط **یک پردازهٔ برنامه** اجرا کنید؛ صف کارها و SQLite برای یک میزبان طراحی شده‌اند.

برای اجرای Worker جداگانه، پردازهٔ وب را با `--no-worker` اجرا و سپس دستور `wanger-academy --database … infra worker` را در پردازه‌ای دیگر اجرا کنید. این Worker فقط ویدیو رندر می‌کند؛ انتشار زمان‌بندی‌شده داخل پردازهٔ وب اجرا می‌شود. بنابراین اگر نصب شما انتشار انجام می‌دهد، از `--no-worker` استفاده نکنید.

## تنظیم‌ها

| متغیر | کاربرد |
|---|---|
| `WANGER_SECRETS_KEY` | کلید Fernet برای کلیدهای API و توکن‌های ذخیره‌شده؛ اگر تنظیم نشود از جاکلیدی سیستم استفاده می‌شود. |
| `WANGER_ALLOW_REMOTE` و `WANGER_PUBLIC_ORIGIN` | هر دو برای گوش‌دادن خارج از loopback لازم‌اند. |
| `WANGER_ALLOW_SIGNUP=1` | اجازهٔ ساخت حساب برای بازدیدکنندگان؛ پیش‌فرض خاموش است. |
| `WANGER_DEFAULT_PLAN` | پلن فضای کاری تازه: `free`، `student`، `professional`، `studio` یا `enterprise`. |
| `WANGER_FILE_STORAGE_ROOT` و `WANGER_FILE_ENCRYPTION_KEY` | محل ذخیرهٔ رسانه و کلید اختیاری رمزگذاری رسانه در حالت سکون. |
| `WANGER_AI_DEFAULT_PROVIDER`، `WANGER_AI_DEFAULT_MODEL` و `WANGER_AI_BASE_URL` | ارائه‌دهندهٔ پیش‌فرض هوش مصنوعی که مدیر نصب تعیین می‌کند. |
| `WANGER_GEMINI_API_KEY`، `WANGER_OPENAI_API_KEY` و `WANGER_AI_API_KEY` | کلیدهای مدیر؛ به مرورگر فرستاده نمی‌شوند. |
| `WANGER_ALLOW_LOCAL_AI=1` | اجازه به کاربران یک نصب راه‌دور برای دسترسی به مدل‌هایی که روی همان سرور اجرا می‌شوند. |
| `WANGER_SPEECH_MODEL` | مدل گفتار ارائه‌دهندهٔ هوش مصنوعی که به‌عنوان صدای ابری عرضه می‌شود. |
| `WANGER_PIPER_VOICES` و `WANGER_PIPER_BINARY` | پوشهٔ صداهای `.onnx` مربوط به Piper و مسیر فایل اجرایی آن. |
| `WANGER_<PLATFORM>_CLIENT_ID` و `WANGER_<PLATFORM>_CLIENT_SECRET` | برنامه‌های انتشار مشترک میان فضاهای کاری. |
| `WANGER_LINKEDIN_VERSION` | مقدار سرآیند نسخهٔ API لینکدین. |
| `WANGER_SUBTITLE_FONT` | نام قلم متن داخل ویدیوها. |
| `WANGER_SETUP_CODE` | کد لازم برای ساخت اولین حساب مالک روی سرور عمومی. |
| `WANGER_MAX_UPLOAD_MB` | بیشترین حجم فایل پذیرفته‌شده. |
| `WANGER_LOUDNESS_LUFS` | بلندی صدای ویدیوی نهایی؛ پیش‌فرض `-16` و مقدار `off` برای حفظ صدای اصلی. |
| `WANGER_BACKUP_DIR` | پوشهٔ پشتیبان؛ بهتر است روی دیسکی جدا باشد. |
| `WANGER_UPLOAD_SCANNER` و `WANGER_UPLOAD_SCAN_FAILURE` | تنظیم پویشگر بدافزار؛ بخش پایین را ببینید. |
| `WANGER_EMAIL`، `WANGER_EMAIL_FROM`، `WANGER_SMTP_URL`، `WANGER_SMTP_USER` و `WANGER_SMTP_PASSWORD` | ایمیل خروجی؛ بخش پایین را ببینید. |
| `WANGER_LOG_FORMAT=json` | ثبت گزارش ساختاریافته برای سامانه‌های جمع‌آوری Log. |
| `WANGER_METRICS_TOKEN` | حداقل ۱۶ نویسه؛ مسیر `/api/metrics` را برای همان توکن فعال می‌کند. |

## ایمیل

به‌طور پیش‌فرض خاموش است. با `WANGER_EMAIL=smtp`، دعوت‌نامه‌ها، تأیید نشانی ایمیل، بازیابی گذرواژه و اعلان‌های اختیاری به سرور ایمیل شما سپرده می‌شوند:

~~~bash
export WANGER_EMAIL=smtp WANGER_EMAIL_FROM='Wanger <studio@example.com>'
export WANGER_SMTP_URL=smtps://mail.example.com:465   # یا smtp://…:587 با STARTTLS
export WANGER_SMTP_USER=… WANGER_SMTP_PASSWORD=…
~~~

در تنظیمات، گزینهٔ «ارسال ایمیل آزمایشی» فقط گزارش می‌دهد که سرور ایمیل پیام را پذیرفته است؛ نه اینکه پیام حتماً به مقصد رسیده باشد. مقدار `WANGER_EMAIL=file` پیام‌ها را برای توسعه در پوشه‌ای می‌نویسد و هیچ ایمیلی ارسال نمی‌کند.

## پویش بدافزار

مقدار `WANGER_UPLOAD_SCANNER=clamd://127.0.0.1:3310` یا `clamd:///run/clamav/clamd.ctl` از ClamAV استفاده می‌کند. هر مقدار دیگری به‌عنوان فرمان اجرا می‌شود و مسیر فایل به آن افزوده می‌شود؛ برای نمونه Microsoft Defender با `MpCmdRun.exe -Scan -ScanType 3 -DisableRemediation -File`.

اگر پویشگر تنظیم‌شده پاسخ ندهد، بارگذاری فایل رد می‌شود. مقدار `WANGER_UPLOAD_SCAN_FAILURE=allow` با ثبت هشدار در گزارش، اجازهٔ بارگذاری می‌دهد. اگر پویشگری تنظیم نشده باشد، هیچ فایلی از نظر بدافزار بررسی نمی‌شود.

## سلامت و گزارش‌ها

| نشانی | معنی |
|---|---|
| `/api/health` | پردازه پاسخ می‌دهد. |
| `/api/health/ready` | پایگاه داده، دیسک و Workerها آمادهٔ کارند؛ در غیر این صورت HTTP 503 برمی‌گردد. |
| `/api/metrics` | شمارنده‌های مناسب جمع‌آوری‌کننده‌های Prometheus؛ نیازمند `WANGER_METRICS_TOKEN`. |

گزارش‌ها در پوشهٔ `<database>.logs/` ذخیره می‌شوند، هر ۵ مگابایت چرخش دارند و گذرواژه‌ها و کلیدها از آن‌ها حذف می‌شوند.

## پشتیبان، بازیابی و به‌روزرسانی

[پشتیبان‌گیری و بازیابی](backup-and-restore.fa.md) و [امنیت و حساب‌ها](security.fa.md) را ببینید. روی سرور، `WANGER_BACKUP_DIR` را روی دیسکی دیگر قرار دهید، پشتیبان رمزگذاری‌شدهٔ روزانه را فعال کنید، نسخه‌ها را به بیرون از دستگاه منتقل کنید و `WANGER_SECRETS_KEY` و `WANGER_FILE_ENCRYPTION_KEY` را در محل امن نگه دارید.

برای به‌روزرسانی: پشتیبان بگیرید، سرویس را متوقف کنید، نسخهٔ تازه را نصب و اجرا کنید و `/api/health/ready` را بررسی کنید. پایگاه داده در اولین اجرا به‌روزرسانی می‌شود. نسخهٔ قدیمی نمی‌تواند پایگاه دادهٔ ارتقایافته را باز کند؛ برای بازگشت باید پشتیبان را با نسخهٔ قدیمی بازیابی کنید.

## پیش از ارائهٔ عمومی

این برنامه برای یک میزبان طراحی شده است. ارائهٔ عمومی علاوه بر آن به بازبینی امنیتی مستقل، ارائه‌دهنده و قیمت مشخص برای پرداخت، حساب ایمیل، متن شرایط استفاده و حریم خصوصی، سرویس پایش و پشتیبان آزمایش‌شده در خارج از سرور نیاز دارد. هیچ‌یک از این خدمات همراه برنامه نیست یا به‌طور ضمنی فراهم نمی‌شود.
