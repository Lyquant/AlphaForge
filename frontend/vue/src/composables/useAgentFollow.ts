import { readonly, ref } from 'vue'

/**
 * Whether the workbench jumps to whatever an agent is working on.
 *
 * The tab bar and the page both need to pause it (a manual pick hands control
 * back to the user), so the flag lives here instead of inside the page.
 */
const follow = ref(true)
try {
  follow.value = localStorage.getItem('af.agentFollow') !== '0'
} catch {
  // Storage unavailable; follow starts on for this session.
}

export const agentFollow = readonly(follow)

export function setAgentFollow(value: boolean) {
  follow.value = value
  try {
    localStorage.setItem('af.agentFollow', value ? '1' : '0')
  } catch {
    // Keep the in-memory value.
  }
}

/** A manual pick means "stop steering my view". */
export function pauseAgentFollow() {
  if (follow.value) setAgentFollow(false)
}
