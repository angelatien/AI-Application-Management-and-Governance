import { useEffect, useRef, useState } from 'react'
import * as api from '../api'
import FlowCanvas from '../editor/FlowCanvas'
import StepPanel from '../editor/StepPanel'
import TestRun from '../editor/TestRun'

// 與 backend/app/sop.py 的 ID_PATTERN 對齊(前端輕檢,其餘交後端 400)。
const ID_PATTERN = /^[a-z0-9][a-z0-9-]{1,63}$/

function blankSop() {
  return { id: '', name: '', budget: 100000, enabled: true, steps: [] }
}

// list[str]/list[number] 之外,args_schema 目前未定義其他型別;一律用「非 null/undefined
// 且(非陣列時視為純量)非空字串、陣列非空」判斷是否已填,與 StepPanel 的
// ArgsListStrField/ArgsListNumberField(一律送出陣列)對齊。
function isEmptyArgValue(v) {
  if (v == null) return true
  if (Array.isArray(v)) return v.length === 0
  if (typeof v === 'string') return v.trim() === ''
  return false
}

// 前端輕檢:必填欄位非空、數字欄為正整數(Global Constraints)。
// 刻意不檢查 soft_limit <= hard_limit 之類的跨欄位商業規則——那類規則留給後端
// validate_sop_dict 回 400,前端只顯示 detail。
//
// tools 用來查每個步驟目前選定工具的 args_schema,藉此把「必要參數缺漏」攔在
// 送出前(對齊後端 tools.py 定義的 required 旗標),減少一次來回的 400。
function validationError(body, tools) {
  if (!ID_PATTERN.test(body.id)) {
    return 'SOP id 只能是小寫英數與連字號,長度 2-64(例:my-sop-id)'
  }
  if (!body.name.trim()) {
    return 'SOP 名稱不可為空'
  }
  if (!Number.isInteger(body.budget) || body.budget <= 0) {
    return '預算必須是正整數'
  }
  if (!body.steps.length) {
    return '至少需要一個步驟'
  }
  for (const s of body.steps) {
    if (!s.name || !s.name.trim()) {
      return `步驟 #${s.seq}(${s.id})名稱不可為空`
    }
    if (!Number.isInteger(s.soft_limit) || s.soft_limit <= 0) {
      return `步驟 #${s.seq}(${s.name})soft limit 必須是正整數`
    }
    if (!Number.isInteger(s.hard_limit) || s.hard_limit <= 0) {
      return `步驟 #${s.seq}(${s.name})hard limit 必須是正整數`
    }
    if (s.kind !== 'model' && s.tool) {
      const toolDef = tools?.find((t) => t.name === s.tool)
      const argsSchema = toolDef?.args_schema || {}
      for (const [key, schema] of Object.entries(argsSchema)) {
        if (schema.required && isEmptyArgValue(s.args?.[key])) {
          return `步驟 ${s.seq}: 缺少必要參數 ${key}`
        }
      }
    }
    if (s.kind.includes('model') && !s.tier && !s.model) {
      return `步驟 #${s.seq}(${s.name})尚未選擇模型`
    }
    if (s.kind.includes('model') && (!s.prompt || !s.prompt.trim())) {
      return `步驟 #${s.seq}(${s.name})prompt 不可為空——可在右側「範例 prompt」選一個套用`
    }
    if (s.kind !== 'model' && !s.tool) {
      return `步驟 #${s.seq}(${s.name})尚未選擇工具`
    }
  }
  return null
}

