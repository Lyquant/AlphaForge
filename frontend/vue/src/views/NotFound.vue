<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'

const route = useRoute()
const router = useRouter()
</script>

<template>
  <div class="card not-found">
    <h2>{{ t('Page not found') }}</h2>
    <p class="sub">{{ t('No page matches {path}.', { path: route.fullPath }) }}</p>
    <div class="row-actions">
      <button class="btn btn-primary btn-sm" @click="router.push('/markets')">{{ t('Go to Markets') }}</button>
      <button class="btn btn-sm" @click="router.back()">{{ t('Go back') }}</button>
    </div>
  </div>
</template>

<style scoped>
.not-found { max-width: 560px; margin: 40px auto; }
</style>
