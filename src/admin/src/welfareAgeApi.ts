import { ApiError } from './api'
import type { AdminApi } from './api'

export const ageStates = ['pending', 'approved', 'rejected', 'unusable'] as const
export type AgeState = typeof ageStates[number]
export type AgeReview = Exclude<AgeState, 'unusable'>
export type AgeGroup = { evidence: string[]; applicant_min_age: number | null; applicant_max_age: number | null; other_person_age: string | null; other_conditions: string | null }
export type AgeRange = { start: number; end: number }
export type AgeReading = {
  id: string; version: number; title: string; target_text: string; services: number;
  groups: AgeGroup[] | null; problems: string[]; error: string | null; model: string | null;
  reader_version: string; read_at: string; review_status: AgeReview; reviewed_at: string | null; hidden_ages: AgeRange[]
  added_ages: AgeRange[]; score_changed_ages: AgeRange[]
}
export type AgePage = { items: AgeReading[]; total: number; limit: number; offset: number }
export type AgeFilter = { state: AgeState; q?: string; hides_only: boolean; offset: number }
const root = '/api/v1/admin/welfare-ages'
const reviews: readonly string[] = ['pending', 'approved', 'rejected']
const invalid = () => new ApiError(0, '나이 조건 검수 응답을 확인하지 못했습니다. 다시 조회해 주세요.', true)
function object(value: unknown): Record<string, unknown> { if (!value || typeof value !== 'object' || Array.isArray(value)) throw invalid(); return value as Record<string, unknown> }
function text(value: unknown): string { if (typeof value !== 'string') throw invalid(); return value }
function optional(value: unknown): string | null { return value === null ? null : text(value) }
function id(value: unknown): string { const v = text(value); if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v)) throw invalid(); return v }
function natural(value: unknown): number { if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw invalid(); return value }
function age(value: unknown): number | null { return value === null ? null : natural(value) }
function instant(value: unknown): string { const v = text(value); if (!/(Z|[+-]\d{2}:\d{2})$/.test(v) || !Number.isFinite(Date.parse(v))) throw invalid(); return v }
function list<T>(value: unknown, parse: (v: unknown) => T): T[] { if (!Array.isArray(value)) throw invalid(); return value.map(parse) }
function group(value: unknown): AgeGroup {
  const r = object(value)
  return { evidence: list(r.evidence, text), applicant_min_age: age(r.applicant_min_age), applicant_max_age: age(r.applicant_max_age), other_person_age: optional(r.other_person_age), other_conditions: optional(r.other_conditions) }
}
function range(value: unknown): AgeRange {
  const r = object(value)
  const start = natural(r.start), end = natural(r.end)
  if (start > end || end > 120) throw invalid()
  return { start, end }
}
function reading(value: unknown): AgeReading {
  const r = object(value); const status = text(r.review_status)
  if (!reviews.includes(status) || natural(r.version) < 1) throw invalid()
  return {
    id: id(r.id), version: natural(r.version), title: text(r.title), target_text: text(r.target_text), services: natural(r.services),
    groups: r.groups === null ? null : list(r.groups, group), problems: list(r.problems, text), error: optional(r.error), model: optional(r.model),
    reader_version: text(r.reader_version), read_at: instant(r.read_at), review_status: status as AgeReview,
    reviewed_at: r.reviewed_at === null ? null : instant(r.reviewed_at), hidden_ages: list(r.hidden_ages, range),
    added_ages: list(r.added_ages, range), score_changed_ages: list(r.score_changed_ages, range),
  }
}
function page(value: unknown): AgePage { const r = object(value); if (natural(r.limit) === 0) throw invalid(); return { items: list(r.items, reading), total: natural(r.total), offset: natural(r.offset), limit: natural(r.limit) } }

export function createWelfareAgeApi(api: Pick<AdminApi, 'requestJson'>, token: string) {
  async function request(path: string, method = 'GET', body?: unknown, signal?: AbortSignal) {
    return object(await api.requestJson<unknown>(path, { method, signal, headers: { Authorization: `Bearer ${token}`, ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) })).data
  }
  return {
    async list(filter: AgeFilter, signal?: AbortSignal) {
      if (!ageStates.includes(filter.state)) throw invalid()
      const query = new URLSearchParams({ state: filter.state, hides_only: String(filter.hides_only), offset: String(filter.offset), limit: '20' })
      if (filter.q?.trim()) query.set('q', filter.q.trim())
      return page(await request(`${root}?${query}`, 'GET', undefined, signal))
    },
    async review(row: AgeReading, status: AgeReview, signal?: AbortSignal) {
      return reading(await request(`${root}/${id(row.id)}/review`, 'POST', { expected_version: row.version, status }, signal))
    },
  }
}
