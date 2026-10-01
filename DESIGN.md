# AlphaForge Frontend Design System

> Source of truth for all AlphaForge UI development.
> Reference: the Vue app under `frontend/vue/` (`npm run dev` → http://localhost:3001)

## Design Philosophy

Data-center style dashboard for a cross-project factor registry. Clean and information-dense, built as a Vue 3 single-page app; the backend is a thin API over Qlib (local mode) or a metadata store (cloud mode).

## Color System

```css
--bg: #f0f2f5;           /* Page background */
--card: #fff;            /* Card background */
--text: #1a1a2e;         /* Primary text */
--text2: #6b7280;        /* Secondary text / labels */
--primary: #3b82f6;      /* Brand blue / active states */
--green: #059669;        /* Positive / healthy */
--red: #dc2626;          /* Negative / errors */
--amber: #f59e0b;        /* Warning / pending */
--border: #e5e7eb;       /* Borders / dividers */
--hover: #f9fafb;        /* Row hover */
--sidebar-bg: #1a1a2e;   /* Dark sidebar */
--sidebar-text: #e5e7eb; /* Sidebar text */
--sidebar-active: #3b82f6; /* Sidebar active item */
--radius: 10px;          /* Card border radius */
```

## Layout

- **Sidebar**: 220px fixed left nav, collapsible to 56px, dark background
- **Topbar**: 48px height, breadcrumb + search + status badge + project context
- **Content**: Scrollable main area, 20px padding
- **Grid**: CSS Grid with `grid-4` (4 columns) and `grid-2` (2 columns), auto-fit responsive
- **Cards**: White background, 10px radius, subtle shadow, 18px padding

## Typography

- Font: `-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif`
- Card titles: 13px, 500 weight, secondary color
- Metrics: 24px, 700 weight
- Table text: 13px
- Badges: 11px, 500 weight
- Sidebar: 13.5px

## Components

### Cards
```html
<div class="card">
  <h3>📊 Title</h3>
  <div class="metric">Value</div>
  <div class="sub">Subtitle</div>
</div>
```

### Badges
- `.badge.green` — healthy / running / positive
- `.badge.red` — error / stopped / negative
- `.badge.blue` — info / neutral
- `.badge.amber` — warning / pending / development

### Tables
- 13px font, left-aligned headers
- 7px/10px cell padding, bottom borders
- Hover background on rows

### Charts
- ECharts, bundled (no CDN)
- Line charts for time series (IC curves, equity curves)
- Bar charts for rankings (factor IC, IC decay)
- Container height: 280px, responsive

### Metric States
- `.metric.positive` — green text (gains, good values)
- `.metric.negative` — red text (losses, bad values)

## Pages

| Page | Route | Description |
|------|-------|-------------|
| Factors | `/factors` | 因子列表与筛选、因子详情（表达式、IC/ICIR、IC 曲线、衰减、多空）、新建/编辑表达式、触发本地 compute |
| 因子健康 | `/health` | 各因子 IC 漂移状态、告警与确认（仅 COMPUTE_ENABLED=true 时有数据） |
| Settings | `/settings` | 因子与系统设置、Qlib 数据集状态、组件健康 |

When the deployment is in cloud mode (`COMPUTE_ENABLED=false`), the navigation should hide local-compute actions (run compute, decay analysis, on-demand monitoring) since those endpoints return 404.

## API Endpoints

Auth is via `Authorization: Bearer <token>`. The full list is `GET /openapi.json`. High-level groups:

| Prefix | Purpose | Required scope |
|--------|---------|----------------|
| `POST /api/factor/` | 单条注册 | register |
| `POST /api/factor/batch` | 批量注册（幂等） | register |
| `GET /api/factor/` | 列表 + 筛选 + 搜索 | read |
| `GET /api/factor/{name}` | 详情 + IC 摘要 | read |
| `PUT /api/factor/{name}/ic` | IC 摘要推送（幂等） | ingest |
| `PATCH/DELETE /api/factor/{name}/...` | 状态 / tier / 软删 | register |
| `/api/factor/compute/...` | 本地 Qlib 重算（仅本地模式） | — |
| `/api/factor/monitoring/...` | IC 漂移监控（仅本地模式） | — |
| `/api/system/health` | 健康 | read |
| `/api/system/settings` | 平台设置 | read / register |

Notable shapes: factor registration takes **query parameters** (`factor_name`, `expression`, `category`, `description`, `processors`) rather than a JSON body; the universe parameter is a **Qlib market** (`all` / `stocks` / `csi300`), not a stock pool.

## Technical Constraints

- Vue 3 + TypeScript + Vite SPA with vue-router; a single `MainLayout` provides the sidebar/topbar
- ECharts is bundled, not loaded from a CDN
- FastAPI serves the built SPA as static files and the JSON API under `/api/*`
- Auth is a Bearer token (per-project); `REQUIRE_API_TOKEN=false` keeps the SPA working in dev without a token, set `true` for cloud
- Auto-refresh on operation pages (compute progress, monitoring) — only meaningful in local mode
- Mobile responsive with overlay sidebar

## Authentication

- **Per-project Bearer tokens**. Tokens are stored as SHA-256 hashes (`api_tokens` table); the cleartext is returned once at creation time.
- Two resolution paths:
  - `ALPHAFORGE_API_TOKEN` env var — single token, all scopes, for dev / CI
  - DB-backed tokens with explicit `scopes` (`read`, `register`, `ingest`)
- Scopes:
  - `read` — list / detail / change-log / health
  - `register` — single register, batch register, soft delete
  - `ingest` — IC summary push
- `REQUIRE_API_TOKEN=false` (default): the SPA opens without a token; write endpoints with scope checks still fail closed (403) if a scope is needed but the caller is anonymous
- `REQUIRE_API_TOKEN=true`: missing or invalid `Authorization: Bearer` returns 401 on `/api/*` paths
- Token `last_used_at` is updated at most once every 60s per token to avoid write amplification on hot paths
