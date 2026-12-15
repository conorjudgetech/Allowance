import { useState } from 'react'
import { refresh } from '../api/live'
import { whatWentWrong } from '../api/passkeys'

export function useAction() {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const run = (fn: () => Promise<unknown>) => async () => {
    setBusy(true)
    setProblem('')
    try {
      await fn()
      refresh()
    } catch (e) {
      setProblem(whatWentWrong(e))
    } finally {
      setBusy(false)
    }
  }
  return { busy, problem, setProblem, run }
}

export const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches
