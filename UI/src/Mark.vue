<script setup lang="ts">
import { useId } from 'vue'
import type { Source } from './model'

defineProps<{ kind: Source | 'app' | 'drive' }>()
const uid = 'ad-mark-' + useId()
</script>

<template>
  <svg class="mark" viewBox="0 0 48 48" aria-hidden="true">
    <defs>
      <linearGradient :id="uid + '-blue'" x1=".25" y1="0" x2=".7" y2="1">
        <stop stop-color="#69ddff"/><stop offset=".49" stop-color="#238bff"/><stop offset="1" stop-color="#174de3"/>
      </linearGradient>
      <linearGradient :id="uid + '-shine'" x2=".12" y2="1">
        <stop stop-color="#fff"/><stop offset=".55" stop-color="#d0e9ff"/><stop offset="1" stop-color="#8dc7ff"/>
      </linearGradient>
      <linearGradient :id="uid + '-silver'" x1="0" y1="0" x2=".3" y2="1">
        <stop stop-color="#a7b2c4"/><stop offset=".65" stop-color="#e9eef5"/><stop offset="1" stop-color="#aeb9cb"/>
      </linearGradient>
    </defs>
    <g v-if="kind === 'app'">
      <rect x="2" y="2" width="44" height="44" rx="12" :fill="'url(#'+uid+'-blue)'"/>
      <rect x="3" y="3" width="42" height="42" rx="11.5" fill="none" stroke="#fff" stroke-opacity=".4"/>
      <path d="M2 24Q18 11 46 16V25Q16 24 3 40Z" fill="#fff" opacity=".14"/>
      <g :fill="'url(#'+uid+'-shine)'" stroke="#f4fdff" stroke-width=".9" stroke-linejoin="round">
        <path d="M10 28v3.8Q10 33 12 34L22 39Q24 40 26 39L36 34Q38 33 38 31.8V28L24 34Z"/>
        <path d="M10 20v3.8Q10 25 12 26L22 31Q24 32 26 31L36 26Q38 25 38 23.8V20L24 26Z"/>
        <path d="M11 15 22 9.6Q24 8.6 26 9.6L37 15Q39 16 37 17L26 22.6Q24 23.6 22 22.6L11 17Q9 16 11 15Z"/>
      </g>
    </g>
    <g v-else-if="kind === 'drive'">
      <rect x="3.5" y="29" width="41" height="12" rx="4.2" fill="#626d80"/>
      <path d="M3.5 31 7.6 11Q8 8 11.8 8H36Q39.5 8 40.3 11L44.5 31Q45 35 40 35H7Q3 35 3.5 31Z"
        :fill="'url(#'+uid+'-silver)'" stroke="#798599" stroke-width=".9"/>
      <rect x="5.4" y="33.4" width="37.2" height="6" rx="2.8" fill="#242e40"/>
      <path d="M10 36.4H25" stroke="#9caac0" stroke-linecap="round" stroke-width="1.6"/>
      <circle cx="38" cy="36.4" r="1.5" fill="#5dfaaf"/>
      <path d="M9 12Q9 9.6 12 9.6H36Q38.5 9.6 39 12" fill="none" stroke="#fff" stroke-opacity=".7"/>
    </g>
    <g v-else-if="kind === 'codex'">
      <rect x="2" y="2" width="44" height="44" rx="12" :fill="'url(#'+uid+'-blue)'"/>
      <path d="M2.5 25C4 9 23 6 44 12Q36 0 17 3Q1 2 2.5 25Z" fill="#fff" opacity=".19"/>
      <path d="M32.4 36.6H16a8.8 8.8 0 0 1-3-17A11.6 11.6 0 0 1 35 20a8.6 8.6 0 0 1-2.6 16.6Z" fill="#fff"/>
      <path d="m17 21.7 4.7 4.4-4.7 4.1m8.4 0h5.4" stroke="#1872ea" stroke-width="2.65" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
    </g>
    <g v-else-if="kind === 'claude'">
      <rect x="2" y="2" width="44" height="44" rx="12" fill="#e8754d"/>
      <path v-for="n in 12" :key="n" d="M21.7 24 22.4 7.6 25.9 7.2 26.3 24Z"
        :transform="'rotate(' + (n * 30 - 8) + ' 24 24)'" fill="#fff5e7"/>
      <circle cx="24" cy="24" r="4" fill="#fff5e7"/>
    </g>
    <g v-else>
      <rect x="2" y="2" width="44" height="44" rx="12" fill="#8b70e8"/>
      <path d="M9 16Q9 13 12 13H19L23 17H36Q39 17 39 20V32Q39 35 36 35H12Q9 35 9 32Z" fill="#d8d3ff"/>
      <rect x="9" y="20" width="30" height="16" rx="3" fill="#fff"/>
      <path d="M20 31v-1q0-2 4-2t4 2v1" fill="#8a6ad9"/><circle cx="24" cy="25" r="2.35" fill="#8a6ad9"/>
    </g>
  </svg>
</template>
