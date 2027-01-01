<script setup lang="ts">
defineProps<{ title?: string; message?: string }>()
</script>

<template>
  <div class="loading-state" data-testid="loading-state">
    <div class="spinner" />
    <h2>{{ title || 'Loading' }}</h2>
    <p>{{ message || 'Getting the latest store data.' }}</p>
  </div>
</template>