export default function Editor({ sopId, isNew, onAuthError }) {
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState('')
  const [tools, setTools] = useState([])
  const [models, setModels] = useState({ tiers: {}, deployments: [], discovery_error: null })
  const [initialSop, setInitialSop] = useState(null)
  const [meta, setMeta] = useState(blankSop())
  const [steps, setSteps] = useState([])
  // 用步驟 id 而非陣列索引記選取狀態:刪除較早的節點會讓後面步驟的索引位移,
  // 若記索引,側欄會綁到錯誤的步驟。id 不存在於新 steps 時視為已刪除,清空選取。
  const [selectedStepId, setSelectedStepId] = useState(null)
  // 未儲存變更旗標:「返回清單」點擊與 beforeunload 都要看這個。
  const [dirty, setDirty] = useState(false)
  const flowRef = useRef(null)
  // FlowCanvas 掛載時一定會用初始資料回呼一次 onChange(steps)(見 FlowCanvas.jsx
  // 開頭資料流註解),那不是使用者的操作,不該算「未儲存變更」。用這個 ref 吃掉
  // 載入後的第一次 handleStepsChange,之後每次呼叫才視為真正的編輯。
  const justLoadedRef = useRef(false)

  useEffect(() => {
    let cancelled = false
    async function load() {
      setLoading(true)
      setError('')
      try {
        const [toolList, sop, modelInfo] = await Promise.all([
          api.listTools(),
          isNew ? Promise.resolve(blankSop()) : api.getSop(sopId),
          // 模型清單拿不到不該讓整個編輯器開不起來:退回空清單,StepPanel 會顯示
          // 警告並仍可用層級或手動輸入部署名。AuthError 照常往外丟(要回 KeyGate)。
          api.listModels().catch((e) => {
            if (e instanceof api.AuthError) throw e
            return { tiers: {}, deployments: [], discovery_error: e.message || '載入模型清單失敗' }
          }),
        ])
        if (cancelled) return
        setTools(toolList)
        setModels(modelInfo)
        setInitialSop(sop)
        setMeta({ id: sop.id, name: sop.name, budget: sop.budget, enabled: sop.enabled })
        setSteps(sop.steps || [])
        justLoadedRef.current = true
        setDirty(false)
      } catch (e) {
        if (cancelled) return
        if (e instanceof api.AuthError) {
          onAuthError()
          return
        }
        setError(e.message || '載入失敗')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [sopId, isNew, onAuthError])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(''), 3000)
    return () => clearTimeout(t)
  }, [toast])

  // 分頁/瀏覽器層級的離開防呆:有未儲存變更時才掛,離開此頁(unmount,例如儲存成功
  // 後 hash 變動整個 remount)或變乾淨時自動解除。
  useEffect(() => {
    if (!dirty) return
    function handleBeforeUnload(e) {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [dirty])

  function updateMeta(patch) {
    setMeta((m) => ({ ...m, ...patch }))
    setDirty(true)
  }

  function handleStepsChange(newSteps) {
    setSteps(newSteps)
    setSelectedStepId((id) => (id != null && !newSteps.some((s) => s.id === id) ? null : id))
    if (justLoadedRef.current) {
      // 載入後 FlowCanvas 掛載觸發的第一次回呼,不算使用者編輯。
      justLoadedRef.current = false
    } else {
      setDirty(true)
    }
  }

  function handleBack() {
    if (dirty && !window.confirm('尚未儲存的變更將遺失,確定離開?')) return
    window.location.hash = '#/'
  }

  // StepPanel 送來的是「要合併進選取步驟」的欄位差異(patch),不是整份 steps。
  // 實際的合併發生在 FlowCanvas 內部(它才是節點 data 的權威來源),這裡只是轉呼叫
  // ——詳見 FlowCanvas.jsx 開頭的資料流註解。
  function handleStepChange(stepId, patch) {
    flowRef.current?.updateStepData(stepId, patch)
  }

  async function refreshModels() {
    try {
      setModels(await api.listModels(true))
    } catch (e) {
      if (e instanceof api.AuthError) {
        onAuthError()
        return
      }
      setModels((m) => ({ ...m, discovery_error: e.message || '重新整理失敗' }))
    }
  }

  async function handleSave() {
    setSaveError('')
    const body = {
      id: meta.id,
      name: meta.name,
      budget: Number(meta.budget),
      enabled: meta.enabled,
      steps: steps.map((s) => ({
        ...s,
        soft_limit: Number(s.soft_limit),
        hard_limit: Number(s.hard_limit),
        // 空字串是下拉選單「(選擇 tier)」placeholder 的值,不是合法 tier;後端
        // 只接受 null 或 VALID_TIERS 之一,''會被判 400「不合法的 tier: 」。
        // StepPanel 選擇時已經即時轉過一次,這裡是送出前的最後防線。
        tier: s.tier || null,
        // 自訂部署名稱輸入框打到一半留下的空白字串同理:不是合法部署名。
        model: (s.model || '').trim() || null,
      })),
    }
    const err = validationError(body, tools)
    if (err) {
      setSaveError(err)
      return
    }
    setSaving(true)
    try {
      await api.putSop(meta.id, body)
      setToast('已儲存')
      setDirty(false)
      if (isNew) {
        window.location.hash = `#/edit/${encodeURIComponent(meta.id)}`
      }
    } catch (e) {
      if (e instanceof api.AuthError) {
        onAuthError()
        return
      }
      setSaveError(e.message || '儲存失敗')
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return <div className="muted">載入中…</div>
  }
  if (error) {
    return <div className="error-banner">{error}</div>
  }

  const selectedStep = selectedStepId != null ? steps.find((s) => s.id === selectedStepId) : null
  const selectedIdx = selectedStep ? steps.findIndex((s) => s.id === selectedStepId) : -1

  return (
    <div className="editor">
      <div className="editor-topbar">
        <button className="editor-back" onClick={handleBack}>
          ← 返回清單
        </button>
        <label className="editor-field">
          <span>ID</span>
          <input
            className="mono"
            value={meta.id}
            disabled={!isNew}
            onChange={(e) => updateMeta({ id: e.target.value })}
            placeholder="my-sop-id"
          />
        </label>
        <label className="editor-field">
          <span>名稱</span>
          <input value={meta.name} onChange={(e) => updateMeta({ name: e.target.value })} />
        </label>
        <label className="editor-field">
          <span>預算</span>
          <input
            type="number"
            value={meta.budget}
            onChange={(e) => updateMeta({ budget: e.target.value })}
          />
        </label>
        <label className="editor-field editor-field-checkbox">
          <input
            type="checkbox"
            checked={meta.enabled}
            onChange={(e) => updateMeta({ enabled: e.target.checked })}
          />
          <span>啟用</span>
        </label>
        <button className="editor-save" onClick={handleSave} disabled={saving}>
          {saving ? '儲存中…' : '儲存'}
        </button>
      </div>

      {saveError && <div className="error-banner">{saveError}</div>}
      {toast && <div className="toast">{toast}</div>}

      <div className="editor-body">
        <div className="editor-canvas">
          <FlowCanvas
            ref={flowRef}
            sop={initialSop}
            tools={tools}
            onChange={handleStepsChange}
            onSelect={setSelectedStepId}
          />
        </div>
        <div className="editor-sidebar">
          {selectedStep ? (
            <StepPanel
              key={selectedStep.id}
              step={selectedStep}
              tools={tools}
              models={models}
              priorSteps={steps.slice(0, selectedIdx).map((s) => ({ id: s.id, name: s.name }))}
              onChange={(patch) => handleStepChange(selectedStep.id, patch)}
              onRefreshModels={refreshModels}
            />
          ) : (
            <div className="muted editor-help">
              <p>點選畫布上的步驟以檢視設定。</p>
              <p>
                用畫布上方的按鈕新增步驟;步驟由上而下依序執行,後面的步驟可以在 prompt 裡用{' '}
                <span className="mono">{'{步驟id}'}</span> 引用前面步驟的輸出。
              </p>
              <p>模型步驟可在右側選擇 Foundry 上已部署的模型,並套用範例 prompt 再修改。</p>
            </div>
          )}
        </div>
      </div>

      {/* 新 SOP 存檔前沒有 id 可以拿來 createRun,所以 #/new 隱藏,存檔成功後
          (hash 變成 #/edit/{id},Editor 依 key={hash} 整個重掛)才會出現。 */}
      {!isNew && (
        <div className="editor-testrun">
          <TestRun sopId={sopId} dirty={dirty} />
        </div>
      )}
    </div>
  )
}
