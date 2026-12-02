import { useState } from 'react'
import type { ArrivalSource } from './arrivalDemo'

export function SourceLogo({ source }: { source: ArrivalSource }) {
  const [failed, setFailed] = useState(false)
  return failed ? source.initial : (
    <img className="gi-source-logo" src={source.logo} alt="" width={16} height={16}
      onError={() => setFailed(true)} draggable={false} />
  )
}
