import { useEffect, useState } from 'react'

import { api } from '../lib/api'

export const FARM_TYPES_SETTING_KEY = 'farm_types'
export const DEFAULT_FARM_TYPES = ['Jewel', 'Ruud', 'Zen', 'Spot']

export function useFarmTypes() {
  const [farmTypes, setFarmTypes] = useState<string[]>(DEFAULT_FARM_TYPES)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    api.getSetting(FARM_TYPES_SETTING_KEY)
      .then((setting) => {
        if (setting.valor) {
          try {
            const parsed = JSON.parse(setting.valor)
            if (Array.isArray(parsed)) setFarmTypes(parsed)
          } catch { /* keep defaults */ }
        }
      })
      .catch(() => { /* setting doesn't exist yet, use defaults */ })
      .finally(() => setLoaded(true))
  }, [])

  return { farmTypes, loaded }
}
