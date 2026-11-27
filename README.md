# 📡 FinRadar

**Бот, який раз на тиждень відстежує конкурентів у фінтеху та надсилає в Telegram продуктовий дайджест,
згенерований ШІ:** що нового з'явилося на ринку, як це впливає на нашу позицію і які фічі варто взяти на радар.

Продуктові команди витрачають години на ручний моніторинг release notes, новин і сторінок із тарифами.
FinRadar автоматизує це: збирає сирі дані, знаходить *зміни*, класифікує кожну через Claude
зі строгою JSON-схемою і збирає з них стислий дайджест, у якому кожен пункт посилається на джерело.

## Що відстежується

| Джерело | Як | Що ловимо |
|---|---|---|
| App Store | iTunes Lookup API | нові версії + release notes |
| Google Play | `google-play-scraper` | нові версії + «Що нового» |
| Новини | Google News RSS (за 7 днів) | запуски, партнерства, регуляторика |
| Сторінки тарифів | `httpx` + `trafilatura` (опційно Playwright) | diff тексту: ціни, комісії, ліміти |
| Блоги/changelog | RSS/Atom | анонси фіч |

Стартовий набір (усі ID перевірені): **monobank, ПриватБанк, ПУМБ, Sense Bank, izibank, A-Bank**,
а також **Revolut, Wise, N26, Monzo** — [`config/competitors.yaml`](config/competitors.yaml).
«Наш» продукт — вигаданий необанк Hryvnia Neo: [`config/our_product.yaml`](config/our_product.yaml).
Щоб адаптувати проєкт під конкретну компанію, достатньо відредагувати ці два файли.

## Архітектура

```mermaid
flowchart LR
    subgraph Collect
      A[App Store] --> R(RawItem)
      G[Google Play] --> R
      N[Google News / RSS] --> R
      W[Tariff pages] --> R
    end
    R --> D{Detect<br/>snapshot + hash + diff<br/>фільтр шуму, дедуп}
    D -->|нові зміни| DB[(SQLite)]
    DB --> AN[Analyze<br/>Claude · ChangeAnalysis JSON]
    AN --> DB
    DB --> DG[Digest<br/>Claude · Digest JSON]
    DG --> S[Sanitize<br/>відкинути вигадані id]
    S --> TG[Telegram]
    S --> MD[Markdown]
```

**Ключові рішення**

- **Детекція змін до LLM.** Знімки сторінок нормалізуються (дати, час, cookie-банери видаляються, а
  числа залишаються, бо в них ціни), хешуються, і в LLM іде тільки змістовний diff. Новини
  відсіюються фільтром за назвами конкурентів (з урахуванням меж слів) і дедуплікуються між конкурентами.
  На першому запуску дані старші за 7 днів стають тихим baseline. Так ми економимо токени і не отримуємо
  «вибух» змін.
- **Структурований вивід.** Кожна зміна → `ChangeAnalysis` (категорія, impact, threat/opportunity,
  вплив на нас, фіча на радар, confidence), дайджест → `Digest`. Обидві моделі описані в Pydantic і
  передаються як строга JSON-схема в `output_config.format`, тож відповідь завжди валідна.
- **Захист від галюцинацій.** Модель має посилатися на `change_ids` із вхідних даних; `sanitize_digest`
  відкидає неіснуючі id, а посилання на джерела підставляє код, а не LLM.
- **Профіль продукту в промпті.** Вплив оцінюється відносно конкретного продукту, тому той самий реліз
  може мати high-impact для одного банку і low для іншого.
- **Офлайн-режим.** `--offline` замінює Claude евристикою за ключовими словами. Так весь пайплайн
  можна запустити без API-ключа, а евристика водночас слугує baseline для eval.
- **Надійність.** Ввічливий HTTP-клієнт (robots.txt, затримки між запитами до одного хоста, retry з backoff),
  ізоляція помилок окремих джерел, обробка `refusal`/`max_tokens`, server-side fallback моделі, кешування
  system-промпту, ланцюжок обробки помилок API (rate limit → зупинка, 4xx → пропуск зміни).

