import { readonly, ref } from 'vue'
import { t } from '../i18n'

/**
 * The unsaved-form guard for tab switching.
 *
 * `onBeforeRouteLeave` only fires when the route changes; switching or closing
 * a workbench tab happens inside the same route, so the tab bar and the
 * router guards both ask this module instead of the component that owns the
 * form. The form owner is the only writer.
 */
const dirty = ref(false)

export const tabDirty = readonly(dirty)

export function setTabDirty(value: boolean) {
  dirty.value = value
}

/** True when it is safe to leave the current tab. */
export function canLeaveTab(): boolean {
  if (!dirty.value) return true
  if (!window.confirm(t('Discard unsaved changes?'))) return false
  // The user accepted the loss; clearing here also keeps the router guard from
  // asking a second time on the navigation this answer just approved.
  dirty.value = false
  return true
}
