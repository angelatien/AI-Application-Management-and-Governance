// 純函式(無 React 依賴,可直接被 node 執行/測試):
// sopToGraph(sop) -> {nodes, edges}   垂直排列,start 節點 + 每步一節點,edge 依 seq 依序連。
// graphToSteps(nodes, edges) -> steps[]  沿鏈從 start 節點走訪,重算 1-based seq;
//   若鏈斷裂/分叉/有節點未接上鏈(orphan)則 throw Error('流程必須是單一線性鏈')。

export const START_NODE_ID = 'start'
export const COLUMN_X = 250
export const ROW_HEIGHT = 140

export function sopToGraph(sop) {
  const steps = [...(sop?.steps || [])].sort((a, b) => a.seq - b.seq)

  const nodes = [
    {
      id: START_NODE_ID,
      type: 'start',
      position: { x: COLUMN_X, y: 0 },
      data: { label: '開始' },
      draggable: false,
      deletable: false,
    },
  ]
  const edges = []
  let prevId = START_NODE_ID

  steps.forEach((step, idx) => {
    const nodeId = step.id
    nodes.push({
      id: nodeId,
      type: 'step',
      position: { x: COLUMN_X, y: (idx + 1) * ROW_HEIGHT },
      data: {
        id: step.id,
        kind: step.kind,
        name: step.name,
        tool: step.tool ?? null,
        tier: step.tier ?? null,
        model: step.model ?? null,
        prompt: step.prompt ?? null,
        args: step.args ?? {},
        soft_limit: step.soft_limit,
        hard_limit: step.hard_limit,
        seq: idx + 1,
      },
    })
    edges.push({
      id: `e-${prevId}-${nodeId}`,
      source: prevId,
      target: nodeId,
    })
    prevId = nodeId
  })

  return { nodes, edges }
}

// 共用走訪邏輯:回傳鏈上依序排列的「步驟節點」物件(不含 start,保留完整 node,
// 供 graphToSteps 取 data、也供 chainTail 取實際 position)。斷鏈/分叉/orphan 一律 throw。
function walkChainNodes(nodes, edges) {
  const err = () => new Error('流程必須是單一線性鏈')

  const nodeById = new Map(nodes.map((n) => [n.id, n]))
  const startNode = nodeById.get(START_NODE_ID)
  if (!startNode) throw err()

  const outBySource = new Map()
  const inCountByTarget = new Map()
  for (const e of edges) {
    if (!nodeById.has(e.source) || !nodeById.has(e.target)) throw err()
    if (!outBySource.has(e.source)) outBySource.set(e.source, [])
    outBySource.get(e.source).push(e)
    inCountByTarget.set(e.target, (inCountByTarget.get(e.target) || 0) + 1)
  }

  if ((inCountByTarget.get(START_NODE_ID) || 0) !== 0) throw err()

  const stepNodeIds = new Set(nodes.filter((n) => n.id !== START_NODE_ID).map((n) => n.id))
  const visited = new Set()
  const ordered = []

  let currentId = START_NODE_ID
  for (;;) {
    const outs = outBySource.get(currentId) || []
    if (outs.length > 1) throw err()
    if (outs.length === 0) break

    const nextId = outs[0].target
    if (visited.has(nextId)) throw err()
    if ((inCountByTarget.get(nextId) || 0) !== 1) throw err()

    visited.add(nextId)
    ordered.push(nodeById.get(nextId))
    currentId = nextId
  }

  if (visited.size !== stepNodeIds.size) throw err()

  return ordered
}

export function graphToSteps(nodes, edges) {
  return walkChainNodes(nodes, edges).map((node, idx) => {
    const d = node.data
    return {
      seq: idx + 1,
      id: d.id,
      kind: d.kind,
      name: d.name,
      tool: d.tool ?? null,
      tier: d.tier ?? null,
      model: d.model ?? null,
      prompt: d.prompt ?? null,
      args: d.args ?? {},
      soft_limit: d.soft_limit,
      hard_limit: d.hard_limit,
    }
  })
}

// 回傳鏈尾節點(完整 node,含目前實際 position)——鏈為空時回傳 start 節點本身。
// 供新增步驟時定位:掛到「目前真正的鏈尾」而非依賴節點數量或陣列順序等可能過期的推算。
export function chainTail(nodes, edges) {
  const ordered = walkChainNodes(nodes, edges)
  if (ordered.length === 0) {
    return nodes.find((n) => n.id === START_NODE_ID)
  }
  return ordered[ordered.length - 1]
}

// 將鏈上 stepId 與其前驅(direction='up')或後繼(direction='down')互換位置:
// 只重接影響到的邊(其餘邊不變),並讓這兩個節點互換 y 座標(其餘節點的 position
// 不動)。順序永遠由邊定義,這裡不直接操作 seq。
//
// 鏈: ... -> P -> A -> B -> C -> ...  互換 A、B 後變成 ... -> P -> B -> A -> C -> ...
// (P 可能是 start 節點;C 可能不存在,若 B 為鏈尾)。
//
// 邊界情況(鏈頭上移 / 鏈尾下移 / stepId 不在鏈上 / 鏈本身已斷裂非線性)一律原樣
// 回傳 {nodes, edges}(no-op),不 throw——呼叫端(FlowCanvas)不需要額外防呆。
export function moveStep(nodes, edges, stepId, direction) {
  let orderIds
  try {
    orderIds = walkChainNodes(nodes, edges).map((n) => n.id)
  } catch (e) {
    return { nodes, edges }
  }
  const idx = orderIds.indexOf(stepId)
  if (idx === -1) return { nodes, edges }

  let idA
  let idB
  if (direction === 'up') {
    if (idx === 0) return { nodes, edges }
    idA = orderIds[idx - 1]
    idB = stepId
  } else if (direction === 'down') {
    if (idx === orderIds.length - 1) return { nodes, edges }
    idA = stepId
    idB = orderIds[idx + 1]
  } else {
    return { nodes, edges }
  }

  const predEdge = edges.find((e) => e.target === idA) // P -> A
  const midEdge = edges.find((e) => e.source === idA && e.target === idB) // A -> B
  const succEdge = edges.find((e) => e.source === idB) // B -> C(可能不存在,B 為鏈尾)
  if (!predEdge || !midEdge) return { nodes, edges }

  const pId = predEdge.source
  const cId = succEdge?.target
  const dropIds = new Set([predEdge.id, midEdge.id, succEdge?.id].filter(Boolean))

  const newEdges = [
    ...edges.filter((e) => !dropIds.has(e.id)),
    { id: `e-${pId}-${idB}`, source: pId, target: idB },
    { id: `e-${idB}-${idA}`, source: idB, target: idA },
  ]
  if (cId) {
    newEdges.push({ id: `e-${idA}-${cId}`, source: idA, target: cId })
  }

  const nodeA = nodes.find((n) => n.id === idA)
  const nodeB = nodes.find((n) => n.id === idB)
  const yA = nodeA.position.y
  const yB = nodeB.position.y
  const newNodes = nodes.map((n) => {
    if (n.id === idA) return { ...n, position: { ...n.position, y: yB } }
    if (n.id === idB) return { ...n, position: { ...n.position, y: yA } }
    return n
  })

  return { nodes: newNodes, edges: newEdges }
}
