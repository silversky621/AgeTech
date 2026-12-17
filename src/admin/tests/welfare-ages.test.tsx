import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { createAdminApi } from '../src/api'
import { createWelfareAgeApi } from '../src/welfareAgeApi'
import type { AgeReading } from '../src/welfareAgeApi'
import WelfareAges from '../src/components/WelfareAges'

const key = '00000000-0000-4000-8000-000000000001'
const actor = '00000000-0000-4000-8000-000000000003'
const token = 'A'.repeat(43)
const root = '/api/v1/admin/welfare-ages'
const initial = (): AgeReading => ({
  id: key, version: 1, title: '장수수당', target_text: '1) 지원대상 - 만 85세 이상 어르신 2) 선정기준 - 1년 이상 거주', services: 2,
  groups: [{ evidence: ['만 85세 이상 어르신'], applicant_min_age: 85, applicant_max_age: null, other_person_age: null, other_conditions: null }],
  problems: [], error: null, model: 'gemini-3.5-flash-lite', reader_version: 'welfare-age-ai-v2', read_at: '2026-12-16T03:30:00Z',
  review_status: 'pending', reviewed_at: null, hidden_ages: [{ start: 65, end: 84 }],
  added_ages: [], score_changed_ages: [{ start: 85, end: 120 }],
})
const page = (items: unknown[]) => ({ items, total: items.length, limit: 20, offset: 0 })
const reply = (data: unknown, status = 200) => new Response(JSON.stringify({ data, meta: { request_id: actor } }), { status })
function fixture(start = initial()) {
  let row = start
  const send = vi.fn<typeof fetch>().mockImplementation(async (_url, options) => {
    if (options?.method === 'POST') {
      const body = JSON.parse(options.body as string)
      row = { ...row, version: row.version + 1, review_status: body.status, reviewed_at: body.status === 'pending' ? null : '2026-12-16T05:00:00Z' }
      return reply(row)
    }
    return reply(page([row]))
  })
  const api = createAdminApi('https://example.test', send)
  const connection = { api, session: { token, userId: actor, expiresAt: '2099-01-01T00:00:00Z' }, invalidate: vi.fn(), logout: vi.fn() }
  return { send, api, show: () => render(<WelfareAges connection={connection} />) }
}
const posts = (send: ReturnType<typeof fixture>['send']) => send.mock.calls.filter(call => call[1]?.method === 'POST')

it('adapter sends filters, token and the expected version; rejects malformed replies and ids', async () => {
  const { api, send } = fixture(); const ages = createWelfareAgeApi(api, token)
  await ages.list({ state: 'unusable', hides_only: true, q: ' 장수 ', offset: 20 })
  expect(Object.fromEntries(new URL(send.mock.calls[0][0].toString()).searchParams)).toEqual({ state: 'unusable', hides_only: 'true', q: '장수', offset: '20', limit: '20' })
  expect((send.mock.calls[0][1]?.headers as Headers).get('Authorization')).toBe(`Bearer ${token}`)
  await ages.review(initial(), 'approved')
  expect(new URL(send.mock.calls[1][0].toString()).pathname).toBe(`${root}/${key}/review`)
  expect(JSON.parse(send.mock.calls[1][1]!.body as string)).toEqual({ expected_version: 1, status: 'approved' })
  await expect(ages.review({ ...initial(), id: '../../elsewhere' }, 'approved')).rejects.toThrow()
  send.mockResolvedValueOnce(reply(page([{ ...initial(), review_status: 'published' }])))
  await expect(ages.list({ state: 'pending', hides_only: false, offset: 0 })).rejects.toThrow()
  send.mockResolvedValueOnce(reply(page([{ ...initial(), hidden_ages: [{ start: 64, end: 60 }] }])))
  await expect(ages.list({ state: 'pending', hides_only: false, offset: 0 })).rejects.toThrow()
})

it('shows the source text, the reading and the ages an approval hides; approval needs confirmation', async () => {
  const f = fixture(); f.show()
  fireEvent.click(await screen.findByRole('button', { name: /장수수당/ }))
  expect(screen.getByText('85세 이상')).toBeTruthy()
  expect(screen.getByText('근거: “만 85세 이상 어르신”')).toBeTruthy()
  expect(screen.getByText('추천 후보에서 빠짐 · 65~84세')).toBeTruthy()
  expect(screen.getByText('추천 점수 변동 · 85~120세')).toBeTruthy()
  expect(screen.getByText(/사업별로 적용 나이가 다를 수/)).toBeTruthy()
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  fireEvent.click(screen.getByRole('button', { name: '승인' }))
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('65~84세'))
  expect(posts(f.send)).toHaveLength(0)
  confirm.mockReturnValue(true)
  fireEvent.click(screen.getByRole('button', { name: '승인' }))
  await screen.findByText('검수 결과를 기록했습니다: 승인')
  expect(posts(f.send)).toHaveLength(1)
  expect((screen.getByRole('button', { name: '승인' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '검수 대기로 되돌리기' }))
  await screen.findByText('검수 결과를 기록했습니다: 검수 대기')
  expect(JSON.parse(posts(f.send)[1][1]!.body as string)).toEqual({ expected_version: 2, status: 'pending' })
})

it('shows additions and score changes when no age loses a candidate', async () => {
  const f = fixture({ ...initial(), hidden_ages: [], added_ages: [{ start: 39, end: 39 }] }); f.show()
  fireEvent.click(await screen.findByRole('button', { name: /후보 추가 39세/ }))
  expect(screen.getByText('추천 후보에서 빠짐 · 없음')).toBeTruthy()
  expect(screen.getByText('추천 후보에 추가 · 39세')).toBeTruthy()
  expect(screen.getByText('추천 점수 변동 · 85~120세')).toBeTruthy()
  expect(screen.queryByText(/추천 이유만/)).toBeNull()
})

it('a failed reading is shown but cannot be reviewed', async () => {
  const f = fixture({ ...initial(), groups: null, error: 'invalid', hidden_ages: [] }); f.show()
  fireEvent.click(await screen.findByRole('button', { name: /장수수당/ }))
  expect(screen.getByText(/답 형식이 맞지 않음/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '승인' })).toBeNull()
  expect(posts(f.send)).toHaveLength(0)
})
