import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

const STORAGE_KEY = 'alphaforge.research'

export interface ResearchContext {
  market: string
  universe: string
  interval: string
}

const FALLBACK: ResearchContext = { market: '', universe: '', interval: '1d' }

function readStored(): ResearchContext {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return FALLBACK
    const parsed = JSON.parse(raw) as Partial<ResearchContext>
    return {
      market: typeof parsed.market === 'string' ? parsed.market : '',
      universe: typeof parsed.universe === 'string' ? parsed.universe : '',
      interval: typeof parsed.interval === 'string' ? parsed.interval : '1d',
    }
  } catch {
    return FALLBACK
  }
}

/**
 * The market/universe/interval the researcher is working in.
 *
 * Markets, Factors and Indicators each own their view state, but a researcher
 * who switched to US equities in Markets should not land back on A-shares in
 * Factors. This store persists that context per browser and is the one place
 * the pages write their picker changes to. Pages seed their local refs from it
 * on mount; a page that does not touch a field (e.g. Indicators hides the
 * universe picker) must not overwrite it.
 */
export const useResearchStore = defineStore('research', () => {
  const stored = readStored()
  const market = ref(stored.market)
  const universe = ref(stored.universe)
  const interval = ref(stored.interval)

  watch([market, universe, interval], () => {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ market: market.value, universe: universe.value, interval: interval.value }),
      )
    } catch {
      // Storage can be unavailable (private mode); the context then lasts only for this page.
    }
  })

  /** Replace the context from a deep link or a page that corrects an invalid value. */
  function apply(next: Partial<ResearchContext>) {
    if (next.market !== undefined) market.value = next.market
    if (next.universe !== undefined) universe.value = next.universe
    if (next.interval !== undefined) interval.value = next.interval
  }

  return { market, universe, interval, apply }
})
