import 'ol/ol.css'
import './styles/view.css'
import './styles/analysis.css'
import './styles/display.css'
import './styles/management.css'
import './styles/themes.css'
import './styles/controls.css'
import './styles/workspace.css'
import './styles/appearance.css'
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

createApp(App).use(createPinia()).mount('#app')
