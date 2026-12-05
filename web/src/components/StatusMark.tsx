import type { Rule } from '../types'
import { clock } from '../format'
import { Icon } from './Icon'

// 규칙 상태: 색만이 아니라 모양(꽉 찬 원·빈 원·아이콘)과 글자를 함께 쓴다(design/DESIGN.md 5장).
export function StatusMark({ rule }: { rule: Rule }) {
  const openDays = rule.days.filter((d) => d.state === 'open').length
  switch (rule.state) {
    case 'partial_open':
      return (
        <span className="status status--open">
          <span className="status__dot" aria-hidden />
          열림 {openDays}일
        </span>
      )
    case 'watching':
      return (
        <span className="status">
          <span className="status__ring" aria-hidden />
          감시 중
        </span>
      )
    case 'paused':
      return (
        <span className="status">
          <Icon name="pause" size={16} />
          일시 중지
        </span>
      )
    case 'expired':
      return <span className="status">만료</span>
    case 'blocked':
      return (
        <span className="status status--danger">
          <Icon name="warning" size={16} />
          CGV 응답 대기{rule.blocked_until ? ` · ${clock(rule.blocked_until)} 재개` : ''}
        </span>
      )
    case 'needs_review':
      return (
        <span className="status status--danger">
          <Icon name="question" size={16} />
          확인 필요
        </span>
      )
  }
}
