import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useState } from 'react'
import { ReactFlow, Background, Controls, applyNodeChanges } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import StepNode, { StartNode } from './StepNode'
import {
  sopToGraph,
  graphToSteps,
  chainTail,
  moveStep as moveStepInGraph,
  START_NODE_ID,
  COLUMN_X,
  ROW_HEIGHT,
} from './sopGraph'

const nodeTypes = { start: StartNode, step: StepNode }

function generateStepId(nodes) {
  const existing = new Set(nodes.map((n) => n.id))
  let n = 1
  let candidate = `step-${n}`
  while (existing.has(candidate)) {
    n += 1
    candidate = `step-${n}`
  }
  return candidate
}

function defaultStepData(id, kind, firstTool) {
  const isTool = kind === 'tool' || kind === 'tool+model'
  const isModel = kind === 'model' || kind === 'tool+model'
  return {
    id,
    kind,
    name: '新步驟',
    tool: isTool ? firstTool ?? null : null,
    tier: isModel ? 'medium' : null,
    model: null,
    prompt: isModel ? '' : null,
    args: {},
    soft_limit: 10000,
    hard_limit: 10000,
  }
}

// props: sop、tools;onChange(steps);onSelect(stepId | null) — 以步驟 id(而非索引)
// 通知選取,避免刪除較早的節點時,索引偏移導致側欄綁錯步驟。
//
// Task 3(StepPanel)資料流說明:本元件是節點結構(位置/邊/data)的唯一權威來源;
// Editor 的 steps state 只是每次 graph 變動後透過 onChange(steps) 推導出的鏡像,
// 並不會回寫進本元件。StepPanel editing 因此不透過「把新 steps 傳回當 prop」這種
// 雙向綁定(那會在 graph 變動 -> onChange -> 外層 setState -> 傳回 prop -> 又觸發 graph
// 變動之間造成迴圈),而是透過 ref 暴露 updateStepData(stepId, patch):Editor 直接呼叫
// 它,只更新目標節點的 data(不動 position/edges),再走原本「graph 變動一次性地
// 觸發 onChange(steps)」的單向路徑同步回 Editor.steps。
export default forwardRef(function FlowCanvas({ sop, tools, onChange, onSelect }, ref) {
  const [graph, setGraph] = useState(() => sopToGraph(sop))

  const { steps, idToSeq } = useMemo(() => {
    try {
      const s = graphToSteps(graph.nodes, graph.edges)
      return { steps: s, idToSeq: new Map(s.map((st, i) => [st.id, i + 1])) }
    } catch (e) {
      // 正常操作(增/刪皆由本元件控制鏈結)不應觸發;仍防禦性處理避免整頁崩潰。
      console.error('graphToSteps failed', e)
      return { steps: [], idToSeq: new Map() }
    }
  }, [graph])

  // 每次鏈結確實變動時通知上層(Editor)最新 steps。
  useEffect(() => {
    onChange(steps)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [steps])

  const addStep = useCallback(
    (kind) => {
      setGraph((g) => {
        // 一律從本次 updater 拿到的最新 g 重新算鏈尾,不依賴外層 render 時的 steps/graph
        // closure(可能已過期,尤其是快速連續點擊或剛好夾在刪除之後時)。
        const tail = chainTail(g.nodes, g.edges)
        const tailId = tail.id
        const newId = generateStepId(g.nodes)
        // 預設工具需與新步驟的 kind 相符(例如「工具+模型」步驟要挑 kind === 'tool+model'
        // 的工具,不能隨便拿 tools 陣列第一項——那有可能是個 kind === 'tool' 的工具,
        // 挑到會讓側欄的工具下拉/args_schema 對不上)。
        const matchingTool = tools?.find((t) => t.kind === kind)
        // y 以「鏈尾節點目前實際 position」為基準往下一格,而非用節點數量推算槽位——
        // 節點數量法在刪除中段節點後,剩餘節點仍停在舊 position,新節點會撞到既有節點。
        const newNode = {
          id: newId,
          type: 'step',
          position: { x: COLUMN_X, y: (tail.position?.y ?? 0) + ROW_HEIGHT },
          data: defaultStepData(newId, kind, matchingTool?.name),
        }
        const newEdge = { id: `e-${tailId}-${newId}`, source: tailId, target: newId }
        return { nodes: [...g.nodes, newNode], edges: [...g.edges, newEdge] }
      })
    },
    [tools]
  )

  const deleteNode = useCallback((nodeId) => {
    setGraph((g) => {
      const predEdge = g.edges.find((e) => e.target === nodeId)
      const succEdge = g.edges.find((e) => e.source === nodeId)
      let newEdges = g.edges.filter((e) => e.source !== nodeId && e.target !== nodeId)
      if (predEdge && succEdge) {
        newEdges = [
          ...newEdges,
          { id: `e-${predEdge.source}-${succEdge.target}`, source: predEdge.source, target: succEdge.target },
        ]
      }
      const newNodes = g.nodes.filter((n) => n.id !== nodeId)
      return { nodes: newNodes, edges: newEdges }
    })
  }, [])

  const onNodesChange = useCallback((changes) => {
    setGraph((g) => ({ ...g, nodes: applyNodeChanges(changes, g.nodes) }))
  }, [])

  // 上/下移:與其前驅/後繼互換鏈中位置。實際的邊重接、y 座標互換都在 sopGraph.js
  // 的純函式 moveStep 裡完成(可脫離 React 被 node 直接測試),這裡只是薄薄一層
  // setGraph 包裝,與 chainTail 在 addStep 裡的用法一致。
  const moveStep = useCallback((stepId, direction) => {
    setGraph((g) => moveStepInGraph(g.nodes, g.edges, stepId, direction))
  }, [])

  // StepPanel(Task 3)透過 ref 呼叫:只合併目標節點的 data,不touch position/edges,
  // 所以不會有拖拉位置被重置的副作用;合併後會觸發上面的 useMemo/useEffect 走一次
  // graphToSteps -> onChange(steps),把新值同步回 Editor.steps。
  const updateStepData = useCallback((stepId, patch) => {
    setGraph((g) => ({
      ...g,
      nodes: g.nodes.map((n) => (n.id === stepId ? { ...n, data: { ...n.data, ...patch } } : n)),
    }))
  }, [])

  useImperativeHandle(ref, () => ({ updateStepData }), [updateStepData])

  const onNodeClick = useCallback(
    (_evt, node) => {
      if (node.id === START_NODE_ID) return
      onSelect(node.id)
    },
    [onSelect]
  )

  const displayNodes = graph.nodes.map((n) => {
    if (n.id === START_NODE_ID) return n
    const seq = idToSeq.get(n.id)
    return {
      ...n,
      data: {
        ...n.data,
        seq,
        onDelete: () => deleteNode(n.id),
        onMoveUp: () => moveStep(n.id, 'up'),
        onMoveDown: () => moveStep(n.id, 'down'),
        isFirst: seq === 1,
        isLast: seq === steps.length,
      },
    }
  })

  return (
    <div className="flow-canvas">
      <div className="flow-canvas-toolbar">
        <button onClick={() => addStep('tool')}>+ 工具步驟</button>
        <button onClick={() => addStep('model')}>+ 模型步驟</button>
        <button onClick={() => addStep('tool+model')}>+ 工具+模型</button>
      </div>
      <div className="flow-canvas-viewport">
        <ReactFlow
          nodes={displayNodes}
          edges={graph.edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onNodeClick={onNodeClick}
          nodesConnectable={false}
          edgesReconnectable={false}
          deleteKeyCode={null}
          fitView
        >
          <Background />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </div>
  )
})
