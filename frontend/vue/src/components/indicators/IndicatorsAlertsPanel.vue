<script setup lang="ts">
import { t } from '../../i18n'

const symbolModel = defineModel<string>('symbol', { required: true })

defineProps<{
  alerts: any[]
  events: any[]
  eventTotal: number
  focus: string
  alertForm: any
  catalog: any[]
  outputs: string[]
  universes: { value: string; label: string }[]
  intervals: string[]
  createAlert: () => void
  runAlert: (id: string) => void
  removeAlert: (id: string) => void
  runAllAlerts: () => void
  loadMoreEvents: () => void
  openAlert: (id: string) => void
  clearAlertFocus: () => void
  alertScopeText: (alert: any) => string
  alertRuleText: (alert: any) => string
  shortTime: (value: any) => string
}>()

const emit = defineEmits<{ 'open-chart': [alert: any] }>()
</script>

<template>
<div id="section-alerts" class="card">
      <div class="detail-head">
        <div>
          <h3>{{ t('Signal alerts') }}</h3>
          <span class="sub">{{ t('Threshold crossings checked on demand') }}</span>
        </div>
        <button class="btn btn-xs" @click="runAllAlerts">{{ t('Check all') }}</button>
      </div>
      <div class="row-actions" style="margin-bottom:8px; flex-wrap:wrap">
        <select v-model="alertForm.indicator_key" class="select-sm" style="max-width:170px" :title="t('indicator')">
          <option v-for="item in catalog" :key="item.key" :value="item.key">{{ item.label }}</option>
        </select>
        <select v-model="alertForm.scope" class="select-sm" style="max-width:110px">
          <option value="symbol">{{ t('Symbol') }}</option>
          <option value="universe">{{ t('Universe') }}</option>
        </select>
        <select
          v-if="alertForm.scope === 'universe'"
          v-model="alertForm.universe"
          class="select-sm"
          style="max-width:150px"
        >
          <option v-for="u in universes" :key="u.value" :value="u.value">{{ u.label }}</option>
        </select>
        <input
          v-else
          v-model="symbolModel"
          class="param-input mono"
          style="max-width:130px"
          :placeholder="t('symbol')"
          :title="t('Alert symbol; defaults to the chart symbol')"
        />
        <select v-model="alertForm.output" class="select-sm" style="max-width:120px" :title="t('output')">
          <option v-for="o in outputs" :key="o" :value="o">{{ o }}</option>
        </select>
        <select v-model="alertForm.operator" class="select-sm">
          <option value="above">{{ t('above') }}</option>
          <option value="below">{{ t('below') }}</option>
          <option value="cross_above">{{ t('cross above') }}</option>
          <option value="cross_below">{{ t('cross below') }}</option>
        </select>
        <select
          v-if="String(alertForm.operator).startsWith('cross')"
          v-model="alertForm.reference"
          class="select-sm"
          style="max-width:110px"
          :title="t('reference series')"
        >
          <option value="price">{{ t('price') }}</option>
          <option v-for="o in outputs" :key="o" :value="o" :disabled="o === alertForm.output">{{ o }}</option>
        </select>
        <input
          v-else
          v-model.number="alertForm.threshold"
          class="param-input"
          style="max-width:90px"
          type="number"
          :placeholder="t('threshold')"
          :title="t('threshold')"
        />
        <template v-if="outputs.length > 1">
          <select v-model="alertForm.logic" class="select-sm" :title="t('combine conditions')">
            <option value="and">AND</option>
            <option value="or">OR</option>
          </select>
          <select v-model="alertForm.output2" class="select-sm" style="max-width:150px" :title="t('second condition (optional)')">
            <option value="">{{ t('+ second condition') }}</option>
            <option v-for="o in outputs" :key="o" :value="o">{{ o }}</option>
          </select>
          <template v-if="alertForm.output2">
            <select v-model="alertForm.operator2" class="select-sm">
              <option value="above">{{ t('above') }}</option>
              <option value="below">{{ t('below') }}</option>
              <option value="cross_above">{{ t('cross above') }}</option>
              <option value="cross_below">{{ t('cross below') }}</option>
            </select>
            <select
              v-if="String(alertForm.operator2).startsWith('cross')"
              v-model="alertForm.reference2"
              class="select-sm"
              style="max-width:110px"
            >
              <option value="price">{{ t('price') }}</option>
              <option v-for="o in outputs" :key="o" :value="o" :disabled="o === alertForm.output2">{{ o }}</option>
            </select>
            <input
              v-else
              v-model.number="alertForm.threshold2"
              class="param-input"
              style="max-width:90px"
              type="number"
            />
          </template>
        </template>
        <select v-model="alertForm.interval" class="select-sm" :title="t('bar interval')">
          <option v-for="iv in intervals" :key="iv" :value="iv">{{ iv }}</option>
        </select>
        <input
          v-model.number="alertForm.interval_seconds"
          class="param-input"
          style="max-width:90px"
          type="number"
          min="30"
          :placeholder="t('check interval (seconds)')"
          :title="t('check interval (seconds)')"
        />
        <button class="btn btn-sm" @click="createAlert">{{ t('Create') }}</button>
      </div>
      <div class="table-scroll">
      <table class="af table-actions">
        <thead><tr><th>{{ t('Indicator') }}</th><th>{{ t('Symbol') }}</th><th>{{ t('Rule') }}</th><th class="num">{{ t('Triggers') }}</th><th>{{ t('Last checked') }}</th><th>{{ t('Next check') }}</th><th></th></tr></thead>
        <tbody>
          <tr
            v-for="alert in alerts"
            :key="alert.alert_id"
            class="row-click"
            :class="{ 'row-selected': focus === alert.alert_id }"
            @click="openAlert(alert.alert_id)"
          >
            <td class="mono">{{ alert.indicator_key }}</td>
            <td class="mono">{{ alertScopeText(alert) }}</td>
            <td>{{ alertRuleText(alert) }}</td>
            <td class="num">{{ alert.trigger_count }}</td>
            <td class="mono">{{ shortTime(alert.last_checked_at) }}</td>
            <td class="mono">{{ shortTime(alert.next_check_at) }}</td>
            <td class="row-actions" @click.stop>
              <button v-if="alert.symbol" class="btn btn-xs" @click="emit('open-chart', alert)">{{ t('Open chart') }}</button>
              <button class="btn btn-xs" @click="runAlert(alert.alert_id)">{{ t('Check') }}</button>
              <button class="btn btn-xs" @click="removeAlert(alert.alert_id)">{{ t('Delete') }}</button>
            </td>
          </tr>
          <tr v-if="!alerts.length"><td colspan="7" class="empty">{{ t('No alerts.') }}</td></tr>
        </tbody>
      </table>
      </div>
      <div class="detail-head" style="margin-top:10px">
        <div class="form-title" style="margin:0">
          {{ focus ? t('Events for {id}', { id: focus }) : t('Recent events') }}
        </div>
        <button v-if="focus" class="btn btn-xs" @click="clearAlertFocus">{{ t('Show all alerts') }}</button>
      </div>
      <div class="table-scroll">
      <table class="af">
        <thead><tr><th>{{ t('Time') }}</th><th>{{ t('Alert') }}</th><th>{{ t('Message') }}</th></tr></thead>
        <tbody>
          <tr v-for="event in events" :key="event.id">
            <td class="mono">{{ shortTime(event.created_at) }}</td>
            <td class="mono">{{ event.alert_id }}</td>
            <td>{{ event.message }}</td>
          </tr>
          <tr v-if="!events.length"><td colspan="3" class="empty">{{ t('No triggered events.') }}</td></tr>
        </tbody>
      </table>
      </div>
      <button
        v-if="events.length < eventTotal"
        class="btn btn-xs"
        style="margin-top:6px"
        @click="loadMoreEvents"
      >
        {{ t('Load more ({shown} of {total})', { shown: events.length, total: eventTotal }) }}
      </button>
    </div>
</template>
