import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff } from 'lucide-react'

interface Props {
  disabled?: boolean
  onTranscript: (text: string) => void
}

export default function VoiceInputButton({ disabled, onTranscript }: Props) {
  const [supported, setSupported] = useState(false)
  const [listening, setListening] = useState(false)
  const recognitionRef = useRef<any>(null)
  const committedRef = useRef<boolean>(false)

  useEffect(() => {
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (SpeechRec) {
      setSupported(true)
    }
    return () => {
      try {
        recognitionRef.current?.stop()
      } catch {
        // ignore
      }
    }
  }, [])

  if (!supported) return null

  const toggleListening = () => {
    if (disabled) return
    if (listening) {
      try {
        recognitionRef.current?.stop()
      } catch {
        // ignore
      }
      setListening(false)
      return
    }

    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (!SpeechRec) return

    const rec = new SpeechRec()
    rec.lang = 'vi-VN'
    rec.interimResults = false
    rec.continuous = false
    rec.maxAlternatives = 1

    committedRef.current = false

    rec.onstart = () => setListening(true)
    rec.onend = () => setListening(false)
    rec.onerror = () => setListening(false)
    rec.onresult = (event: any) => {
      // Chỉ lấy đúng kết quả cuối cùng (isFinal) từ event.resultIndex trở đi — chống lặp từ trên Chrome!
      if (committedRef.current) return
      const startIdx = typeof event.resultIndex === 'number' ? event.resultIndex : 0
      const finals: string[] = []
      for (let i = startIdx; i < (event.results?.length || 0); i++) {
        const res = event.results[i]
        if (res?.isFinal && res[0]?.transcript) {
          finals.push(String(res[0].transcript).trim())
        }
      }
      const transcript = finals.join(' ').replace(/\s+/g, ' ').trim()
      if (transcript) {
        committedRef.current = true
        onTranscript(transcript)
        try {
          rec.stop()
        } catch {
          // ignore
        }
      }
    }

    recognitionRef.current = rec
    try {
      rec.start()
    } catch {
      setListening(false)
    }
  }

  return (
    <button
      type="button"
      onClick={toggleListening}
      disabled={disabled}
      title={listening ? 'Đang nghe... Bấm để dừng' : 'Nhập câu hỏi bằng giọng nói (Tiếng Việt)'}
      className={`p-2.5 rounded-xl transition shrink-0 ${
        listening
          ? 'bg-red-600 text-white animate-pulse shadow-sm'
          : 'text-slate-500 hover:text-blue-700 hover:bg-blue-50'
      }`}
    >
      {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
    </button>
  )
}
