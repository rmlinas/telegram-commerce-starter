<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  page: number
  pageSize: number
  total: number
  testId: string
  busy?: boolean
}>(), { busy: false })

const emit = defineEmits<{ change: [page: number] }>()
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))

function change(page: number) {
  if (!props.busy && page >= 1 && page <= pageCount.value && page !== props.page) emit('change', page)
}
</script>

<template>
  <nav class="checkout-actions pagination" :aria-label="`Pagination: ${total} items`" :data-testid="testId">
    <button
      class="button secondary"
      type="button"
      :disabled="busy || page <= 1"
      :data-testid="`${testId}-previous`"
      @click="change(page - 1)"
    >
      Previous
    </button>
    <span class="stock-note" :data-testid="`${testId}-status`">Page {{ page }} of {{ pageCount }} · {{ total }} items</span>
    <button
      class="button secondary"
      type="button"
      :disabled="busy || page >= pageCount"
      :data-testid="`${testId}-next`"
      @click="change(page + 1)"
    >
      Next
    </button>
  </nav>
</template>
