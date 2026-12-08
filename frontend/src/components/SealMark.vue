<script setup>
defineProps({
  size: { type: Number, default: 58 },
  chars: { type: Array, default: () => ['本', '草', '智', '库'] },
})
// 印泥边缘的毛糙感用 SVG 位移滤镜实现，id 需唯一
const fid = `rough-${Math.random().toString(36).slice(2, 8)}`
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 64 64" role="img" aria-label="本草智库">
    <defs>
      <filter :id="fid" x="-10%" y="-10%" width="120%" height="120%">
        <feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves="2" seed="7" result="n" />
        <feDisplacementMap in="SourceGraphic" in2="n" scale="2.4" />
      </filter>
    </defs>
    <g :filter="`url(#${fid})`">
      <rect x="3" y="3" width="58" height="58" rx="7" fill="#B3372E" />
      <rect x="7.5" y="7.5" width="49" height="49" rx="4" fill="none" stroke="#F6EBDD" stroke-width="1.6" />
      <line x1="32" y1="11" x2="32" y2="53" stroke="#F6EBDD" stroke-width="1" opacity=".55" />
      <!-- 印文自右向左、自上而下读：本草 / 智库 -->
      <g fill="#F6EBDD" font-family='"Kaiti SC","STKaiti","KaiTi",serif' font-weight="700" font-size="19" text-anchor="middle">
        <text x="44" y="29">{{ chars[0] }}</text>
        <text x="44" y="51">{{ chars[1] }}</text>
        <text x="20" y="29">{{ chars[2] }}</text>
        <text x="20" y="51">{{ chars[3] }}</text>
      </g>
    </g>
  </svg>
</template>
