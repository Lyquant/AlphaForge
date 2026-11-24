<script setup lang="ts">
import { t } from '../../i18n'
defineProps<{ logs: any[] }>()
</script>

<template>
            <div class="form-title">{{ t('Activity log') }}</div>
            <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Time') }}</th><th>{{ t('Scope') }}</th><th>{{ t('Level') }}</th><th>{{ t('Message') }}</th></tr></thead>
              <tbody>
                <tr v-for="item in logs" :key="item.id">
                  <td class="mono">{{ item.created_at }}</td>
                  <td>{{ item.scope }}</td>
                  <td>{{ item.level }}</td>
                  <td>{{ item.message }}</td>
                </tr>
                <tr v-if="!logs.length"><td colspan="4" class="empty">{{ t('No activity yet.') }}</td></tr>
              </tbody>
            </table>
            </div>
          
</template>
