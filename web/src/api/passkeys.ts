import { startAuthentication, startRegistration } from '@simplewebauthn/browser'
import { api, ApiError } from './client'
import type { Assertion } from './types'

export async function signUp(name: string) {
  const { public_key } = await api.registerOptions(name)
  return api.registerVerify(await startRegistration({ optionsJSON: public_key }))
}

export async function signIn() {
  const { public_key } = await api.loginOptions()
  return api.loginVerify(await startAuthentication({ optionsJSON: public_key }))
}

export async function stepUp(): Promise<Assertion> {
  const { public_key } = await api.stepUpOptions()
  return (await startAuthentication({ optionsJSON: public_key })) as unknown as Assertion
}

export async function approveWithPasskey(id: string, size?: string) {
  const { public_key } = await api.approvalOptions(id)
  const assertion = (await startAuthentication({ optionsJSON: public_key })) as unknown as Assertion
  return api.approve(id, assertion, size)
}

export async function withStepUp<T>(
  action: (assertion?: Assertion) => Promise<T>,
  needed = false,
): Promise<T> {
  if (needed) return action(await stepUp())
  try {
    return await action()
  } catch (e) {
    if (e instanceof ApiError && e.problem.code === 'STEP_UP_REQUIRED') return action(await stepUp())
    throw e
  }
}

export function whatWentWrong(e: unknown): string {
  if (e instanceof ApiError)
    return (e.problem.errors?.length ?? 0) > 1 ? e.problem.errors!.join(' ') : e.message
  if (e instanceof Error && e.name === 'NotAllowedError')
    return 'The passkey was not used, so nothing changed.'
  console.error(e)
  return 'Something went wrong, so nothing changed.'
}
