import { useState } from 'react'

// 每張圖記住 viewer 上次選的圖型(localStorage,單瀏覽器有效)。
// allowed 是該圖的白名單:存過的值若不在清單內(例如日後改選項)一律回預設,
// 保證永遠只會渲染適合該資料形狀的圖型。
export function useChartType(chartId, allowed, defaultType) {
  const key = `chartType:${chartId}`
  const [type, setType] = useState(() => {
    try {
      const saved = localStorage.getItem(key)
      return allowed.includes(saved) ? saved : defaultType
    } catch {
      return defaultType
    }
  })
  const set = (next) => {
    if (!allowed.includes(next)) return
    setType(next)
    try {
      localStorage.setItem(key, next)
    } catch {
      // localStorage 不可用(私密視窗等)→ 僅本次生效
    }
  }
  return [type, set]
}
