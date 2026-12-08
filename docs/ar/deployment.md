# النشر

[English](../en/deployment.md) | العربية

البوت يعمل بـ long polling، فلا يحتاج دومين ولا منفذًا مفتوحًا. يكفي أي خادم Linux فيه Python 3.11.

## التثبيت

```bash
sudo useradd --system --create-home --home-dir /opt/linkbot linkbot
sudo -u linkbot git clone <repo-url> /opt/linkbot/app
cd /opt/linkbot/app
sudo -u linkbot python3 -m venv .venv
sudo -u linkbot .venv/bin/pip install --require-hashes -r requirements.lock -r requirements-build.lock
sudo -u linkbot .venv/bin/pip install --no-deps --no-build-isolation .
sudo -u linkbot cp .env.example .env
sudo -u linkbot chmod 600 .env
sudo -u linkbot mkdir -m 700 /opt/linkbot/data
```

عدّل `.env` وضع فيه التوكن، وأضف `DB_PATH=/opt/linkbot/data/bot.db`. البوت ينشئ المجلد بنفسه إن لم يجده، لكن إنشاءه مسبقًا يضمن أن صلاحياته صحيحة. خدمة systemd في الأسفل تعمل من `/opt/linkbot/app`، فيجد البوت ملف `.env` هناك.

## systemd

`/etc/systemd/system/linkbot.service`:

```ini
[Unit]
Description=linkbot
After=network-online.target
Wants=network-online.target

[Service]
User=linkbot
WorkingDirectory=/opt/linkbot/app
ExecStart=/opt/linkbot/app/.venv/bin/linkbot
Restart=on-failure
RestartSec=5
TimeoutStopSec=180
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/opt/linkbot/data
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now linkbot
journalctl -u linkbot -f
```

الخدمة لا تستطيع الكتابة إلا في `/opt/linkbot/data`، ولا ترى مجلدات المستخدمين الآخرين. `TimeoutStopSec=180` يعطي البوت وقتًا لإنهاء أي إرسال جارٍ قبل أن يُقتل، فلا يحترق رابط لمرة واحدة لم يُسلَّم.

## Docker

```bash
cp .env.example .env
docker compose up -d
docker compose logs -f
```

قاعدة البيانات في volume اسمه `linkbot-data`، فتبقى بعد إعادة بناء الصورة. البوت داخل الحاوية يعمل بمستخدم عادي رقمه 10001 وليس root، ومسار القاعدة `/data/bot.db` مضبوط في الصورة وفي `compose.yaml`، وهو يتقدم على أي `DB_PATH` في `.env`.

الصورة تُبنى على مرحلتين: الأولى تبني الحزمة بأدوات البناء المثبتة ببصماتها، والثانية لا تحتوي إلا المكتبات اللازمة للتشغيل والحزمة نفسها. الصورة الأساسية مثبتة ببصمتها (`python:3.15-slim@sha256:...`)، وDependabot يقترح تحديثها أسبوعيًا.

`compose.yaml` يشغّل الحاوية بنظام ملفات للقراءة فقط عدا `/data` و`/tmp`، ودون أي صلاحيات Linux إضافية (`cap_drop: ALL`)، ويمنع رفع الصلاحيات (`no-new-privileges`). ومهلة الإيقاف ثلاث دقائق لينتهي أي إرسال جارٍ.

الحاوية تفحص نفسها كل 30 ثانية بالأمر `linkbot-health`، الذي يتأكد أن البوت كتب في `/data/heartbeat` خلال آخر دقيقتين. هذا يثبت أن البوت يعمل وأن مهامه الدورية تدور. حالة الفحص تظهر في `docker compose ps`.

إذا استبدلت الـ volume بمجلد من الخادم (bind mount)، أعطِ المستخدم 10001 صلاحية الكتابة عليه:

```bash
sudo chown 10001 /srv/linkbot-data
```

للتحديث:

```bash
git pull
docker compose up -d --build
```

## التحديث

```bash
cd /opt/linkbot/app
sudo -u linkbot git pull
sudo -u linkbot .venv/bin/pip install --require-hashes -r requirements.lock -r requirements-build.lock
sudo -u linkbot .venv/bin/pip install --no-deps --no-build-isolation .
sudo systemctl restart linkbot
```

ترقية قاعدة البيانات تحدث تلقائيًا عند التشغيل. الرسائل التي كانت تنتظر الحذف قبل إعادة التشغيل تُجدول من جديد.

## النسخ الاحتياطي

القاعدة تعمل بوضع WAL، لذلك لا تنسخ ملف `bot.db` وحده أثناء التشغيل.

على الخادم مباشرة:

```bash
sqlite3 /opt/linkbot/data/bot.db ".backup '/backups/bot-$(date +%F).db'"
```

مع Docker، فالصورة لا تحتوي `sqlite3`، لكن Python فيها يكفي:

```bash
docker compose exec linkbot python -c "import sqlite3; sqlite3.connect('/data/bot.db').backup(sqlite3.connect('/data/backup.db'))"
docker compose cp linkbot:/data/backup.db "./bot-$(date +%F).db"
docker compose exec linkbot rm /data/backup.db
```

النسخة الاحتياطية تحمل المحتوى كما هو لحظة أخذها. ما يُمسح بعد ذلك من البوت يبقى فيها، فاحمها كما تحمي القاعدة نفسها.

## لا تشغّل نسختين

تيليجرام يسمح بجلسة polling واحدة لكل توكن. تشغيل نسختين بنفس التوكن يسبب خطأ `Conflict` في السجل، وتضيع بعض التحديثات بينهما.
