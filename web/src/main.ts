import 'ol/ol.css'
import './styles/view.css'
import './styles/analysis.css'
import './styles/display.css'
import './styles/management.css'
import { icons } from './ui/icons'
import { init, bootError } from './app'

icons()
init().catch((error) => bootError(error.message))
