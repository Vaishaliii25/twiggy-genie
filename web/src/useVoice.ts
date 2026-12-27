import { useCallback, useEffect, useRef, useState } from 'react'

// The browser's speech recognition. TypeScript has no types for it yet.
interface Recognition {
  lang: string
  interimResults: boolean
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void
  onerror: (event: { error: string }) => void
  onend: () => void
  start: () => void
  stop: () => void
  abort: () => void
}
const { SpeechRecognition, webkitSpeechRecognition } = window as unknown as Record<
  string,
  (new () => Recognition) | undefined
>
const Recognizer = SpeechRecognition ?? webkitSpeechRecognition

const PROBLEMS: Record<string, string> = {
  'not-allowed': 'Allow the microphone in your browser to talk to Genie.',
  'service-not-allowed': 'Speech is turned off in this browser. You can still type.',
  'audio-capture': 'No microphone was found.',
  network: 'Speech needs an internet connection. You can still type.',
  'no-speech': 'Genie didn’t hear anything. Tap the microphone to try again.',
}

/** Turns one spoken message into text, and reads replies aloud. */
export function useVoice() {
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [problem, setProblem] = useState('')
  const active = useRef<Recognition | null>(null)
  // Kept here because Chrome can lose speech that nothing refers to.
  const reading = useRef<SpeechSynthesisUtterance[]>([])

  const quiet = useCallback(() => {
    window.speechSynthesis?.cancel()
    setSpeaking(false)
  }, [])

  const listen = useCallback(
    (onWords: (text: string) => void, onDone: (text: string) => void) => {
      if (!Recognizer || active.current) return
      quiet()
      // Safari only reads aloud later if speech was first started by a tap.
      window.speechSynthesis?.speak(new SpeechSynthesisUtterance(''))
      setProblem('')
      const mic = new Recognizer()
      let heard = ''
      let failed = false
      mic.lang = navigator.language.startsWith('hi') ? 'hi-IN' : 'en-IN'
      mic.interimResults = true
      mic.onresult = ({ results }) => {
        heard = Array.from(results, (result) => result[0].transcript).join('')
        onWords(heard)
      }
      mic.onerror = ({ error }) => {
        failed = true
        setProblem(PROBLEMS[error] ?? '')
      }
      mic.onend = () => {
        active.current = null
        setListening(false)
        if (!failed) onDone(heard.trim())
      }
      active.current = mic
      setListening(true)
      mic.start()
    },
    [quiet],
  )

  const stop = useCallback(() => active.current?.stop(), [])

  const speak = useCallback((text: string) => {
    const synth = window.speechSynthesis
    if (!synth) return
    synth.cancel()
    // One line at a time, as Chrome cuts off long speech.
    const parts = spoken(text).map((line) => {
      const part = new SpeechSynthesisUtterance(line)
      part.lang = /[\u0900-\u097f]/.test(line) ? 'hi-IN' : 'en-IN'
      return part
    })
    const last = parts.at(-1)
    if (!last) return
    last.onend = last.onerror = () => setSpeaking(false)
    reading.current = parts
    setSpeaking(true)
    parts.forEach((part) => synth.speak(part))
  }, [])

  useEffect(
    () => () => {
      active.current?.abort()
      window.speechSynthesis?.cancel()
    },
    [],
  )

  return { supported: !!Recognizer, listening, speaking, problem, listen, stop, speak, quiet }
}

/** The lines to read out, without formatting marks. */
function spoken(text: string) {
  return text
    .replace(/[*_`#]/g, '')
    .replace(/₹\s*([\d,]+)/g, (_, amount: string) => `${amount.replaceAll(',', '')} rupees`)
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
}
