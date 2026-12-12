import { Handle, Position } from '@xyflow/react'

const KIND_LABEL = { tool: '工具', model: '模型', 'tool+model': '工具+模型' }
const TIER_LABEL = { small: 'small', medium: 'medium', advanced: 'advanced' }

export function StartNode() {
  return (
    <div className="flow-start-node">
      <span>開始</span>
      <Handle type="source" position={Position.Bottom} />
    </div>
  )
}

export default function StepNode({ data, selected }) {
  const {
    seq,
    name,
    kind,
    tier,
    model,
    soft_limit,
    hard_limit,
    onDelete,
    onSelect,
    onMoveUp,
    onMoveDown,
    isFirst,
    isLast,
    id,
  } = data

  return (
    <div
      className={`step-node${selected ? ' step-node-selected' : ''}`}
      onClick={() => onSelect && onSelect()}
    >
      <Handle type="target" position={Position.Top} />
      <button
        type="button"
        className="step-node-delete"
        title="刪除步驟"
        onClick={(e) => {
          e.stopPropagation()
          onDelete && onDelete()
        }}
      >
        ×
      </button>
      <div className="step-node-reorder">
        <button
          type="button"
          className="step-node-move"
          title="上移"
          disabled={isFirst}
          onClick={(e) => {
            e.stopPropagation()
            onMoveUp && onMoveUp()
          }}
        >
          ↑
        </button>
        <button
          type="button"
          className="step-node-move"
          title="下移"
          disabled={isLast}
          onClick={(e) => {
            e.stopPropagation()
            onMoveDown && onMoveDown()
          }}
        >
          ↓
        </button>
      </div>
      <div className="step-node-seq">#{seq}</div>
      <div className="step-node-name">{name || '(未命名)'}</div>
      <div className="step-node-badges">
        <span className={`badge badge-kind-${kind}`}>{KIND_LABEL[kind] || kind}</span>
        {model ? (
          <span className="badge badge-tier" title="指定的 Foundry 部署">
            {model}
          </span>
        ) : (
          tier && <span className="badge badge-tier">{TIER_LABEL[tier] || tier}</span>
        )}
      </div>
      <div className="step-node-limits muted">
        soft {soft_limit?.toLocaleString()} / hard {hard_limit?.toLocaleString()}
      </div>
      <div className="step-node-id mono muted">{id}</div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  )
}
