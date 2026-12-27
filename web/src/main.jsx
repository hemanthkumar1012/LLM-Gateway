import { createRoot } from 'react-dom/client'
import '@fontsource-variable/bodoni-moda/opsz.css'
import '@fontsource-variable/overpass'
import './styles.css'
import './glass.css'
import App from './App'
import smoothDetails from './components/smoothDetails'

smoothDetails()
createRoot(document.getElementById('root')).render(<App />)
