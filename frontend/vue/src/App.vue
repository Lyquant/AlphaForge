
<script setup lang="ts">
import { computed } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import MainLayout from './components/MainLayout.vue'
import Toast from './components/Toast.vue'

const route = useRoute()
const isLogin = computed(() => route.path === '/login')
</script>

<template>
  <Toast />
  <MainLayout v-if="!isLogin">
    <RouterView v-slot="{ Component }">
      <KeepAlive :max="15">
        <component :is="Component" :key="route.fullPath" />
      </KeepAlive>
    </RouterView>
  </MainLayout>
  <RouterView v-else />
</template>
