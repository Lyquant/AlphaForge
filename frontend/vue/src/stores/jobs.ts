import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { jobsApi, type JobRow, type JobSummary } from '../services/jobs'
import { t } from '../i18n'

/**
 * One global poller for the Task Center and the rail badge. Module pages read
 * from this store instead of starting their own timers, so N open pages still
 * produce a single summary request every few seconds.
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
  let timer: number | undefined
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

  function schedule(delay: number) {
    if (timer) window.clearTimeout(timer)
    if (!started) return
    timer = window.setTimeout(tick, delay)
  }

  async function tick() {
    if (!started || inflight) return
    if (typeof document !== 'undefined' && document.hidden) {
      schedule(15000)
      return
    }
    inflight = true
    loading.value = true
    try {
      const data: any = await jobsApi.summary()
      if (data && data.counts) summary.value = data
      if (data.counts.queued + data.counts.running > 0) {
        schedule(3000)
      } else {
        schedule(15000)
      }
      error.value = ''
    } catch (e: any) {
      error.value = e?.response?.data?.detail || e?.message || t('Could not load jobs')
      schedule(15000)
    } finally {
      inflight = false
      loading.value = false
    }
  }

  function start() {
    if (started) return
    started = true
    tick()
  }

  function stop() {
    started = false
    if (timer) window.clearTimeout(timer)
    timer = undefined
  }

  function refreshNow() {
    if (timer) window.clearTimeout(timer)
    tick()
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
