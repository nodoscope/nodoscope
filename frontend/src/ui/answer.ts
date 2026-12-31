import { useEffect, useState } from 'react'
import { explain, type Refused } from '../api/ask'

type Answer<T> = { value: T | null; trouble: Refused | null }

const NOTHING = { value: null, trouble: null }

/**
 * The answer to the latest question. The one before stays until the new one is there, so that nothing flickers.
 * `key` says which question it is. null: there is none.
 */
export function useAnswer<T>(key: string | null, ask: () => Promise<T>): Answer<T> {
  const [answer, setAnswer] = useState<Answer<T>>(NOTHING)
  // biome-ignore lint/correctness/useExhaustiveDependencies: the key stands for everything that the question depends on
  useEffect(() => {
    if (key === null) {
      setAnswer(NOTHING)
      return
    }
    let outdated = false
    ask().then(
      (value) => outdated || setAnswer({ value, trouble: null }),
      (problem) => outdated || setAnswer({ value: null, trouble: explain(problem) }),
    )
    return () => {
      outdated = true
    }
  }, [key])
  return answer
}
