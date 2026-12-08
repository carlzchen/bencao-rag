<script setup>
defineProps({ mark: String, title: String, desc: String })
</script>

<template>
  <header class="section-head">
    <div class="section-mark">{{ mark }}</div>
    <div class="section-titles">
      <h2>{{ title }}</h2>
      <p v-if="desc">{{ desc }}</p>
    </div>
    <div class="section-extra"><slot /></div>
  </header>
</template>
