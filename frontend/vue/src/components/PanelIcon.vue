<script setup lang="ts">
/**
 * Panel toggle glyph: a rounded frame with one pane filled, the way ChatGPT
 * draws its sidebar control. `side` picks which pane is solid.
 */
withDefaults(defineProps<{ side?: 'left' | 'right'; size?: number }>(), {
  side: 'left',
  size: 16,
})
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 20 20"
    fill="none"
    aria-hidden="true"
  >
    <g :transform="side === 'right' ? 'translate(20 0) scale(-1 1)' : undefined">
      <rect
        x="3.75"
        y="3.75"
        width="12.5"
        height="12.5"
        rx="2.75"
        stroke="currentColor"
        stroke-width="1.5"
      />
      <path
        d="M8 4.5H6.5A2 2 0 0 0 4.5 6.5v7a2 2 0 0 0 2 2H8z"
        fill="currentColor"
      />
    </g>
  </svg>
</template>
