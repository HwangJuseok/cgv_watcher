import { useState } from 'react'
import type { OpenGroup } from '../types'
import { dateShort, dawnOf, hhmm, isNextDay } from '../format'
import { Icon } from './Icon'

// 열린 날의 회차 시각. 기본은 가장 이른 열린 날 하루만 펼치고 나머지는 "n일 더 보기"로 접는다.
// 묶음마다 첫 회차만 큰 숫자, 나머지는 한 단계 작게(숫자 크기 대비로 위계).
// 예매 링크가 아직 CGV 첫 화면이라 시각은 링크로 만들지 않고, 끝에 "CGV에서 예매" 링크 하나만 둔다.
export function TimeList({ groups, showWhere, expandAll = false }: { groups: OpenGroup[]; showWhere: boolean; expandAll?: boolean }) {
  const [open, setOpen] = useState(false)
  const byDate = new Map<string, OpenGroup[]>()
  for (const g of groups) byDate.set(g.scn_date, [...(byDate.get(g.scn_date) ?? []), g])
  const dates = [...byDate.keys()].sort()
  const shown = expandAll || open ? dates : dates.slice(0, 1)
  const url = groups.find((g) => g.booking_url)?.booking_url
  return (
    <div className="times">
      {shown.map((d) => (
        <div className="times__day" key={d}>
          <p className="times__date">{dateShort(d)}</p>
          <div className="times__groups">
            {byDate.get(d)!.map((g) => (
              <div className="times__group" key={`${g.movie_no}-${g.theater_code}-${g.screen_type}`}>
                {showWhere && (
                  <p className="times__where">
                    {g.movie_name} · {g.theater_name} · {g.screen_label}
                  </p>
                )}
                <ul className="times__list">
                  {g.showtimes.map((s, i) => (
                    <li key={s.start_tm + (s.screen_name ?? '')} className={`time${i === 0 ? ' time--lead' : ''}`}>
                      <span className="time__clock">
                        {hhmm(s.start_tm)}
                        {isNextDay(s.start_tm) && <span className="next-day">{dawnOf(d)}</span>}
                      </span>
                      <span className="time__seats">잔여 {s.free_seats}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      ))}
      <div className="times__foot">
        {dates.length > shown.length ? (
          <button className="link-btn" onClick={() => setOpen(true)} aria-expanded={false}>
            열린 날 {dates.length - shown.length}일 더 보기
          </button>
        ) : open && !expandAll ? (
          <button className="link-btn" onClick={() => setOpen(false)} aria-expanded>
            접기
          </button>
        ) : (
          <span />
        )}
        {url && (
          <a className="times__book" href={url} target="_blank" rel="noreferrer">
            CGV에서 예매
            <Icon name="arrowRight" size={18} />
          </a>
        )}
      </div>
    </div>
  )
}
