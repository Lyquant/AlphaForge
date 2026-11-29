import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { jobsApi, type JobRow, type JobSummary } from '../services/jobs'
import { debounce, onRealtime } from '../composables/useRealtime'
import { t } from '../i18n'

/**
 * One global summary for the Task Center and the rail badge. The backend pushes
 * a job event on every status/progress change, so the store refreshes on those
 * instead of running its own timer; a slow fallback covers a dropped stream.
 */
export const useJobsStore = defineStore('jobs', () => {
  const summary = ref<JobSummary>({
    counts: { queued: 0, running: 0, failed_today: 0 },
    by_type: {},
    oldest_queued_seconds: 0,
    workers: [],
  })
  const active = ref<JobRow[]>([])
  const loading = ref(false)
  const error = ref('')
  let unsubscribe: (() => void) | null = null
  let fallbackTimer: number | undefined
  let inflight = false
  let started = false

  const activeCount = computed(
    () => (summary.value?.counts?.queued || 0) + (summary.value?.counts?.running || 0)
  )
  // The rail badge must surface failures too, otherwise a day of failed jobs
  // looks like an empty queue.
  const failedToday = computed(() => summary.value?.counts?.failed_today || 0)
  const attentionCount = computed(() => activeCount.value + failedToday.value)
  const workerCount = computed(
    () => (summary.value?.workers || []).filter(w => Number(w.age_seconds) <= 120).length
  )

  function scheduleFallback(delay: number) {
    if (fallbackTimer) window.clearTimeout(fallbackTimer)
    if (!started) return
    // Safety net only: if the event stream is healthy this never fires.
    fallbackTimer = window.setTimeout(tick, delay)
  }

  async function tick() {
    if (!started || inflight) return
    if (typeof document !== 'undefined' && document.hidden) {
      scheduleFallback(60000)
      return
    }
    inflight = true
    loading.value = true
    try {
      const data: any = await jobsApi.summary()
      if (data && data.counts) summary.value = data
      scheduleFallback(data?.counts?.queued + data?.counts?.running > 0 ? 30000 : 120000)
      error.value = ''
    } catch (e: any) {
      error.value = e?.response?.data?.detail || e?.message || t('Could not load jobs')
      scheduleFallback(60000)
    } finally {
      inflight = false
      loading.value = false
    }
  }

  function start() {
    if (started) return
    started = true
    unsubscribe = onRealtime('job', debounce(() => void tick(), 800))
    tick()
  }

  function stop() {
    started = false
    unsubscribe?.()
    unsubscribe = null
    if (fallbackTimer) window.clearTimeout(fallbackTimer)
    fallbackTimer = undefined
  }

  function refreshNow() {
    void tick()
  }

  async function cancel(jobId: string) {
    await jobsApi.cancel(jobId)
    refreshNow()
  }

  async function retry(jobId: string) {
    await jobsApi.retry(jobId)
    refreshNow()
  }

  return {
    summary,
    active,
    loading,
    error,
    activeCount,
    failedToday,
    attentionCount,
    workerCount,
    start,
    stop,
    refreshNow,
    cancel,
    retry,
  }
})
