import { lazy, Suspense } from 'react'
import { NavLink, Route, Routes, useLocation } from 'react-router'
import { EntityDrawer } from './components/EntityDrawer'
import { FlagsPage } from './pages/FlagsPage'
import { QuickAddPage } from './pages/QuickAddPage'
import { SearchPage } from './pages/SearchPage'
import { WebsitesPage } from './pages/WebsitesPage'

// MapLibre is most of the bundle, so the map view loads only when visited.
const MapPage = lazy(() => import('./pages/MapPage').then((m) => ({ default: m.MapPage })))

export function App() {
  const { pathname, search } = useLocation()
  // Search and map share their filters, so moving between them keeps the query string.
  const sharedSearch = pathname === '/' || pathname === '/map' ? search : ''
  return (
    <>
      <header className="top">
        <span className="brand">maker-map</span>
        <nav aria-label="Main">
          <NavLink to={{ pathname: '/', search: sharedSearch }} end>
            Search
          </NavLink>
          <NavLink to="/websites">Websites</NavLink>
          <NavLink to={{ pathname: '/map', search: sharedSearch }}>Map</NavLink>
          <NavLink to="/quick-add">Quick-Add</NavLink>
          <NavLink to="/flags">Flags</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/websites" element={<WebsitesPage />} />
          <Route
            path="/map"
            element={
              <Suspense fallback={<p role="status">Loading map…</p>}>
                <MapPage />
              </Suspense>
            }
          />
          <Route path="/quick-add" element={<QuickAddPage />} />
          <Route path="/flags" element={<FlagsPage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
      <EntityDrawer />
    </>
  )
}
