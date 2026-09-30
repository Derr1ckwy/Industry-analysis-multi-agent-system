# server.py
import json
import sqlite3
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel

from industry_research_agent import build_graph

app = FastAPI(title="DeepResearch AI Backend", version="1.0.0")


# --- 1. 数据模型 (Pydantic)：定义前端传给我们的 JSON 格式 ---
class StartRequest(BaseModel):
    thread_id: str
    topic: str
    target_url: Optional[str] = ""


class ReviewRequest(BaseModel):
    thread_id: str
    action: str  # "approve" 或 "reject"
    feedback: Optional[str] = ""


# --- 2. 辅助函数：每次调用 API 都需要连接数据库并编译 Graph ---
def get_compiled_graph():
    conn = sqlite3.connect("agent_memory.db", check_same_thread=False)
    memory = SqliteSaver(conn)
    compiled = build_graph().compile(
        checkpointer=memory,
        interrupt_before=["Human_Review"],
    )
    return compiled


# --- 3. 核心 API 接口 ---
@app.post("/api/research/stream")
def stream_research(req: StartRequest):
    """接口 1 的升级版：流式启动 Agent 深度研究"""

    def event_generator():
        app_graph = get_compiled_graph()
        config = {"configurable": {"thread_id": req.thread_id}}

        initial_state = {
            "topic": req.topic,
            "target_url": req.target_url,
            "local_doc_path": "",
            "raw_data": "",
            "draft_report": "",
            "feedback": "",
            "final_report": "",
            "review_comments": "",
            "revision_count": 0,
        }

        yield f"data: {json.dumps({'status': 'info', 'message': f'🚀 收到任务，准备研究课题: {req.topic}'})}\n\n"

        for event in app_graph.stream(initial_state, config):
            for node_name, node_output in event.items():
                yield f"data: {json.dumps({'status': 'running', 'node': node_name, 'message': f'✅ {node_name} 节点运行完毕'})}\n\n"

        state = app_graph.get_state(config)
        if len(state.next) > 0 and state.next[0] == "Human_Review":
            yield f"data: {json.dumps({'status': 'paused', 'message': '⏸️ 已暂停，等待人类主编审核', 'draft_report': state.values.get('draft_report', '')})}\n\n"
        else:
            yield f"data: {json.dumps({'status': 'finished', 'message': '🎉 任务圆满结束！'})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/research/start")
def start_research(req: StartRequest):
    """接口 1：接收课题，启动 Agent 深度研究"""
    app_graph = get_compiled_graph()
    config = {"configurable": {"thread_id": req.thread_id}}

    initial_state = {
        "topic": req.topic,
        "target_url": req.target_url,
        "local_doc_path": "",  # 本地文件上传我们下节课再用 FastAPI 的 UploadFile 处理
        "raw_data": "",
        "draft_report": "",
        "feedback": "",
        "final_report": "",
        "review_comments": "",
        "revision_count": 0,
    }

    app_graph.invoke(initial_state, config)
    state = app_graph.get_state(config)

    return {
        "message": "Agent 运行结束或已暂停等待审核",
        "next_node": state.next,  # 如果是 ['Human_Review'] 说明需要审核
        "draft_report": state.values.get("draft_report", ""),
    }


@app.post("/api/research/review")
def submit_review(req: ReviewRequest):
    """接口 2：人类主编提交审核意见，唤醒 Agent 继续运行"""
    app_graph = get_compiled_graph()
    config = {"configurable": {"thread_id": req.thread_id}}

    state = app_graph.get_state(config)
    if not state.next or state.next[0] != "Human_Review":
        raise HTTPException(status_code=400, detail="当前任务不需要人工审核")

    if req.action == "approve":
        app_graph.update_state(config, {"feedback": "APPROVED"})
    else:
        app_graph.update_state(config, {"feedback": req.feedback})

    app_graph.invoke(None, config)
    new_state = app_graph.get_state(config)

    return {
        "message": "审核指令已下达，Agent 重新启动",
        "final_report": new_state.values.get("final_report", ""),
        "is_finished": len(new_state.next) == 0,
    }


@app.get("/api/research/status/{thread_id}")
def get_status(thread_id: str):
    """接口 3：查询某个任务的当前状态"""
    app_graph = get_compiled_graph()
    config = {"configurable": {"thread_id": thread_id}}
    state = app_graph.get_state(config)

    return {
        "thread_id": thread_id,
        "next_node": state.next,
        "current_values": state.values,
    }
