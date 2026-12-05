import { useEffect, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { getToken, setUnauthorizedHandler } from './api'
import { Admin } from './pages/Admin'
import { Layout } from './components/Layout'
import { History } from './pages/History'
import { Login } from './pages/Login'
import { OpenNow } from './pages/OpenNow'
import { RuleEditor } from './pages/RuleEditor'
import { Rules } from './pages/Rules'
import { Settings } from './pages/Settings'

function RequireAuth({ children }: { children: ReactNode }) {
  const loc = useLocation()
  if (!getToken()) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname)}`} replace />
  return <>{children}</>
}

function UnauthorizedRedirect() {
  const nav = useNavigate()
  useEffect(() => setUnauthorizedHandler(() => nav('/login', { replace: true })), [nav])
  return null
}

export default function App() {
  return (
    <BrowserRouter>
      <UnauthorizedRedirect />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          element={
            <RequireAuth>
              <Layout />
            </RequireAuth>
          }
        >
          <Route index element={<Rules />} />
          <Route path="open" element={<OpenNow />} />
          <Route path="rules/new" element={<RuleEditor />} />
          <Route path="rules/:id" element={<RuleEditor />} />
          <Route path="history" element={<History />} />
          <Route path="settings" element={<Settings />} />
          <Route path="admin" element={<Admin />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
