<script setup lang="ts">
/**
 * My Strategies — Redirect to Paper Trading Manage.
 * PaperTradingManage provides the same functionality with more features:
 * - Factor portfolio deployment
 * - Performance comparison
 * - Execute/backfill operations
 */
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
const router = useRouter()
onMounted(() => { router.replace('/paper-trading-manage') })
</script>

<template>
  <div class="redirect-page">
    <p>Redirecting to Strategy Manager…</p>
  </div>
</template>

<style scoped>
.redirect-page { display: flex; align-items: center; justify-content: center; height: 300px; color: var(--text2); }
</style>
