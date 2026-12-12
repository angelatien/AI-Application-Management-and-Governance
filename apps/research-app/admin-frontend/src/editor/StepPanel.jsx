import { useRef, useState } from 'react'
import { PROMPT_EXAMPLES, applyExample, unknownPlaceholders } from './promptExamples'

// props:{step, tools, models, priorSteps:[{id,name}], onChange(patch), onRefreshModels()}。
// models 是 GET /api/admin/models 的回應:{tiers, deployments, discovery_error}。
// onChange 只帶「要合併進這個步驟」的欄位(不是整份 step),由呼叫端(Editor)
// 以 step id 找到 FlowCanvas 裡對應的節點並合併 data——見 FlowCanvas.jsx 的
// updateStepData 註解說明整體資料流。
//
// args 動態表單(ArgsListStrField/ArgsListNumberField)刻意把「輸入框顯示的文字」
// 存在元件自己的 local state,只有解析後的陣列會透過 onChange 往上送:如果直接把
// 顯示值綁定成 (step.args[key] || []).join(...) 這種從陣列反推字串的結果,每次
// keystroke 都會被「解析再組回字串」的正規化覆寫(例如少打的空白、還沒打完的負號/
// 小數點),打字打到一半游標或內容就會被打斷。因為切換選取的步驟時 Editor 會給
// StepPanel 一個新的 key(=step.id),元件會整個重新掛載,local state 也就跟著重置,
// 不會殘留上一個步驟的文字。
const KIND_LABEL = { tool: '工具', model: '模型', 'tool+model': '工具+模型' }
const TIERS = ['small', 'medium', 'advanced']
const TIER_LABEL = { small: 'small(小型)', medium: 'medium(中型)', advanced: 'advanced(進階)' }
const CUSTOM = '__custom__'

function ArgsListStrField({ label, required, value, onCommit }) {
  const [text, setText] = useState(() => (value || []).join('\n'))
  function handleChange(e) {
    const t = e.target.value
    setText(t)
    onCommit(
      t
        .split('\n')
        .map((s) => s.trim())
        .filter((s) => s.length > 0)
    )
  }
  return (
    <label className="step-panel-field">
      <span>
        {label}
        {required && <span className="required-mark"> *</span>}
      </span>
      <textarea rows={3} value={text} onChange={handleChange} placeholder="一行一項" />
    </label>
  )
}

function ArgsListNumberField({ label, required, value, onCommit }) {
  const [text, setText] = useState(() => (value || []).join(', '))
  function handleChange(e) {
    const t = e.target.value
    setText(t)
    onCommit(
      t
        .split(',')
        .map((s) => s.trim())
        .filter((s) => s.length > 0)
        .map(Number)
        .filter((n) => !Number.isNaN(n))
    )
  }
  return (
    <label className="step-panel-field">
      <span>
        {label}
        {required && <span className="required-mark"> *</span>}
      </span>
      <input type="text" value={text} onChange={handleChange} placeholder="以逗號分隔,如 12, 15, 18" />
    </label>
  )
}

