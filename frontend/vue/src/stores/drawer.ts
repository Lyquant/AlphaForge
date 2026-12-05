import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'

const STORAGE_KEY = '{{SECRET_k2n0l7dm}}'
const MIN_WIDTH = 200
const MAX_MENU_WIDTH = 440
const LIST_WIDTH = 360
const MENU_WIDTH = 216
const RAIL_WIDTH = 256
const MIN_CONTENT_WIDTH = 240
// A stored width is kept even on a smaller window so growing the window again
// restores the drag; the render clamp below applies the current limit.
const HARD_MAX = 2000

function clamp(value: unknown, fallback: number, max = HARD_MAX) {
  const number = Number(value)
  if (!Number.isFinite(number)) return fallback
  return Math.min(max, Math.max(MIN_WIDTH, Math.round(number)))
}

/** The chat/list drawer may take up to two thirds of the body beside the rail. */
function maxListWidth(viewportWidth: number) {
  const body = Math.max(MIN_WIDTH, viewportWidth - RAIL_WIDTH)
  return Math.max(
    MIN_WIDTH,
    Math.min(Math.round((body * 2) / 3), body - MIN_CONTENT_WIDTH),
  )
}

function read(): { open: boolean; listWidth: number; menuWidth: number } {
  const desktop = typeof window !== 'undefined' ? window.innerWidth > 900 : true
  const fallback = { open: desktop, listWidth: LIST_WIDTH, menuWidth: MENU_WIDTH }
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!raw || typeof raw !== 'object') return fallback
    return {
      // A phone starts with the overlay closed; the stored preference is for desktop.
      open: desktop && (typeof raw.open === 'boolean' ? raw.open : true),
      // The old single width belonged to the page menu; give a legacy list at
      // least the width the entity column used to have.
      listWidth: clamp(
        raw.listWidth ?? Math.max(Number(raw.width) || 0, LIST_WIDTH),
        LIST_WIDTH,
      ),
      menuWidth: clamp(raw.menuWidth ?? raw.width, MENU_WIDTH, MAX_MENU_WIDTH),
    }
  } catch {
    return fallback
  }
}

/**
 * The shell's second column.
 *
 * Entity modules put their list here (the page publishes it with a teleport);
 * Settings puts its page menu here. One drawer, one open state, so the frame
 * behaves like a single, stable column across modules. The list and the menu
 * keep separate widths because they hold different content.
 */
export const useDrawerStore = defineStore('drawer', () => {
  const stored = read()
  const open = ref(stored.open)
  const listWidth = ref(stored.listWidth)
  const menuWidth = ref(stored.menuWidth)
  const viewportWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280)
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', () => {
      viewportWidth.value = window.innerWidth
    })
  }
  // Set while a page has teleported its list into the drawer. The assistant
  // uses the subtitle for the strategy/symbol it belongs to.
  const listTitle = ref('')
  const listSubtitle = ref('')
  const chatTitle = ref('')
  const chatSubtitle = ref('')

  const width = computed(() =>
    listTitle.value || chatTitle.value
      ? Math.min(listWidth.value, maxListWidth(viewportWidth.value))
      : menuWidth.value,
  )

  watch([open, listWidth, menuWidth], () => {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          open: open.value,
          listWidth: listWidth.value,
          menuWidth: menuWidth.value,
        }),
      )
    } catch {
      // Storage can be unavailable; the drawer still works for this session.
    }
  })

  function toggle() {
    open.value = !open.value
  }

  function setOpen(value: boolean) {
    open.value = value
  }

  function setWidth(value: number) {
    if (listTitle.value || chatTitle.value) {
      listWidth.value = clamp(value, LIST_WIDTH, maxListWidth(viewportWidth.value))
    } else {
      menuWidth.value = clamp(value, MENU_WIDTH, MAX_MENU_WIDTH)
    }
  }

  function setList(title: string, subtitle = '') {
    listTitle.value = title
    listSubtitle.value = subtitle
  }

  function clearList() {
    listTitle.value = ''
    listSubtitle.value = ''
  }

  /** The session's assistant shares the drawer with the entity list. */
  function setChat(title: string, subtitle = '') {
    chatTitle.value = title
    chatSubtitle.value = subtitle
  }

  function clearChat() {
    chatTitle.value = ''
    chatSubtitle.value = ''
  }

  return {
    open,
    width,
    listTitle,
    listSubtitle,
    chatTitle,
    chatSubtitle,
    setChat,
    clearChat,
    toggle,
    setOpen,
    setWidth,
    setList,
    clearList,
  }
})
