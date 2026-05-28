# AlphaForge Frontend Design System

> Source of truth for all AlphaForge UI development.
> Reference: running dashboard at `http://localhost:8100`

## Design Philosophy

Data-center style dashboard for quantitative fund operations. Clean, information-dense, zero-dependency frontend with inline HTML/CSS/JS.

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
- **Topbar**: 48px height, breadcrumb + search + status badge + user session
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
- Chart.js 4.4.7 via CDN
- Line charts for time series (equity curves)
- Bar charts for rankings (factor IC)
- Radar charts for risk exposure
- Container height: 280px, responsive

### Metric States
- `.metric.positive` — green text (gains, good values)
- `.metric.negative` — red text (losses, bad values)

## Pages

| Page | Route | Description |
|------|-------|-------------|
| 概览 | `#overview` | Portfolio summary, equity curve, factor IC, recent trades |
| 运营监控 | `#operations` | Full pipeline status, training tasks, strategy states |
| DataForge | `#data-center` | Data source status, quality metrics |
| ForgeCore | `#factor-workshop` | Factor IC rankings, analysis |
| 策略管理 | `#strategy-mgmt` | Strategy control, params, pause/resume |
| 训练监控 | `#training-monitor` | Training tasks, model registry |
| 回测中心 | `#backtest-center` | Backtest results, trade records |
| RiskForge | `#risk-control` | VaR, drawdown, risk exposure |
| TradeForge | `#live-monitor` | Live positions, P&L, alerts |

## API Endpoints

### Authentication

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/auth/login` | Public | Login (username + password → token cookie) |
| POST | `/api/auth/logout` | Any | Logout (clears token) |
| GET | `/api/auth/me` | Required | Current user info |
| GET | `/api/auth/health` | Public | Auth module status |
| GET | `/api/auth/users` | Admin | List users |
| POST | `/api/auth/users` | Admin | Create user |
| DELETE | `/api/auth/users/{id}` | Admin | Delete user |
| POST | `/api/auth/users/{id}/password` | Admin/Own | Update password |

### Data & Operations

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/api/*` | Public | All read endpoints (no auth required) |
| POST/PUT/DELETE/PATCH | `/api/strategies/*` | Admin | Strategy control |
| POST/PUT/DELETE/PATCH | `/api/data/*` | Admin + Dev mode | Data modification |

## Technical Constraints

- Zero build tools — all HTML/CSS/JS inline in Python string
- Single CDN dependency: Chart.js
- FastAPI backend serving HTML + JSON API
- SPA with client-side page switching (no router)
- Auto-refresh every 30s on operations/training pages
- Mobile responsive with overlay sidebar

## Authentication

- Token-based auth via httponly cookie (`af_token`)
- Password hashing: bcrypt (12 rounds)
- Token signing: itsdangerous (24h default, 7d with "remember me")
- Roles: `admin` (full access) and `viewer` (read-only)
- All write endpoints (POST/PUT/DELETE/PATCH) require admin role
- Read endpoints (GET) are public
- Auto-creates admin user on first run if `ALPHAFORGE_ADMIN_USER` + `ALPHAFORGE_ADMIN_PASSWORD` env vars are set
- User data stored in `data/metadata/users.json`
- Setup script: `python setup_admin.py`