export default function StepPanel({ step, tools, models, priorSteps, onChange, onRefreshModels }) {
  const promptRef = useRef(null)
  const priorStepIds = priorSteps.map((s) => s.id)
  const deployments = models?.deployments || []
  const tiers = models?.tiers || {}
  // 「自訂部署名稱」模式:步驟指定的部署不在清單裡(例如剛部署、列舉不到)時預設開啟,
  // 讓既有設定看得到、改得了,而不是被下拉選單靜默改成別的值。
  const [customModel, setCustomModel] = useState(
    () => !!step.model && !deployments.some((d) => d.name === step.model)
  )
  const [refreshing, setRefreshing] = useState(false)
  const [exampleId, setExampleId] = useState('')

  const modelValue = customModel
    ? CUSTOM
    : step.model
      ? `model:${step.model}`
      : step.tier
        ? `tier:${step.tier}`
        : ''

  function handleModelChange(v) {
    if (v === CUSTOM) {
      setCustomModel(true)
      onChange({ model: step.model || '', tier: null })
      return
    }
    setCustomModel(false)
    if (v.startsWith('tier:')) onChange({ tier: v.slice(5), model: null })
    else if (v.startsWith('model:')) onChange({ model: v.slice(6), tier: null })
    else onChange({ tier: null, model: null })
  }

  async function handleRefreshModels() {
    setRefreshing(true)
    try {
      await onRefreshModels()
    } finally {
      setRefreshing(false)
    }
  }

  const examples = PROMPT_EXAMPLES.filter((ex) => ex.kinds.includes(step.kind))
  const selectedExample = examples.find((ex) => ex.id === exampleId)
  const badPlaceholders = unknownPlaceholders(step.prompt, priorStepIds)

  function handleApplyExample() {
    if (!selectedExample) return
    if ((step.prompt || '').trim() && !window.confirm('目前的 prompt 會被範例取代,確定套用?')) return
    const patch = { prompt: applyExample(selectedExample, priorStepIds) }
    // 還沒命名的新步驟順手帶入範例名稱,省一次輸入。
    if (!step.name || step.name === '新步驟') patch.name = selectedExample.title.replace(/[((].*$/, '')
    onChange(patch)
  }

  // 是否顯示工具/模型欄位,與後端 validate_sop_dict 的判斷完全對齊:
  // kind !== 'model' 才有 tool;kind 含 'model'(model 或 tool+model)才有 tier/prompt。
  const showTool = step.kind !== 'model'
  const showModel = step.kind.includes('model')

  const toolOptions = tools.filter((t) => t.kind === step.kind)
  const currentTool = tools.find((t) => t.name === step.tool)
  const argsSchema = currentTool?.args_schema || {}

  function insertPlaceholder(id) {
    const el = promptRef.current
    const text = step.prompt || ''
    const start = el ? el.selectionStart : text.length
    const end = el ? el.selectionEnd : text.length
    const insertion = `{${id}}`
    const next = text.slice(0, start) + insertion + text.slice(end)
    onChange({ prompt: next })
    const pos = start + insertion.length
    requestAnimationFrame(() => {
      if (promptRef.current) {
        promptRef.current.focus()
        promptRef.current.setSelectionRange(pos, pos)
      }
    })
  }

  function handleToolChange(name) {
    // 換工具時舊 args 對不上新工具的 args_schema,清空避免殘留錯誤欄位/型別。
    onChange({ tool: name, args: {} })
  }

  function setArg(key, val) {
    onChange({ args: { ...(step.args || {}), [key]: val } })
  }

  return (
    <div className="step-panel">
      <h3>步驟設定</h3>
      <p className="muted mono">{step.id}</p>

      <label className="step-panel-field">
        <span>
          名稱<span className="required-mark"> *</span>
        </span>
        <input value={step.name} onChange={(e) => onChange({ name: e.target.value })} />
      </label>

      <label className="step-panel-field">
        <span>種類(建立時決定,唯讀)</span>
        <input value={KIND_LABEL[step.kind] || step.kind} disabled />
      </label>

      {showTool && (
        <label className="step-panel-field">
          <span>工具</span>
          <select value={step.tool || ''} onChange={(e) => handleToolChange(e.target.value)}>
            {!step.tool && <option value="">(選擇工具)</option>}
            {toolOptions.map((t) => (
              <option key={t.name} value={t.name}>
                {t.title || t.name}
              </option>
            ))}
          </select>
          {currentTool?.description && <span className="field-hint">{currentTool.description}</span>}
        </label>
      )}

      {showModel && (
        <div className="step-panel-field">
          <span className="field-label-row">
            <span>
              模型<span className="required-mark"> *</span>
            </span>
            <button
              type="button"
              className="link-button"
              onClick={handleRefreshModels}
              disabled={refreshing}
              title="重新向 Foundry 查詢部署清單(剛部署的模型要按這裡才會出現)"
            >
              {refreshing ? '查詢中…' : '重新整理清單'}
            </button>
          </span>
          <select value={modelValue} onChange={(e) => handleModelChange(e.target.value)}>
            {modelValue === '' && <option value="">(選擇模型)</option>}
            <optgroup label="依層級(由平台設定對應到部署)">
              {TIERS.map((t) => (
                <option key={t} value={`tier:${t}`}>
                  {TIER_LABEL[t]}
                  {tiers[t] ? ` → ${tiers[t]}` : ''}
                </option>
              ))}
            </optgroup>
            <optgroup label="指定 Foundry 部署">
              {deployments.map((d) => (
                <option key={d.name} value={`model:${d.name}`}>
                  {d.name}
                  {d.model && d.model !== d.name ? `(${d.model})` : ''}
                  {d.source === 'tier' ? '(未在 Foundry 找到)' : ''}
                </option>
              ))}
            </optgroup>
            <option value={CUSTOM}>自訂部署名稱…</option>
          </select>
          {customModel && (
            <input
              className="mono"
              value={step.model || ''}
              onChange={(e) => onChange({ model: e.target.value, tier: null })}
              placeholder="Foundry 上的部署名稱(不是模型名稱)"
            />
          )}
          {models?.discovery_error && (
            <span className="field-warning">
              無法向 Foundry 取得部署清單,下拉選單可能不完整;仍可用「自訂部署名稱」直接輸入。
              ({models.discovery_error})
            </span>
          )}
          <span className="field-hint">
            選「層級」時,實際用哪個部署由平台設定決定,日後換模型不必改 SOP;選「指定部署」則固定用該部署。
          </span>
        </div>
      )}

      {showModel && examples.length > 0 && (
        <div className="step-panel-field">
          <span>範例 prompt</span>
          <div className="inline-row">
            <select value={exampleId} onChange={(e) => setExampleId(e.target.value)}>
              <option value="">(選擇範例)</option>
              {examples.map((ex) => (
                <option key={ex.id} value={ex.id}>
                  {ex.title}
                </option>
              ))}
            </select>
            <button type="button" onClick={handleApplyExample} disabled={!selectedExample}>
              套用
            </button>
          </div>
          {selectedExample && <span className="field-hint">{selectedExample.hint}</span>}
        </div>
      )}

      {showModel && (
        <label className="step-panel-field">
          <span>
            Prompt<span className="required-mark"> *</span>
          </span>
          <textarea
            ref={promptRef}
            rows={12}
            value={step.prompt || ''}
            onChange={(e) => onChange({ prompt: e.target.value })}
            placeholder="寫給模型的指示。用 {步驟id} 引用前面步驟的輸出;沒有頭緒可先套用上方的範例。"
          />
          {badPlaceholders.length > 0 && (
            <span className="field-warning">
              {badPlaceholders.map((id) => `{${id}}`).join('、')} 不是前面步驟的 id,執行時不會被替換,
              會原樣送給模型。請確認是否打錯,或該步驟排在這一步之後。
            </span>
          )}
        </label>
      )}

      {showModel && priorStepIds.length > 0 && (
        <div className="step-panel-placeholders">
          <span className="muted">可用佔位符(點擊插入 prompt 游標處):</span>
          <div className="chip-row">
            {priorSteps.map((s) => (
              <button
                key={s.id}
                type="button"
                className="chip"
                title={`插入「${s.name}」的輸出`}
                onClick={() => insertPlaceholder(s.id)}
              >
                {`{${s.id}}`} <span className="chip-note">{s.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {showTool && step.tool && Object.keys(argsSchema).length > 0 && (
        <div className="step-panel-args">
          <span className="muted">工具參數</span>
          {Object.entries(argsSchema).map(([key, schema]) =>
            schema.type === 'list[number]' ? (
              <ArgsListNumberField
                key={key}
                label={schema.description || key}
                required={schema.required}
                value={step.args?.[key]}
                onCommit={(list) => setArg(key, list)}
              />
            ) : (
              // 目前後端只定義 list[str]/list[number] 兩種 args 型別,其餘型別未知時
              // 保守以 list[str](一行一項)呈現。
              <ArgsListStrField
                key={key}
                label={schema.description || key}
                required={schema.required}
                value={step.args?.[key]}
                onCommit={(list) => setArg(key, list)}
              />
            )
          )}
        </div>
      )}

      <span className="field-hint">
        Token 上限以「輸入+輸出」合計:超過 soft 只告警、流程繼續;超過 hard 則中止。gpt-5
        系列的推理 token 也計入,hard 設太低模型可能來不及輸出。
      </span>
      <div className="step-panel-limits">
        <label className="step-panel-field">
          <span>
            Soft limit<span className="required-mark"> *</span>
          </span>
          <input
            type="number"
            value={step.soft_limit}
            onChange={(e) => onChange({ soft_limit: e.target.value })}
          />
        </label>
        <label className="step-panel-field">
          <span>
            Hard limit<span className="required-mark"> *</span>
          </span>
          <input
            type="number"
            value={step.hard_limit}
            onChange={(e) => onChange({ hard_limit: e.target.value })}
          />
        </label>
      </div>
    </div>
  )
}
