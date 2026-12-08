import { createRouter, createWebHistory } from 'vue-router'
import SearchView from '../views/SearchView.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: SearchView, meta: { title: '寻药' } },
    { path: '/bencao', component: () => import('../views/EncyclopediaView.vue'), meta: { title: '图鉴' } },
    { path: '/ingest', component: () => import('../views/IngestView.vue'), meta: { title: '采药' } },
    { path: '/graph', component: () => import('../views/GraphView.vue'), meta: { title: '经络' } },
    { path: '/evaluate', component: () => import('../views/EvaluateView.vue'), meta: { title: '校勘' } },
    { path: '/courier', component: () => import('../views/CourierView.vue'), meta: { title: '驿传' } },
    { path: '/cabinet', component: () => import('../views/CabinetView.vue'), meta: { title: '药柜' } },
    { path: '/eagle', component: () => import('../views/EagleView.vue'), meta: { title: '鹰眼' } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
