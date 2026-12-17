import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError } from '../api'
import { ageStates, createWelfareAgeApi } from '../welfareAgeApi'
import type { AgeFilter, AgeGroup, AgePage, AgeRange, AgeReading, AgeReview, AgeState } from '../welfareAgeApi'
import type { AdminConnection } from './AccessBoundary'
import StatusMessage from './StatusMessage'

const states: Record<AgeState, string> = { pending: '검수 대기', approved: '승인', rejected: '거절', unusable: '자동 검증 실패' }
const failures: Record<string, string> = { unavailable: 'AI 연결 실패', incomplete: '답이 중간에 끊김', invalid: '답 형식이 맞지 않음', oversized: '답이 너무 김' }
const time = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', dateStyle: 'medium', timeStyle: 'short' })
const errorMessage = (e: unknown) => e instanceof ApiError ? e.message : '나이 조건 검수를 처리하지 못했습니다.'
function ageText({ applicant_min_age: low, applicant_max_age: high }: AgeGroup) {
  if (low === null && high === null) return '본인 나이 조건 없음'
  if (low === null) return `${high}세 이하`
  if (high === null) return `${low}세 이상`
  return `${low}~${high}세`
}
const ranges = (ages: AgeRange[]) => ages.map(r => r.start === r.end ? `${r.start}세` : `${r.start}~${r.end}세`).join(', ')
const usable = (row: AgeReading) => row.groups !== null && row.problems.length === 0

function impact(row: AgeReading) {
  if (!usable(row)) return '검수 불가'
  if (row.hidden_ages.length) return `승인 시 숨김 ${ranges(row.hidden_ages)}`
  if (row.added_ages.length) return `후보 추가 ${ranges(row.added_ages)}`
  if (row.score_changed_ages.length) return '추천 점수 변동'
  return '후보·점수 변동 없음'
}

export default function WelfareAges({ connection }: { connection: AdminConnection }) {
  const api = useMemo(() => createWelfareAgeApi(connection.api, connection.session.token), [connection.api, connection.session.token])
  const [filter, setFilter] = useState<AgeFilter>({ state: 'pending', hides_only: false, offset: 0 })
  const [state, setState] = useState<AgeState>('pending')
  const [query, setQuery] = useState('')
  const [hidesOnly, setHidesOnly] = useState(false)
  const [selection, setSelection] = useState<AgeReading | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [result, setResult] = useState<{ data?: AgePage; error?: string; loading: boolean }>({ loading: true })
  const { invalidate, session } = connection
  useEffect(() => {
    const controller = new AbortController()
    api.list(filter, controller.signal).then(data => { if (!controller.signal.aborted) setResult({ data, loading: false }) }).catch((e: unknown) => {
      if (controller.signal.aborted) return
      if (e instanceof ApiError && [401, 403].includes(e.status)) { invalidate(session.token, e.message); return }
      setResult({ error: errorMessage(e), loading: false })
    })
    return () => controller.abort()
  }, [api, filter, refresh, invalidate, session.token])
  function reload() { setResult({ loading: true }); setRefresh(n => n + 1) }
  function search(e: FormEvent) { e.preventDefault(); setResult({ loading: true }); setSelection(null); setFilter({ state, q: query.trim(), hides_only: hidesOnly, offset: 0 }) }
  function move(offset: number) { setResult({ loading: true }); setFilter({ ...filter, offset }) }
  return <div className="guide-workspace">
    <section className="card" aria-labelledby="ages-list-title">
      <h3 id="ages-list-title">복지 나이 조건 검수</h3>
      <p>승인한 정리만 앱의 복지 추천에 쓰입니다. 지원 대상 원문과 나이 조건이 다르면 거절해 주세요. 숨김 나이는 승인으로 추천 후보에서 새로 빠지는 나이입니다.</p>
      <form className="collection-filters" onSubmit={search}>
        <label>검수 상태<select value={state} onChange={e => setState(e.target.value as AgeState)}>{ageStates.map(k => <option key={k} value={k}>{states[k]}</option>)}</select></label>
        <label>사업명 검색<input value={query} maxLength={100} onChange={e => setQuery(e.target.value)} /></label>
        <label><input type="checkbox" checked={hidesOnly} onChange={e => setHidesOnly(e.target.checked)} />숨김 나이가 있는 것만</label>
        <button className="retry-button" type="submit">나이 정리 조회</button><button className="secondary-button" type="button" onClick={reload}>목록 새로고침</button>
      </form>
      {result.loading ? <StatusMessage status="loading" /> : result.error ? <StatusMessage status="error" message={result.error} onRetry={reload} /> : result.data && <>
        <p role="status">{states[filter.state]} {result.data.total}건</p>
        {!result.data.items.length ? <StatusMessage status="empty" message="조건에 맞는 나이 정리가 없습니다." /> : <ul className="guide-list">{result.data.items.map(row => <li key={row.id}><button className="guide-select" aria-pressed={selection?.id === row.id} onClick={() => setSelection(row)}><strong>{row.title}</strong><span>{impact(row)}</span><small>사업 {row.services}개 · {row.groups ? `갈래 ${row.groups.length}개` : '정리 실패'}</small></button></li>)}</ul>}
        <div className="pagination"><button className="secondary-button" disabled={filter.offset === 0} onClick={() => move(Math.max(0, filter.offset - 20))}>나이 정리 이전 페이지</button><button className="secondary-button" disabled={filter.offset + 20 >= result.data.total || filter.offset >= 10000} onClick={() => move(filter.offset + 20)}>나이 정리 다음 페이지</button></div>
      </>}
    </section>
    {selection && <AgeDetail key={selection.id} api={api} initial={selection} connection={connection} onSaved={saved => { setSelection(saved); reload() }} onClose={() => setSelection(null)} />}
  </div>
}

