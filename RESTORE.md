# استرجاع Agent Studio على جهاز جديد

الكود هنا على GitHub (repo خاص). المحادثات والمفاتيح **مش هنا**، ودي في نسخة Google Drive المشفّرة اللي بتتعمل كل يوم.

| الحاجة | مكانها |
|---|---|
| الكود | `github.com/tarekeltony/agent-studio` (خاص) |
| المحادثات والإعدادات والملفات | Drive المشفّر، فولدر `agent-studio-backups`، آخر نسخة يومية (آخر 7 أيام) |
| مفتاح توقيع تطبيق الموبايل | Drive المشفّر، فولدر `agent-studio-secrets` (لازم يرجع، وإلا الموبايل مش هيقبل تحديث للتطبيق) |
| سكريبت التواصل مع الـ agents (`ask_peer.py`) | جوه `.ai-context`، وده بيرجع مع استرجاع Claude العادي |
| مفاتيح Kimi و DeepSeek | **مش محفوظة** في أي نسخة. بتتكتب تاني من الإعدادات |
| المحادثات اللي معلّمة حساسة | **مش محفوظة** في أي نسخة، ودي حماية مقصودة |

## الخطوات

1. **استرجاع Claude:** شغّل أمر الاسترجاع الواحد اللي على موبايلك (`make-restore-command.ps1`). ده بيرجّع `.claude` و `.ai-context` وجدول النسخ اليومي.
2. **الكود:**
   ```powershell
   cd $HOME\Developer
   gh auth login
   gh repo clone tarekeltony/agent-studio
   ```
3. **Python 3.14** على `C:\Python314`، وبعدين:
   ```powershell
   cd $HOME\Developer\agent-studio
   python -m pip install -r requirements.txt
   ```
4. **الـ agents:** ثبّت وسجّل دخول في Claude Code و Codex و agy و Hermes و Kimi CLI. البرنامج بيقولك مين ناقص في الشريط اللي تحت.
5. **البيانات:** نزّل آخر فولدر من `agent-studio-backups`. اقفل البرنامج لو مفتوح، وبعدين:
   ```powershell
   python tools\restore_backup.py "<مسار فولدر النسخة>"
   ```
   الأداة بتبني فولدر البيانات في `%LOCALAPPDATA%\AgentStudio\data`، وبتتأكد من كل ملف قبل ما تكتبه. ولو الفولدر فيه بيانات أصلًا، بترفض وما بتغيّرش حاجة.
6. **مفتاح الموبايل:** حط محتوى `agent-studio-secrets` في `%LOCALAPPDATA%\AgentStudio\secrets\phone-apk\`.
7. **برنامج الديسكتوب:** من فولدر `desktop`:
   ```powershell
   npm install
   npm run dist
   ```
   وثبّت الملف اللي هيطلع في `desktop\dist`. التشغيل السريع من غير تثبيت:
   ```powershell
   .\Start-AgentStudio.cmd
   ```
8. **المفاتيح:** افتح الإعدادات واكتب مفاتيح Kimi و DeepSeek تاني، واعمل ربط الموبايل من جديد.

## اتأكد إن كله رجع
```powershell
cd tests
python -m pytest -q
```
