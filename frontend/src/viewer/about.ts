import { aboutImage } from '../api/artifacts'
import type { Pyramid } from '../api/contracts.gen'
import { useAnswer } from '../ui/answer'

export type About = { id: string; about: Pyramid }

/** Size, channels and place of an image, together with the id that they belong to. */
export const useAbout = (id: string | null): About | null =>
  useAnswer(id, async () => (id ? { id, about: await aboutImage(id) } : null)).value