function AgeDetail({ api, initial, connection, onSaved, onClose }: { api: ReturnType<typeof createWelfareAgeApi>; initial: AgeReading; connection: AdminConnection; onSaved: (row: AgeReading) => void; onClose: () => void }) {
  const [row, setRow] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const mutation = useRef<AbortController | null>(null)
  const sending = useRef(false)
  const { session, invalidate } = connection
  useEffect(() => () => mutation.current?.abort(), [])
  async function decide(status: AgeReview) {
    if (sending.current) return
    if (status === 'approved' && row.hidden_ages.length && !window.confirm(`승인하면 ${ranges(row.hidden_ages)} 이용자의 추천 후보에서 해당 사업이 빠집니다. 승인할까요?`)) return
    sending.current = true; setBusy(true); setError(''); setNotice('')
    const controller = mutation.current = new AbortController()
    try {
      const saved = await api.review(row, status, controller.signal)
      if (controller.signal.aborted) return
      setRow(saved); setNotice(`검수 결과를 기록했습니다: ${states[saved.review_status]}`); onSaved(saved)
    } catch (e) {
      if (controller.signal.aborted) return
      if (e instanceof ApiError && [401, 403].includes(e.status)) { invalidate(session.token, e.message); return }
      setError(`${errorMessage(e)} 목록을 새로고침해 최신 정리를 다시 열어 주세요.`)
    } finally { if (!controller.signal.aborted) { sending.current = false; setBusy(false) } }
  }
  return <section className="card" aria-labelledby="age-detail-title">
    <div className="guide-toolbar"><h3 id="age-detail-title">나이 정리 상세</h3><button className="secondary-button" disabled={busy} onClick={onClose}>상세 닫기</button></div>
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <h4>{row.title}</h4>
    <p>현재 {usable(row) ? states[row.review_status] : states.unusable}{row.reviewed_at ? ` · ${time.format(new Date(row.reviewed_at))}` : ''} · 같은 글의 사업 {row.services}개 · 정리 {time.format(new Date(row.read_at))} ({row.model ?? '모델 기록 없음'})</p>
    {usable(row) && <>
      <h4>승인 전후 비교</h4>
      <p>지역과 신청 기간이 맞는 경우를 기준으로 0~120세를 비교합니다. 추천 점수가 바뀌면 노출 순서가 달라질 수 있습니다.</p>
      {row.services > 1 && <p>같은 글을 쓰는 사업 중 하나라도 바뀌는 나이를 표시합니다. 사업별로 적용 나이가 다를 수 있습니다.</p>}
      <ul>
        <li>추천 후보에서 빠짐 · {ranges(row.hidden_ages) || '없음'}</li>
        <li>추천 후보에 추가 · {ranges(row.added_ages) || '없음'}</li>
        <li>추천 점수 변동 · {ranges(row.score_changed_ages) || '없음'}</li>
      </ul>
    </>}
    <h4>지원 대상 원문</h4><pre className="quality-value">{row.target_text}</pre>
    <h4>AI 정리</h4>
    {row.groups ? <ol>{row.groups.map((g, i) => <li key={i}>
      <strong>{ageText(g)}</strong>{g.other_person_age && <span> · 다른 사람 나이: {g.other_person_age}</span>}{g.other_conditions && <span> · 그 밖의 조건: {g.other_conditions}</span>}
      <ul>{g.evidence.map((piece, j) => <li key={j}>근거: “{piece}”</li>)}</ul>
    </li>)}</ol> : <p>정리하지 못했습니다({failures[row.error ?? ''] ?? row.error}). 실패한 글은 다른 날 3번까지 다시 읽습니다.</p>}
    {row.problems.length > 0 && <><h4>자동 검증 문제</h4><ul>{row.problems.map(p => <li key={p}>{p}</li>)}</ul></>}
    {usable(row) ? <div className="guide-actions">
      <button className="retry-button" disabled={busy || row.review_status === 'approved'} onClick={() => decide('approved')}>승인</button>
      <button className="secondary-button" disabled={busy || row.review_status === 'rejected'} onClick={() => decide('rejected')}>거절</button>
      <button className="secondary-button" disabled={busy || row.review_status === 'pending'} onClick={() => decide('pending')}>검수 대기로 되돌리기</button>
    </div> : <p>자동 검증을 통과하지 못해 검수할 수 없고, 추천에도 쓰지 않습니다.</p>}
  </section>
}
