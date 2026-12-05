import type { ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { Icon } from './Icon'

// 화면 틀: 하단 탭 3개(규칙·알림 내역·설정). 데스크톱도 같은 1열을 가운데 두고 탭은 아래 그대로.
// '규칙' 탭은 하위 화면(지금 열린 회차, 규칙 만들기·고치기)에서도 켜 둔다.
export function Layout() {
  const { pathname } = useLocation()
  const inRules = pathname === '/' || pathname.startsWith('/open') || pathname.startsWith('/rules')
  const inSettings = pathname.startsWith('/settings') || pathname.startsWith('/admin')
  return (
    <div className="app">
      <a className="skip" href="#main">
        본문으로 건너뛰기
      </a>
      <div className="app__main" id="main">
        <Outlet />
      </div>
      <nav className="tabs" aria-label="주요 화면">
        <Link to="/" className={`tabs__item${inRules ? ' active' : ''}`} aria-current={inRules ? 'page' : undefined}>
          <Icon name="list" size={26} />
          규칙
        </Link>
        <NavLink to="/history" className="tabs__item">
          <Icon name="bell" size={26} />
          알림 내역
        </NavLink>
        <NavLink to="/settings" className={`tabs__item${inSettings ? ' active' : ''}`}>
          <Icon name="gear" size={26} />
          설정
        </NavLink>
      </nav>
    </div>
  )
}

/** 청록 머리 띠: 최상위 화면(규칙 목록 등). */
export function ShellHeader({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  return (
    <header className="shell">
      <div className="shell__top">
        <h1 className="shell__title">{title}</h1>
        {action}
      </div>
      {children}
    </header>
  )
}

/** 하위 화면 머리: 뒤로 가기 + 큰 제목(바탕 위). */
export function PageHeader({ title, back, backLabel = '규칙', children }: { title: string; back?: string; backLabel?: string; children?: ReactNode }) {
  return (
    <header className="page-head">
      {back && (
        <Link className="page-head__back" to={back}>
          <Icon name="chevronLeft" size={22} />
          {backLabel}
        </Link>
      )}
      <h1 className="page-head__title">{title}</h1>
      {children}
    </header>
  )
}

export function Banner({ tone = 'info', icon, children }: { tone?: 'info' | 'danger'; icon?: 'warning' | 'question' | 'clock'; children: ReactNode }) {
  return (
    <div className={`banner banner--${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      {icon && <Icon name={icon} size={20} />}
      <div>{children}</div>
    </div>
  )
}
