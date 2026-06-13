/**
 * Composable for standard CRUD operations: list, create, update, delete.
 *
 * Replaces the repeated pattern in 8+ views where each implements:
 *   - async load() → refetch list
 *   - async create() → POST → reload
 *   - async delete() → DELETE → reload
 *   - showCreate ref + modal state
 *
 * Usage:
 *   const crud = useCRUD({
 *     load: () => poolsApi.list().then(r => r.pools),
 *     create: (data) => poolsApi.create(data),
 *     delete: (id) => poolsApi.delete(id),
 *   })
 *   onMounted(crud.load)
 *
 *   // In template:
 *   // <button @click="crud.openCreate">New</button>
 *   // <button @click="crud.remove(item.id)">Delete</button>
 */
import { ref } from 'vue'

export interface UseCRUDOptions<T, C = unknown, U = unknown> {
  load: () => Promise<T[]>
  create?: (data: C) => Promise<unknown>
  update?: (id: string, data: U) => Promise<unknown>
  delete?: (id: string) => Promise<unknown>
  /** Confirmation message before delete. Return false to cancel. */
  confirmDelete?: (item: T) => string | false
}

function useCRUD<T extends { id: string }, C = unknown, U = unknown>(
  options: UseCRUDOptions<T, C, U>,
) {
  const items = ref<T[]>([])
  const loading = ref(false)
  const showCreate = ref(false)
  const showEdit = ref(false)
  const editingItem = ref<T | null>(null)
  const formData = ref<C | U>({} as C)

  async function load() {
    loading.value = true
    try {
      items.value = await options.load()
    } catch(e) {
      items.value = []
    } finally {
      loading.value = false
    }
  }

  function openCreate() {
    formData.value = {} as C
    showCreate.value = true
  }

  async function doCreate() {
    if (!options.create) return
    await options.create(formData.value as C)
    showCreate.value = false
    await load()
  }

  function openEdit(item: T) {
    editingItem.value = item
    formData.value = { ...item } as unknown as U
    showEdit.value = true
  }

  async function doUpdate() {
    if (!options.update || !editingItem.value) return
    await options.update(editingItem.value.id, formData.value as U)
    showEdit.value = false
    editingItem.value = null
    await load()
  }

  async function remove(item: T) {
    if (!options.delete) return
    const msg = options.confirmDelete?.(item)
    if (msg === false) return
    if (msg && !confirm(msg)) return
    await options.delete(item.id)
    await load()
  }

  function cancelCreate() {
    showCreate.value = false
  }

  function cancelEdit() {
    showEdit.value = false
    editingItem.value = null
  }

  return {
    items, loading,
    showCreate, showEdit, editingItem, formData,
    load, openCreate, doCreate, cancelCreate,
    openEdit, doUpdate, cancelEdit,
    remove,
  }
}
export { useCRUD }
