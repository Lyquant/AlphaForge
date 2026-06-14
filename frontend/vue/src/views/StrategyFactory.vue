<script setup lang="ts">
/**
 * Strategy Factory — Redirect to real ML Experiments page.
 * The previous version was a client-side mock with hardcoded data.
 * Use /experiments for real training task creation and monitoring.
 */
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
const router = useRouter()
onMounted(() => { router.replace('/experiments') })
</script>

<template>
  <div class="redirect-page">
    <p>Redirecting to ML Experiments…</p>
  </div>
</template>

<style scoped>
.redirect-page { display: flex; align-items: center; justify-content: center; height: 300px; color: var(--text2); }
</style>
