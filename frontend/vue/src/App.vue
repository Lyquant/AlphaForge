
<script setup lang="ts">
import { computed } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import MainLayout from './components/MainLayout.vue'

const route = useRoute()
const viewKey = computed(() => route.path)
</script>

<template>
  <MainLayout v-if="route.path !== '/login'">
    <RouterView :key="viewKey" />
  </MainLayout>
  <RouterView v-else :key="viewKey" />
</template>
