<script setup>
defineProps({ text: String, hint: String })
</script>

<template>
  <div class="ink-loader">
    <div class="ink-drops"><i></i><i></i><i></i></div>
    <div>
      <p class="ink-text">{{ text }}</p>
      <p v-if="hint" class="ink-hint">{{ hint }}</p>
    </div>
  </div>
</template>
