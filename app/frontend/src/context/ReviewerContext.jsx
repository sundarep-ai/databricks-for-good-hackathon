import React, { createContext, useContext, useEffect, useState } from 'react'

const Ctx = createContext(null)

export function ReviewerProvider({ children }) {
  const [reviewer, setReviewer] = useState(() => localStorage.getItem('reviewer') || '')
  useEffect(() => { localStorage.setItem('reviewer', reviewer) }, [reviewer])
  return <Ctx.Provider value={{ reviewer, setReviewer }}>{children}</Ctx.Provider>
}

export const useReviewer = () => useContext(Ctx)