## Швидкий старт

Потрібен [uv](https://docs.astral.sh/uv/) (він сам завантажить Python 3.12).

```bash
uv sync
cp .env.example .env          # додайте ANTHROPIC_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

uv run finradar collect       # зібрати дані та знайти зміни
uv run finradar analyze       # класифікувати зміни через Claude (або --offline)
uv run finradar digest        # згенерувати дайджест (--send — надіслати в Telegram)
uv run finradar run-weekly    # усе разом
uv run finradar bot           # інтерактивний бот: /digest /latest /competitor monobank /sources
uv run finradar eval          # якість класифікації на розміченому наборі
```

Без ключів: `uv run finradar run-weekly --offline --no-send`.

### Щотижневий запуск

[`.github/workflows/weekly.yml`](.github/workflows/weekly.yml) запускається щопонеділка о 07:00 UTC:
`run-weekly --send`. Історія SQLite зберігається між запусками в гілці `data`. Додайте в
*Settings → Secrets* `ANTHROPIC_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.

## Якість: eval

[`evals/labeled_changes.jsonl`](evals/labeled_changes.jsonl) містить 40 вручну розмічених змін (UA/EN: релізи, новини,
diff тарифів) з категорією та impact відносно профілю продукту.

| Модель | Category accuracy | Macro-F1 | Impact accuracy |
|---|---|---|---|
| Keyword baseline (`--offline`) | 52.5% | 0.61 | 47.5% |
| Claude (`claude-opus-5-5`) | **95.0%** | **0.95** | **77.5%** |

Найчастіші помилки baseline: `new_feature→pricing` (новина про фічу згадує ціну) і `regulatory→other`,
тобто саме там, де потрібне розуміння контексту, а не пошук ключових слів. Claude помиляється лише
двічі (`bugfix→ux`, `partnership→new_feature`), а impact залишається найскладнішою частиною, бо
оцінка «наскільки це важливо для нас» суб'єктивна навіть для людини-розмітника.

## Приклад дайджесту (формат)

Нижче ілюстративний приклад: дані вигадані, він лише показує структуру повідомлення.

```
📡 FinRadar · 16.11–23.11.2026
Ринок переходить до безкоштовних переказів

TL;DR
• monobank прибрав комісію за P2P-перекази до 100 тис. грн/міс — наш ліміт 50 тис. виглядає слабше
• ...

Вплив на нашу позицію
• ... (1, 4)

🎯 На радар
🟡 Розстрочка в один клік (A-Bank, Revolut) — збігається з нашою ціллю запустити BNPL (7, 12)
```

## Структура

```
config/              competitors.yaml, our_product.yaml
src/finradar/
  collectors/        appstore, googleplay, rss (+Google News), webpage, PoliteHttp
  detect.py          baseline, дедуп, фільтр релевантності, page diff
  diffing.py         нормалізація, хеш, diff
  llm/               schemas (Pydantic), prompts, client (Claude + heuristic)
  pipeline.py        collect → analyze → digest, sanitize
  render.py          Markdown / Telegram HTML, розбиття довгих повідомлень
  delivery/          telegram (push), bot (команди)
  evaluation.py      accuracy, macro-F1, confusions
evals/               розмічений набір
tests/               28 тестів: колектори на фікстурах, diff, детекція, LLM-клієнт (fake), рендер
```

## Обмеження та ідеї

- Частина сайтів банків рендериться через JS або блокує ботів: для них є `render_js: true`
  (потрібно `uv sync --extra js && uv run playwright install chromium`), а сторінки, що забороняють
  доступ у robots.txt, пропускаються.
- Google News — шумне джерело; наступний крок — класифікатор релевантності на дешевшій моделі.
- Ідеї: Streamlit-дашборд з історією змін і трендами по категоріях, embeddings для кластеризації
  однакових новин, alert у реальному часі на high-impact зміни тарифів, оцінка дайджесту LLM-суддею.
