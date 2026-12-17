import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { BookOpen, CalendarDays, ChartColumn, House, LayoutGrid, MessageCircle, Settings, Users } from 'lucide-react'
import Logo from './Logo'

const links = [
  { to: '/', label: 'Today', icon: House, end: true },
  { to: '/guests', label: 'Inbox', icon: MessageCircle, end: false },
  { to: '/past-guests', label: 'Past guests', icon: Users, end: false },
  { to: '/calendar', label: 'Calendar', icon: CalendarDays, end: false },
  { to: '/books', label: 'Books', icon: BookOpen, end: false },
  { to: '/reports', label: 'Reports', icon: ChartColumn, end: false },
]
const settings = { to: '/settings', label: 'Settings', icon: Settings, end: false }

export default function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="shell">
      <header className="topbar">
        <NavLink to="/apps" className="topbar-apps" aria-label="All apps" title="All apps">
          <LayoutGrid size={18} strokeWidth={1.8} aria-hidden="true" />
        </NavLink>
        <Logo size={26} />
        <span className="topbar-name">Savannah</span>
      </header>
      <nav className="nav" aria-label="Main">
        <ul>
          {links.map(({ to, label, icon: Icon, end }) => (
            <li key={to}>
              <NavLink to={to} end={end} className="nav-link">
                <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                <span>{label}</span>
              </NavLink>
            </li>
          ))}
          <li className="nav-sep" aria-hidden="true" />
          <li>
            <NavLink to={settings.to} end={settings.end} className="nav-link">
              <Settings size={18} strokeWidth={1.8} aria-hidden="true" />
              <span>{settings.label}</span>
            </NavLink>
          </li>
        </ul>
      </nav>
      <main className="page">{children}</main>
    </div>
  )
}
