<script setup lang="ts">
/**
 * Paper Trading — Redirect to Strategy Manager.
 * PaperTradingManage provides full functionality: deploy, execute, backfill, compare.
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
