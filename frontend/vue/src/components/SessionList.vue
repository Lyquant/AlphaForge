<script setup lang="ts">
import { onMounted } from 'vue'
import { t } from '../i18n'
import { useMarketsStore } from '../stores/markets'
import { useSessions } from '../composables/useSessions'

const markets = useMarketsStore()
const { groups, total, open, create, close, canClose } = useSessions()

// Chart rows name the market; the catalog is already cached once a page loads
// it, and this only asks for it the first time.
onMounted(() => {
  if (!markets.catalog) void markets.load()
})
</script>

<template>
  <section class="sessions" :aria-label="t('Sessions')">
    <div class="sess-head">
      <span>{{ t('Sessions') }}</span>
      <span v-if="total" class="sess-count">{{ total }}</span>
    </div>

    <div v-for="group in groups" :key="group.kind" class="sess-group">
      <div class="sess-group-head">
        <span>{{ group.label }}</span>
        <button
          class="sess-add"
          :title="group.addLabel"
          :aria-label="group.addLabel"
          @click="create()"
        >
          <svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true">
            <path d="M6 2.2v7.6M2.2 6h7.6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
          </svg>
        </button>
      </div>

      <div
        v-for="row in group.rows"
        :key="row.key"
        class="sess-row"
        :class="{ active: row.active, creating: row.creating }"
        role="button"
        tabindex="0"
        :aria-current="row.active ? 'true' : undefined"
        @click="open(row)"
        @keydown.enter="open(row)"
        @keydown.space.prevent="open(row)"
      >
        <span v-if="row.agent" class="sess-dot" :title="t('Agent')" aria-hidden="true"></span>
        <span class="sess-text">
          <span class="sess-label">{{ row.label }}</span>
          <span v-if="row.meta" class="sess-meta">{{ row.meta }}</span>
        </span>
        <button
          v-if="canClose(row)"
          class="sess-close"
          :title="t('Close session')"
          :aria-label="t('Close session')"
          @click.stop="close(row)"
        >×</button>
      </div>

      <p v-if="!group.rows.length" class="sess-empty">{{ t('None open') }}</p>
    </div>
  </section>
</template>

<style scoped>
.sessions {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  margin-top: 14px;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: none;
}
.sessions::-webkit-scrollbar { display: none; }
.sess-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 9px 4px;
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--sidebar-text);
  opacity: 0.4;
  flex: none;
}
.sess-count {
  font-size: 9px;
  letter-spacing: 0;
}
.sess-group { flex: none; padding-bottom: 6px; }
.sess-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 24px;
  padding: 0 6px 0 9px;
  font-size: 10.5px;
  color: var(--sidebar-text);
  opacity: 0.72;
}
.sess-add {
  width: 20px;
  height: 20px;
  flex: none;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0.8;
}
.sess-add:hover { background: rgba(0, 0, 0, 0.06); opacity: 1; }
.sess-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 4px 6px 4px 9px;
  border-radius: 7px;
  color: var(--sidebar-text);
  opacity: 1;
  cursor: pointer;
  outline: none;
}
.sess-row:hover { background: rgba(0, 0, 0, 0.05); color: #18181b; opacity: 1; }
.sess-row:focus-visible { box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.2); }
.sess-row.active {
  background: rgba(0, 0, 0, 0.08);
  color: #0f0f10;
  opacity: 1;
}
.sess-dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: var(--primary);
}
.sess-text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.sess-label {
  font-size: 11.5px;
  line-height: 1.25;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sess-row.active .sess-label { font-weight: 600; }
/* A "new strategy" session is not a strategy yet, so its name is not set. */
.sess-row.creating .sess-label { font-style: italic; }
.sess-meta {
  font-size: 9.5px;
  line-height: 1.2;
  opacity: 0.62;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sess-close {
  width: 18px;
  height: 18px;
  flex: none;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
  opacity: 0;
}
.sess-row:hover .sess-close,
.sess-row.active .sess-close { opacity: 0.7; }
.sess-close:hover { background: rgba(0, 0, 0, 0.08); opacity: 1 !important; }
.sess-empty {
  padding: 2px 9px 4px;
  font-size: 10.5px;
  color: var(--sidebar-text);
  opacity: 0.45;
}
/* The icon rail has no room for session rows; the canvas keeps working. */
@media (max-width: 900px) {
  .sessions { display: none; }
}
</style>
