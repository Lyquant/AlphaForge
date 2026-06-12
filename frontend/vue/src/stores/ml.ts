import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { experimentsApi, runsApi, modelsApi, pipelineApi } from '../services/ml'
import type { Model, Run } from '../types'

export const useMLStore = defineStore('ml', () => {
  const experiments = ref<any[]>([])
  const runs = ref<Run[]>([])
  const models = ref<Model[]>([])
  const pipelineRuns = ref<any[]>([])
  const loading = ref(false)
  const activeModel = ref<Model | null>(null)

  // Computed
  const completedRuns = computed(() => runs.value.filter(r => r.status === 'completed'))
  const failedRuns = computed(() => runs.value.filter(r => r.status === 'failed'))
  const runningRuns = computed(() => runs.value.filter(r => r.status === 'running'))
  const modelTypes = computed(() => [...new Set(models.value.map(m => m.model_type))])

  // Experiment actions
  async function refreshExperiments() {
    loading.value = true
    try {
      const resp: any = await experimentsApi.list()
      experiments.value = resp.experiments || []
    } catch(_e) {
      experiments.value = []
    } finally {
      loading.value = false
    }
  }

  async function createExperiment(data: { name: string; description?: string; model_type?: string }) {
    return await experimentsApi.create(data)
  }

  // Run actions
  async function refreshRuns() {
    loading.value = true
    try {
      const resp = await runsApi.list()
      runs.value = resp.runs || []
    } catch(_e) {
      runs.value = []
    } finally {
      loading.value = false
    }
  }

  async function getRun(runId: string) {
    const resp: any = await runsApi.get(runId)
    return resp
  }

  async function getRunCurves(runId: string) {
    const resp: any = await runsApi.curves(runId)
    return resp
  }

  // Model actions
  async function refreshModels() {
    loading.value = true
    try {
      const resp = await modelsApi.list()
      models.value = resp.models || []
    } catch(_e) {
      models.value = []
    } finally {
      loading.value = false
    }
  }

  async function refreshActiveModel() {
    try {
      const resp: any = await modelsApi.active()
      activeModel.value = resp.model || null
    } catch(_e) {
      activeModel.value = null
    }
  }

  async function activateModel(modelId: string) {
    await modelsApi.activate(modelId)
    await refreshActiveModel()
  }

  async function deleteModel(modelId: string) {
    await modelsApi.delete(modelId)
    await refreshModels()
  }

  // Pipeline actions
  async function runPipeline(data?: object) {
    return await pipelineApi.run(data)
  }

  async function refreshPipelineRuns() {
    try {
      const resp: any = await pipelineApi.listRuns()
      pipelineRuns.value = resp.runs || []
    } catch(_e) {
      pipelineRuns.value = []
    }
  }

  return {
    experiments, runs, models, pipelineRuns, loading, activeModel,
    completedRuns, failedRuns, runningRuns, modelTypes,
    refreshExperiments, createExperiment,
    refreshRuns, getRun, getRunCurves,
    refreshModels, refreshActiveModel, activateModel, deleteModel,
    runPipeline, refreshPipelineRuns,
  }
})
