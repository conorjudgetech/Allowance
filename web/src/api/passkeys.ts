import { startAuthentication, startRegistration } from '@simplewebauthn/browser'
import { api, ApiError } from './client'

export async function signUp(name: string) {
  const { public_key } = await api.registerOptions(name)
  return api.registerVerify(await startRegistration({ optionsJSON: public_key }))
}

export async function signIn() {
  const { public_key } = await api.loginOptions()
  return api.loginVerify(await startAuthentication({ optionsJSON: public_key }))
}

export function whatWentWrong(e: unknown): string {
  if (e instanceof ApiError)
    return (e.problem.errors?.length ?? 0) > 1 ? e.problem.errors!.join(' ') : e.message
  if (e instanceof Error && e.name === 'NotAllowedError')
    return 'The passkey was not used, so nothing changed.'
  console.error(e)
  return 'Something went wrong, so nothing changed.'
}
