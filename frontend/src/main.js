import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './style.css'

router.afterEach((to) => {
  document.title = `${to.meta.title ?? '本草'} · 本草智库`
})

createApp(App).use(router).mount('#app')
