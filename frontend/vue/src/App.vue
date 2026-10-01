<script setup lang="ts">
import { RouterView, useRoute } from 'vue-router'
import MainLayout from './components/MainLayout.vue'
import Toast from './components/Toast.vue'

const route = useRoute()
</script>

<template>
  <Toast />
  <MainLayout>
    <RouterView v-slot="{ Component }">
      <KeepAlive :max="5">
        <component :is="Component" :key="route.name as string" />
      </KeepAlive>
    </RouterView>
  </MainLayout>
</template>
