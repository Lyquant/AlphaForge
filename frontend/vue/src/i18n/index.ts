import { computed, ref } from 'vue'
import { zh as commonZh } from './zh/common'
import { zh as homeZh } from './zh/home'
import { zh as marketsZh } from './zh/markets'
import { zh as dataZh } from './zh/data'
import { zh as factorsZh } from './zh/factors'
import { zh as healthZh } from './zh/health'
import { zh as indicatorsZh } from './zh/indicators'
import { zh as strategiesZh } from './zh/strategies'
import { zh as backtestZh } from './zh/backtest'
import { zh as tradingZh } from './zh/trading'
import { zh as tasksZh } from './zh/tasks'
import { zh as settingsZh } from './zh/settings'

export type Locale = 'en' | 'zh'

const STORAGE_KEY = 'alphaforge.locale'
const zh: Record<string, string> = {
  ...commonZh,
  ...homeZh,
  ...marketsZh,
  ...dataZh,
  ...factorsZh,
  ...healthZh,
  ...indicatorsZh,
  ...strategiesZh,
  ...backtestZh,
  ...tradingZh,
  ...tasksZh,
  ...settingsZh,
}

function initialLocale(): Locale {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'zh' ? 'zh' : 'en'
  } catch {
    return 'en'
  }
}

export const locale = ref<Locale>(initialLocale())

export const availableLocales = [
  { key: 'en', label: 'English' },
  { key: 'zh', label: '中文' },
] as const

export function setLocale(next: Locale) {
  locale.value = next
  try {
    localStorage.setItem(STORAGE_KEY, next)
  } catch {
    /* storage may be unavailable */
  }
  document.documentElement.lang = next === 'zh' ? 'zh-CN' : 'en'
  document.title = next === 'zh'
    ? 'AlphaForge — 量化工作台'
    : 'AlphaForge — Quant Workbench'
}

setLocale(locale.value)

/** Translate an English UI string. Unknown keys fall back to English. */
export function t(key: string, params?: Record<string, string | number>): string {
  let text = locale.value === 'zh' ? zh[key] ?? key : key
  if (params) {
    for (const [name, value] of Object.entries(params)) {
      text = text.replaceAll(`{${name}}`, String(value))
    }
  }
  return text
}

export function useI18n() {
  const current = computed(() => availableLocales.find(item => item.key === locale.value))
  return { t, locale, setLocale, availableLocales, current }
}
