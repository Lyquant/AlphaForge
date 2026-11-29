<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 20 })
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 16 16"
    fill="none"
    aria-hidden="true"
    class="sidebar-toggle-icon"
  >
    <rect
      x="1.9"
      y="2.7"
      width="12.2"
      height="10.6"
      rx="2.6"
      stroke="currentColor"
      stroke-width="1.5"
    />
    <path
      d="M6.05 3.45H4.5A1.85 1.85 0 0 0 2.65 5.3v5.4a1.85 1.85 0 0 0 1.85 1.85h1.55z"
      fill="currentColor"
    />
    <path d="M6.05 3.4v9.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
  </svg>
</template>
