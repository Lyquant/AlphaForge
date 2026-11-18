<script setup lang="ts">
import { RouterView } from 'vue-router'
import MainLayout from './components/MainLayout.vue'
import Toast from './components/Toast.vue'
</script>

<template>
  <Toast />
  <MainLayout>
    <!-- Pages are not cached: each one publishes its entity list to the sidebar
         on mount and clears it on unmount. Keeping them alive left stale lists
         under the wrong module — and a cached page never republished. -->
    <RouterView />
  </MainLayout>
</template>
